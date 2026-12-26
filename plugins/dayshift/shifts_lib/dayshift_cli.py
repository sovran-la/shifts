"""`dayshift`: launch Claude Code with the dayshift plugin and optional isolation."""

from __future__ import annotations

import argparse
import os
import shlex
import sys
from collections.abc import Mapping
from pathlib import Path

from shifts_lib import ShiftsError, __version__
from shifts_lib.claude_iso import claude_isolation_args, is_isolated

ROOT = Path(__file__).resolve().parent.parent


def plugin_dir_for(root: Path = ROOT) -> Path:
    """Locate the dayshift plugin directory from either the repo or a vendored plugin."""
    if (root / ".claude-plugin" / "plugin.json").is_file():
        return root
    candidate = root / "plugins" / "dayshift"
    if (candidate / ".claude-plugin" / "plugin.json").is_file():
        return candidate
    raise ShiftsError(f"cannot locate dayshift plugin directory under {root}")


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="dayshift",
        allow_abbrev=False,
        description="Launch Claude Code with the dayshift plugin loaded. Any extra arguments "
        "(or arguments after `--`) are forwarded straight to `claude`.",
    )
    parser.add_argument("--version", action="version", version=f"shifts {__version__}")
    parser.add_argument(
        "--isolated",
        action="store_true",
        help="isolate from user MCPs, auto-memory, and ~/.claude/CLAUDE.md (or set SHIFTS_ISOLATED=1)",
    )
    parser.add_argument(
        "--dry-run",
        action="store_true",
        help="print the exact `claude` command without launching it",
    )
    return parser


def build_command(
    plugin_dir: Path,
    *,
    isolated: bool = False,
    passthrough: list[str] | None = None,
    env: Mapping[str, str] | None = None,
) -> list[str]:
    """Assemble the `claude` command line for a dayshift session."""
    extra = list(passthrough or ())
    if extra and extra[0] == "--":
        extra = extra[1:]
    iso = claude_isolation_args(persist_session=True, env=env) if isolated else []
    return ["claude", "--plugin-dir", str(plugin_dir), *iso, *extra]


def parse_args(argv: list[str] | None = None) -> tuple[argparse.Namespace, list[str]]:
    raw = list(sys.argv[1:] if argv is None else argv)
    if "--" in raw:
        idx = raw.index("--")
        own, passthrough = raw[:idx], raw[idx + 1 :]
        args = _parser().parse_args(own)
        return args, passthrough
    return _parser().parse_known_args(raw)


def main(argv: list[str] | None = None, root: Path = ROOT) -> int:
    args, passthrough = parse_args(argv)
    try:
        plugin_dir = plugin_dir_for(root)
        cmd = build_command(plugin_dir, isolated=is_isolated(args.isolated), passthrough=passthrough)
        if args.dry_run:
            print(shlex.join(cmd))
            return 0
        os.execvp(cmd[0], cmd)
    except ShiftsError as error:
        print(f"dayshift: {error}", file=sys.stderr)
        return 1
    except FileNotFoundError:
        print("dayshift: `claude` is not on PATH", file=sys.stderr)
        return 1
    return 0
