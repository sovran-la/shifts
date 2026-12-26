"""The repo's verifier: the one command under `## Verifier` in its AGENTS.md."""

from __future__ import annotations

import re
from pathlib import Path

from shifts_lib import ShiftsError, proc

TIMEOUT = 3600
_PLACEHOLDER = re.compile(r"<(format check|lint|typecheck|build|test|command)>")


def read_verifier(root: Path) -> str:
    """The verifier command. Anything but exactly one is an error, never a guess."""
    path = root / "AGENTS.md"
    hint = "- run /dayshift:init to record one"
    try:
        lines = path.read_text(encoding="utf-8").splitlines()
    except (OSError, UnicodeDecodeError) as error:
        raise ShiftsError(f"no verifier: cannot read AGENTS.md on the base branch {hint}") from error
    block = _first_block(lines)
    if block is None:
        raise ShiftsError(f"no verifier: AGENTS.md has no code block under `## Verifier` {hint}")
    # A trailing backslash continues a line, as in the shell.
    joined = "\n".join(block).replace("\\\n", " ")
    commands = [line.strip() for line in joined.splitlines() if line.strip() and not line.strip().startswith("#")]
    if len(commands) != 1:
        raise ShiftsError(f"the verifier in AGENTS.md has to be one command, found {len(commands)} {hint}")
    if _PLACEHOLDER.search(commands[0]):
        raise ShiftsError(f"the verifier in AGENTS.md is still the template's placeholder {hint}")
    return commands[0]


def _first_block(lines: list[str]) -> list[str] | None:
    """The first fenced block between `## Verifier` and the next heading."""
    inside = False
    block: list[str] | None = None
    for line in lines:
        fence = line.strip().startswith("```")
        if block is not None:
            if fence:
                return block
            block.append(line)
        elif re.fullmatch(r"##\s+Verifier\s*", line, re.IGNORECASE):
            inside = True
        elif inside and fence:
            block = []
        elif inside and re.match(r"#{1,2}\s", line):
            return None
    return None


def run_verifier(command: str, worktree: Path, log: Path) -> str | None:
    """Run the verifier. Returns None when it passes, or what went wrong."""
    done = proc.run(["sh", "-c", command], worktree, TIMEOUT, log=log)
    if done.timed_out:
        return f"the verifier ran longer than {TIMEOUT // 60} minutes"
    return f"the verifier exited {done.code}" if done.code else None
