"""`shifts-fetch`: compose canonical prompts and render Claude Code subagents."""

from __future__ import annotations

import argparse
import json
import os
import re
import shlex
import shutil
import sys
from pathlib import Path

from shifts_lib import ShiftsError, __version__
from shifts_lib.resolve import (
    BASE_SEATS,
    CORE_PREFIX,
    Seat,
    SeatStore,
    claude_tools,
    read_text,
    validate_name,
)

# Extra files a skill's prompt is not complete without.
SKILL_APPENDICES = {"nightshift": ["trackers/github-issues.md", "trackers/todo-dir.md"]}
TEMPLATES = (
    "AGENTS.md",
    "CLAUDE.md",
    "REVIEW.md",
    "SPEC.md",
    "area-spec.md",
    "plan.md",
    "todo.md",
    "untested.md",
)
EMIT_MARKER = "<!-- shifts "
FETCH = Path(__file__).resolve().parent.parent / "bin" / "shifts-fetch"


def repo_root() -> Path:
    """The shifts checkout to read from: `SHIFTS_REPO`, or the one we run from."""
    override = os.environ.get("SHIFTS_REPO")
    root = Path(override).resolve() if override else Path(__file__).resolve().parent.parent
    if not (root / "core").is_dir():
        raise ShiftsError(f"not a shifts repo (no core/ directory): {root}")
    return root


def seat_store() -> SeatStore:
    overlay = os.environ.get("SHIFTS_OVERLAY_DIR")
    return SeatStore(repo_root() / "core" / "agents", Path(overlay) if overlay else None)


def provenance(what: str) -> str:
    return f"{EMIT_MARKER}{__version__} {what} -->"


def localize(text: str) -> str:
    """Make the `shifts-fetch` commands in a prompt run this copy of it.

    A plugin carries its own copy, which may not be on PATH or may come after
    another version. Whoever follows the prompt needs the one that wrote it.
    """
    on_path = shutil.which("shifts-fetch")
    if on_path and Path(on_path).resolve() == FETCH:
        return text
    command = shlex.quote(str(FETCH))
    return re.sub(r"\bshifts-fetch (?=(?:skill|agent|template) )", lambda _: f"{command} ", text)


def _read_named(kind: str, name: str, suffix: str = "") -> str:
    """Read `core/<kind>s/<name><suffix>`, listing what exists on a miss."""
    directory = repo_root() / "core" / f"{kind}s"
    path = directory / f"{validate_name(name)}{suffix}"
    if not path.is_file():
        available = ", ".join(sorted(p.name[: len(p.name) - len(suffix)] for p in directory.glob("*.md")))
        raise ShiftsError(f"unknown {kind} `{name}` - available: {available or 'none'}")
    return read_text(path)


def fetch_skill(name: str) -> str:
    parts = [_read_named("skill", name, ".md")]
    parts += [read_text(repo_root() / extra) for extra in SKILL_APPENDICES.get(name, [])]
    body = "\n\n".join(part.strip() for part in parts)
    return f"{provenance(f'core/skills/{name}.md')}\n{localize(body)}\n"


def fetch_agent(name: str) -> str:
    return localize(seat_store().resolve(name).body) + "\n"


def fetch_template(name: str) -> str:
    validate_name(name)
    directory = repo_root() / "core" / "templates"
    path = directory / name
    if name not in TEMPLATES or not path.is_file():
        available = ", ".join(sorted(p.name for p in directory.glob("*.md") if p.name in TEMPLATES))
        raise ShiftsError(f"unknown template `{name}` - available: {available or 'none'}")
    return read_text(path)


