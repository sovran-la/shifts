"""Agent seats: loading them, collapsing `extends:` chains, mapping tools.

Bodies concatenate parent-first. Every other key is last-writer-wins, so a
child that names `tools:` replaces its parent's outright. `hooks:` is the one
exception: it folds per key, and `""` survives the fold as an explicit opt-out.

An overlay that extends a core seat also reaches the core seats built on it: a
rule added in `reviewer.md` holds for `reviewer-deep` too.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from pathlib import Path

from shifts_lib import ShiftsError
from shifts_lib.frontmatter import FrontmatterError, Node, parse_document

CORE_PREFIX = "core-"
# Seats other seats build on. They are never dispatched directly, and an overlay
# leaf of one (`default.md`) is a seat of its own, not a rule for every seat.
BASE_SEATS = ("core-default", "core-coding")
RUNTIMES = ("claude-code", "codex", "gemini", "opencode")
SCALAR_KEYS = ("name", "description", "extends", "runtime", "model")
TOOL_KEYS = ("tools", "disallowed")
TOOL_CATEGORIES = ("builtin", "mcp")
HOOK_KEYS = ("pre_work", "post_work", "timeout_secs")

CLAUDE_BUILTINS = {
    "read": ["Read"],
    "write": ["Write"],
    "edit": ["Edit"],
    "bash": ["Bash"],
    "grep": ["Grep"],
    "glob": ["Glob"],
    "agent": ["Agent", "SendMessage"],
}

_NAME = re.compile(r"[A-Za-z0-9_-][A-Za-z0-9._-]*")
_MCP = re.compile(r"([A-Za-z0-9_-]+)\.([A-Za-z0-9_-]+|\*)")


@dataclass
class Seat:
    """One seat, either as written in its file or with its chain folded in.

    `keys` holds only what was declared: scalars as strings, `tools` and
    `disallowed` as `{category: [names]}`, `hooks` as `{key: value}`.
    """

    name: str
    body: str
    keys: dict = field(default_factory=dict)
    chain: list[str] = field(default_factory=list)


def validate_name(name: str) -> str:
    """Reject any name that is unsafe to join onto a directory."""
    if ".." in name or not _NAME.fullmatch(name):
        raise ShiftsError(
            f"invalid name {name!r}: use only letters, digits, `.`, `_` and `-`, "
            "with no leading dot and no `..`"
        )
    return name


def read_text(path: Path) -> str:
    try:
        return path.read_text(encoding="utf-8")
    except (OSError, UnicodeDecodeError) as error:
        raise ShiftsError(f"cannot read {path}: {error}") from error


def parse_seat(name: str, source: str, text: str) -> Seat:
    """Parse one seat file, rejecting any key this grammar does not define."""
    nodes, body = parse_document(source, text)
    keys: dict = {}
    for key, node in nodes.items():
        if key in SCALAR_KEYS:
            value = _scalar(source, key, node)
            if value:
                keys[key] = value
        elif key in TOOL_KEYS:
            keys[key] = _tool_spec(source, key, node)
        elif key == "hooks":
            keys[key] = _hooks(source, node)
        else:
            known = ", ".join((*SCALAR_KEYS, *TOOL_KEYS, "hooks"))
            raise FrontmatterError(source, node.line, f"unknown key `{key}` - expected one of {known}")
    if "runtime" in keys and keys["runtime"] not in RUNTIMES:
        raise FrontmatterError(
            source,
            nodes["runtime"].line,
            f"unknown runtime `{keys['runtime']}` - expected one of {', '.join(RUNTIMES)}",
        )
    return Seat(name, body.strip(), keys, [name])


def _scalar(source: str, key: str, node: Node) -> str:
    # A bare `key:` parses as an empty map and means the same as `key: ""`.
    if node.value == {}:
        return ""
    if not isinstance(node.value, str):
        raise FrontmatterError(source, node.line, f"`{key}` expects a single value")
    return node.value.strip()


def _map(source: str, key: str, node: Node, allowed: tuple[str, ...]) -> dict[str, Node]:
    if not isinstance(node.value, dict):
        raise FrontmatterError(source, node.line, f"`{key}` expects {', '.join(allowed)} underneath")
    for child, value in node.value.items():
        if child not in allowed:
            raise FrontmatterError(
                source, value.line, f"unknown `{key}` key `{child}` - expected {', '.join(allowed)}"
            )
    return node.value


def _tool_spec(source: str, key: str, node: Node) -> dict[str, list[str]]:
    spec: dict[str, list[str]] = {category: [] for category in TOOL_CATEGORIES}
    for category, child in _map(source, key, node, TOOL_CATEGORIES).items():
        # A bare scalar reads as a list of one.
        items = child.value if isinstance(child.value, list) else [
            item for item in [_scalar(source, category, child)] if item
        ]
        for entry in items:
            if category == "builtin" and entry not in CLAUDE_BUILTINS:
                raise FrontmatterError(
                    source, child.line, f"unknown builtin tool `{entry}` - expected {', '.join(CLAUDE_BUILTINS)}"
                )
            if category == "mcp" and not _MCP.fullmatch(entry):
                raise FrontmatterError(
                    source, child.line, f"malformed mcp tool `{entry}` - expected `server.tool` or `server.*`"
                )
        spec[category] = items
    return spec


def _hooks(source: str, node: Node) -> dict[str, str]:
    hooks = {}
    for key, child in _map(source, "hooks", node, HOOK_KEYS).items():
        value = _scalar(source, key, child)
        if key == "timeout_secs" and value and not re.fullmatch(r"[0-9]+", value):
            raise FrontmatterError(source, child.line, "`timeout_secs` expects a whole number of seconds")
        hooks[key] = value
    return hooks


class SeatStore:
    """Seat files, with an optional overlay directory searched first."""

    def __init__(self, core_dir: Path, overlay_dir: Path | None = None):
        self.dirs = [core_dir] if overlay_dir is None else [overlay_dir, core_dir]
        for directory in self.dirs:
            if not directory.is_dir():
                raise ShiftsError(f"agent directory not found: {directory}")

    def names(self) -> list[str]:
        return sorted({path.stem for directory in self.dirs for path in directory.glob("*.md")})

    def find(self, name: str) -> Path | None:
        validate_name(name)
        candidates = (directory / f"{name}.md" for directory in self.dirs)
        return next((path for path in candidates if path.is_file()), None)

    def resolve(self, name: str) -> Seat:
        """Fold the whole `extends:` chain for `name` into one seat.

        A short name falls back to its core seat, so `builder` means the
        overlay's `builder.md` when there is one and `core-builder.md` when
        there is not.
        """
        if self.find(name) is None and self.find(CORE_PREFIX + name):
            name = CORE_PREFIX + name

        chain: list[Seat] = []
        current: str | None = name
        leaf = None
        while current:
            walked = [seat.name for seat in chain]
            if current in walked:
                raise ShiftsError(f"circular extends: {' -> '.join([*walked, current])}")
            path = self.find(current)
            if path is None:
                wanted_by = f" (extended by `{walked[-1]}`)" if walked else ""
                raise ShiftsError(
                    f"unknown agent `{current}`{wanted_by} - available: {', '.join(self.names())}"
                )
            seat = parse_seat(current, str(path), read_text(path))
            if leaf:
                # The leaf lends its rules, not its identity.
                seat.keys.pop("name", None)
            chain.append(seat)
            parent = seat.keys.get("extends")
            leaf = self._overlay_leaf(parent, [*walked, current])
            current = leaf or parent
        return _fold(chain[::-1])

    def _overlay_leaf(self, parent: str | None, walked: list[str]) -> str | None:
        """The overlay leaf to inherit through instead of the core seat `parent`.

        Only a leaf whose own chain leads back to `parent` counts, and only when
        going through it does not revisit a seat already in the chain.
        """
        if len(self.dirs) == 1 or not (parent or "").startswith(CORE_PREFIX) or parent in BASE_SEATS:
            return None
        leaf = parent[len(CORE_PREFIX) :]
        if not (self.dirs[0] / f"{leaf}.md").is_file():
            return None
        current: str | None = leaf
        seen = list(walked)
        while current != parent:
            path = self.find(current) if current and current not in seen else None
            if path is None:
                return None
            seen.append(current)
            current = parse_seat(current, str(path), read_text(path)).keys.get("extends")
        return leaf


def _fold(chain: list[Seat]) -> Seat:
    keys: dict = {}
    hooks: dict[str, str] = {}
    for seat in chain:
        keys.update(seat.keys)
        hooks.update(seat.keys.get("hooks", {}))
    if hooks:
        keys["hooks"] = hooks
    body = "\n\n".join(seat.body for seat in chain if seat.body)
    return Seat(chain[-1].name, body, keys, [seat.name for seat in chain])


def claude_tools(spec: dict[str, list[str]]) -> list[str]:
    """Translate a canonical tool spec into Claude Code tool names."""
    mapped: list[str] = []
    for name in spec["builtin"]:
        if name not in CLAUDE_BUILTINS:
            raise ShiftsError(f"unknown builtin tool `{name}` - expected {', '.join(CLAUDE_BUILTINS)}")
        mapped += CLAUDE_BUILTINS[name]
    for entry in spec["mcp"]:
        match = _MCP.fullmatch(entry)
        if not match:
            raise ShiftsError(f"malformed mcp tool `{entry}` - expected `server.tool` or `server.*`")
        mapped.append(f"mcp__{match[1]}__{match[2]}")
    return list(dict.fromkeys(mapped))
