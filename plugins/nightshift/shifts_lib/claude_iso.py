"""Opt-in Claude Code isolation for clean-room dayshift and nightshift runs."""

from __future__ import annotations

import json
import os
from collections.abc import Mapping
from pathlib import Path

ISOLATED_ENV = "SHIFTS_ISOLATED"
_TRUTHY = frozenset({"1", "true", "yes", "on"})


def is_isolated(flag: bool, env: Mapping[str, str] | None = None) -> bool:
    """Return True when `--isolated` is passed or `SHIFTS_ISOLATED` is truthy."""
    if flag:
        return True
    source = os.environ if env is None else env
    return source.get(ISOLATED_ENV, "").strip().lower() in _TRUTHY


def claude_dir(env: Mapping[str, str] | None = None) -> Path:
    """Resolve the active Claude config directory (respecting `CLAUDE_CONFIG_DIR`)."""
    source = os.environ if env is None else env
    raw = source.get("CLAUDE_CONFIG_DIR", "").strip()
    return Path(raw).expanduser() if raw else Path.home() / ".claude"


def claude_isolation_args(*, persist_session: bool = False, env: Mapping[str, str] | None = None) -> list[str]:
    """Claude CLI flags that strip user MCPs, auto-memory, and user CLAUDE.md.

    Keeps OAuth auth and the repo's own `CLAUDE.md` / `@AGENTS.md` intact.
    """
    args = ["--setting-sources", "project,local", "--strict-mcp-config"]
    if not persist_session:
        args.append("--no-session-persistence")
    settings = {
        "attribution": {"commit": "", "pr": "", "sessionUrl": False},
        "includeCoAuthoredBy": False,
        "autoMemoryEnabled": False,
        "claudeMdExcludes": [str(claude_dir(env) / "CLAUDE.md")],
    }
    args += ["--settings", json.dumps(settings, separators=(",", ":"))]
    return args