def emit_claude(out: Path) -> list[Path]:
    """Render every dispatchable seat into `out` as a Claude Code subagent."""
    store = seat_store()
    rendered: dict[Path, str] = {}
    declared: dict[str, str] = {}
    for short in sorted({_short_name(name) for name in store.names() if name not in BASE_SEATS}):
        seat = store.resolve(short)
        if seat.keys.get("runtime", "claude-code") != "claude-code":
            print(f"shifts-fetch: skipped {short}: runtime is {seat.keys['runtime']}", file=sys.stderr)
            continue
        name = seat.keys.get("name", short)
        if name in declared:
            raise ShiftsError(f"agents `{declared[name]}` and `{short}` both declare the name `{name}`")
        declared[name] = short
        rendered[out / f"{short}.md"] = render_claude(name, seat)

    # Everything has rendered and every target is ours before anything is written.
    try:
        out.mkdir(parents=True, exist_ok=True)
        for path in rendered:
            # Writing follows a link, even a dangling one, to outside `out`.
            if path.is_symlink():
                raise ShiftsError(f"refusing to write through {path}: it is a symbolic link")
            if path.exists() and EMIT_MARKER not in read_text(path):
                raise ShiftsError(f"refusing to overwrite {path}: shifts did not generate it")
        for path, text in rendered.items():
            path.write_text(text, encoding="utf-8")
    except OSError as error:
        raise ShiftsError(f"cannot write to {out}: {error}") from error
    return list(rendered)


def _short_name(name: str) -> str:
    return name[len(CORE_PREFIX) :] if name.startswith(CORE_PREFIX) else name


def render_claude(name: str, seat: Seat) -> str:
    if not re.fullmatch(r"[a-z0-9]+(-[a-z0-9]+)*", name):
        raise ShiftsError(f"agent `{seat.name}`: Claude Code needs a lowercase-hyphen name, got {name!r}")
    # Claude Code reads a missing `tools:` as every tool, so never leave it out.
    for key in ("description", "tools"):
        if not seat.keys.get(key):
            raise ShiftsError(f"agent `{seat.name}` declares no `{key}`")
    try:
        tools = claude_tools(seat.keys["tools"])
        disallowed = claude_tools(seat.keys.get("disallowed", {"builtin": [], "mcp": []}))
    except ShiftsError as error:
        raise ShiftsError(f"agent `{seat.name}`: {error}") from error
    if not tools:
        raise ShiftsError(f"agent `{seat.name}` declares no `tools`")

    # A JSON string is a valid double-quoted YAML scalar.
    header = [f"name: {name}", f"description: {json.dumps(seat.keys['description'], ensure_ascii=False)}"]
    header.append(f"tools: {', '.join(tools)}")
    if disallowed:
        header.append(f"disallowedTools: {', '.join(disallowed)}")
    if "model" in seat.keys:
        header.append(f"model: {json.dumps(seat.keys['model'])}")
    chain = " + ".join(seat.chain)
    return "\n".join(["---", *header, "---", provenance(chain), "", seat.body, ""])


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="shifts-fetch",
        description="Print canonical shifts prompts, or render them as Claude Code subagents.",
        epilog="Environment: SHIFTS_REPO overrides the shifts checkout to read from. "
        "SHIFTS_OVERLAY_DIR names a directory of agent files searched before core/agents/.",
    )
    parser.add_argument("--version", action="version", version=f"shifts {__version__}")
    parser.add_argument("--emit", choices=["claude"], help="render every dispatchable seat; needs --out")
    parser.add_argument("--out", type=Path, metavar="DIR", help="directory --emit writes to")
    commands = parser.add_subparsers(dest="command", metavar="{skill,agent,template}")
    for command, summary in (
        ("skill", "print a skill prompt"),
        ("agent", "print an agent prompt with its extends chain resolved"),
        ("template", "print a repo template"),
    ):
        commands.add_parser(command, help=summary).add_argument("name")
    return parser


def main(argv: list[str] | None = None) -> int:
    parser = _parser()
    args = parser.parse_args(argv)
    if bool(args.emit) == bool(args.command):
        parser.error("give one of: skill <name>, agent <name>, template <name>, --emit claude --out <dir>")
    if bool(args.emit) != bool(args.out):
        parser.error("--emit and --out go together")
    try:
        if args.emit:
            for path in emit_claude(args.out):
                print(path)
        else:
            fetch = {"skill": fetch_skill, "agent": fetch_agent, "template": fetch_template}
            sys.stdout.write(fetch[args.command](args.name))
    except ShiftsError as error:
        print(f"shifts-fetch: {error}", file=sys.stderr)
        return 1
    return 0
