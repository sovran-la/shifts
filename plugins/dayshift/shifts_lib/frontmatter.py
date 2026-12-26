"""The closed YAML subset that agent seat files are written in.

    ---
    extends: core-default
    model: opus
    tools:
      builtin: [read, bash]
      mcp:
        - memory.*
    ---
    Body text.

That is the whole grammar: scalar keys, one level of nested map, and lists
written flow (`[a, b]`) or block (`- a`). Quoted scalars are unquoted with no
escape processing, and `#` starts a comment where a token would start.

Anything unrecognised is an error naming its line. A parser that shrugs at a
typo produces an agent that silently inherited nothing or lost its tools.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Union

from shifts_lib import ShiftsError

FENCE = "---"
BOM = "\ufeff"


class FrontmatterError(ShiftsError):
    def __init__(self, source: str, line: int, message: str):
        super().__init__(f"{source}: line {line}: {message}")


@dataclass(frozen=True)
class Node:
    """One value and the file line its key was written on."""

    value: Union[str, list, dict]
    line: int


@dataclass(frozen=True)
class _Line:
    number: int
    indent: int
    text: str


def parse_document(source: str, text: str) -> tuple[dict[str, Node], str]:
    """Split `text` into its frontmatter keys and its body.

    A file with no opening fence is all body. Editors add a byte order mark or
    blank lines above the fence without showing them, so those are skipped.
    `source` names the file in errors.
    """
    text = text.removeprefix(BOM)
    lines = text.splitlines(keepends=True)
    start = next((index for index, line in enumerate(lines) if line.strip()), 0)
    if not lines or lines[start].rstrip() != FENCE:
        return {}, text
    for index in range(start + 1, len(lines)):
        if lines[index].rstrip() == FENCE:
            block = [line.rstrip("\r\n") for line in lines[start + 1 : index]]
            return _Parser(source, block, start + 2).parse(), "".join(lines[index + 1 :])
    raise FrontmatterError(source, start + 1, "frontmatter opened with `---` but never closed")


class _Parser:
    def __init__(self, source: str, block: list[str], first_line: int):
        self.source = source
        self.cursor = 0
        self.lines = [
            line for number, raw in enumerate(block, start=first_line) if (line := self._scan(number, raw))
        ]

    def parse(self) -> dict[str, Node]:
        return self._map(indent=0, depth=0)

    def _error(self, line: int, message: str) -> FrontmatterError:
        return FrontmatterError(self.source, line, message)

    def _scan(self, number: int, raw: str) -> _Line | None:
        text = _strip_comment(raw).rstrip()
        if not text:
            return None
        if "\t" in text[: len(text) - len(text.lstrip())]:
            raise self._error(number, "tabs cannot be used to indent - use spaces")
        stripped = text.lstrip()
        return _Line(number, len(text) - len(stripped), stripped)

    def _at_indent(self, indent: int) -> _Line | None:
        """The next line of a block at `indent`, or None when the block ends."""
        if self.cursor >= len(self.lines) or self.lines[self.cursor].indent < indent:
            return None
        line = self.lines[self.cursor]
        if line.indent > indent:
            raise self._error(line.number, "unexpected indentation")
        return line

    def _map(self, indent: int, depth: int) -> dict[str, Node]:
        result: dict[str, Node] = {}
        while line := self._at_indent(indent):
            self.cursor += 1
            if line.text.startswith("-"):
                raise self._error(line.number, "list item where `key: value` was expected")
            key, colon, rest = line.text.partition(":")
            key, rest = key.strip(), rest.strip()
            if not colon:
                raise self._error(line.number, "expected `key: value`")
            if not key:
                raise self._error(line.number, "empty key")
            if key in result:
                raise self._error(line.number, f"duplicate key `{key}`")
            value = self._inline(rest, line.number) if rest else self._child(line, depth)
            result[key] = Node(value, line.number)
        return result

    def _child(self, parent: _Line, depth: int) -> str | list | dict:
        """The value of a `key:` line with nothing after the colon."""
        if self.cursor >= len(self.lines) or self.lines[self.cursor].indent <= parent.indent:
            return {}
        child = self.lines[self.cursor]
        if child.text.startswith("-"):
            return self._block_list(child.indent)
        if depth > 0:
            raise self._error(child.number, "nested too deep - frontmatter goes one map down")
        return self._map(child.indent, depth + 1)

    def _block_list(self, indent: int) -> list[str]:
        items = []
        while line := self._at_indent(indent):
            if not line.text.startswith("-"):
                raise self._error(line.number, "expected a `- item` list entry")
            self.cursor += 1
            items.append(self._scalar(line.text[1:], line.number))
        return [item for item in items if item]

    def _inline(self, text: str, number: int) -> str | list:
        if not text.startswith("["):
            return self._scalar(text, number)
        if not text.endswith("]"):
            raise self._error(number, "flow list opened with `[` but never closed")
        items = [self._scalar(item, number) for item in _split_flow(text[1:-1])]
        return [item for item in items if item]

    def _scalar(self, text: str, number: int) -> str:
        text = text.strip()
        if re.fullmatch(r"[|>][-+0-9]*", text):
            raise self._error(number, f"block scalars (`{text}`) are not supported - use one line")
        if text[:1] not in ("'", '"'):
            return text
        # The first matching quote must be the last character.
        if text.find(text[0], 1) != len(text) - 1:
            raise self._error(number, f"malformed quoted value {text}")
        return text[1:-1]


def _unquoted(text: str):
    """Yield `(index, char)` for each character outside a quoted token.

    A quote only opens where a token starts, so `don't` holds an apostrophe.
    """
    quote = None
    for index, char in enumerate(text):
        if quote:
            quote = None if char == quote else quote
        elif char in "'\"" and (index == 0 or text[index - 1] in " \t[,:-"):
            quote = char
        else:
            yield index, char


def _strip_comment(line: str) -> str:
    for index, char in _unquoted(line):
        if char == "#" and (index == 0 or line[index - 1].isspace()):
            return line[:index]
    return line


def _split_flow(inner: str) -> list[str]:
    commas = [index for index, char in _unquoted(inner) if char == ","]
    starts = [0] + [index + 1 for index in commas]
    return [inner[start:end] for start, end in zip(starts, commas + [len(inner)])]
