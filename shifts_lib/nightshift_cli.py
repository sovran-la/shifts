"""`nightshift`: the flags, and what a dry run prints. The run is nightshift_runner."""

from __future__ import annotations

import argparse
import shlex
import sys
from pathlib import Path

from shifts_lib import ShiftsError, __version__, nightshift_agent, nightshift_git, nightshift_runner
from shifts_lib.claude_iso import is_isolated
from shifts_lib.nightshift_model import TRACKERS, Settings

EXIT_FAILED = 1  # argparse uses 2 for bad flags
EXIT_LOCKED = 3

_TRACKER_DESCRIPTIONS = {
    "auto": "auto (GitHub issues labeled `nightshift`, else docs/todo/*.md)",
    "issues": "issues (GitHub issues labeled `nightshift`)",
    "todo": "todo (docs/todo/*.md)",
}


def _positive(text: str) -> int:
    if not text.isascii() or not text.isdigit() or int(text) < 1:
        raise argparse.ArgumentTypeError(f"expected a whole number above zero, got {text!r}")
    return int(text)


def _word(text: str) -> str:
    """A value that cannot be mistaken for a flag or break a prompt's lines."""
    if not text or text.startswith("-") or not text.isprintable() or " " in text:
        raise argparse.ArgumentTypeError(f"invalid value {text!r}")
    return text


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="nightshift",
        description="Work through a repo's GitHub issues labeled `nightshift` or `docs/todo/` items, "
        "unattended. Opens PRs and never merges them.",
        epilog="Exit codes: 0 the run finished, even if some items did not; 1 it could not start or "
        "stopped early; 2 bad flags; 3 another run is active.",
    )
    parser.add_argument("--version", action="version", version=f"shifts {__version__}")
    parser.add_argument("--limit", type=_positive, default=3, metavar="N", help="items worked on at once (default 3)")
    parser.add_argument("--max", type=_positive, default=5, metavar="N", help="items built in total (default 5)")
    parser.add_argument("--base", type=_word, metavar="BRANCH", help="base branch (default: the repo's)")
    parser.add_argument("--model", type=_word, metavar="MODEL", help="model for the workers (default: the runtime's)")
    parser.add_argument(
        "--runtime",
        choices=nightshift_agent.RUNTIMES,
        default="claude",
        help="agent CLI for the workers (default claude; codex is experimental)",
    )
    parser.add_argument(
        "--tracker",
        choices=TRACKERS,
        default="auto",
        help="work queue: auto, issues, or todo (default auto)",
    )
    parser.add_argument("--repo", type=Path, default=Path("."), metavar="PATH", help="repo to work on (default: here)")
    parser.add_argument(
        "--isolated",
        action="store_true",
        help="isolate Claude workers from user MCPs, auto-memory, and ~/.claude/CLAUDE.md (or set SHIFTS_ISOLATED=1)",
    )
    parser.add_argument("--dry-run", action="store_true", help="print what would run; create, lock, and fetch nothing")
    return parser


def describe(settings: Settings) -> str:
    """The plan and the exact worker commands. Computed only: a dry run changes nothing."""
    run_dir = settings.state_dir / "runs/<run-id>"
    lines = [
        f"checkout:  {settings.checkout}",
        f"state dir: {settings.state_dir}",
        f"base:      {settings.base or 'the default branch of the repo'}",
        f"tracker:   {_TRACKER_DESCRIPTIONS[settings.tracker]}",
        f"limit:     {settings.limit} at once, {settings.max} built in total",
    ]
    if settings.isolated:
        lines.append("isolated:  yes (project settings only; user MCPs and CLAUDE.md excluded)")
    for name, cwd in (
        ("classify", run_dir / "base"),
        ("build", run_dir / "<n>-<slug>"),
        ("review", run_dir / "<n>-<slug>"),
    ):
        job = nightshift_agent.Job(name, cwd, run_dir / "issue-<n>", {})
        command = nightshift_agent.command(settings, job, "<prompt>")
        lines += ["", f"{name}, once per issue:", f"  cd {shlex.quote(str(cwd))} && {shlex.join(command)}"]
    return "\n".join([*lines, "", f"<prompt> is `{nightshift_agent.FETCH} skill nightshift` and the job's facts."])


def main(argv: list[str] | None = None) -> int:
    args = _parser().parse_args(argv)
    try:
        checkout = nightshift_git.main_checkout(args.repo)
        state_dir = nightshift_git.state_dir_for(checkout)
        isolated = is_isolated(args.isolated)
        if isolated and args.runtime != "claude":
            raise ShiftsError("--isolated is currently supported for --runtime claude only")
        settings = Settings(
            checkout, state_dir, args.limit, args.max, args.base, args.model, args.runtime, args.tracker, isolated
        )
        if not args.dry_run:
            return nightshift_runner.execute(settings)
        print(describe(settings))
        locked = nightshift_git.describe_lock(state_dir)
        if locked:
            print(f"nightshift: note: {locked}", file=sys.stderr)
        return 0
    except ShiftsError as error:
        print(f"nightshift: {error}", file=sys.stderr)
        return EXIT_LOCKED if isinstance(error, nightshift_git.LockedError) else EXIT_FAILED
    except nightshift_runner.Interrupted as error:
        return 128 + error.number
