"""`nightshift`: start one unattended run with the right directory and flags.

The run itself is the canonical `nightshift` prompt. This launcher finds the
main checkout, makes the state directory, refuses to start over a live lock,
and replaces itself with the agent runtime. The run takes and releases the lock.
"""

from __future__ import annotations

import argparse
import os
import shlex
import shutil
import subprocess
import sys
import time
from pathlib import Path

from shifts_lib import ShiftsError, __version__

RUNTIMES = ("claude", "codex")
FETCH = Path(__file__).resolve().parent.parent / "bin" / "shifts-fetch"

EXIT_FAILED = 1  # argparse uses 2 for bad flags
EXIT_LOCKED = 3


class LockedError(ShiftsError):
    """Another run holds this checkout's lock."""


def _git(repo: Path, *args: str) -> str:
    try:
        done = subprocess.run(["git", "-C", str(repo), *args], capture_output=True, text=True)
    except FileNotFoundError as error:
        raise ShiftsError("git is not installed or not on PATH") from error
    if done.returncode:
        raise ShiftsError(f"{repo}: {done.stderr.strip() or 'git failed'}")
    return done.stdout.rstrip("\n")


def main_checkout(repo: Path) -> Path:
    """The repo's main checkout, from anywhere inside it or a linked worktree."""
    if not repo.is_dir():
        raise ShiftsError(f"not a directory: {repo}")
    absolute = ("rev-parse", "--path-format=absolute")
    if _git(repo, *absolute, "--git-dir") == _git(repo, *absolute, "--git-common-dir"):
        return Path(_git(repo, "rev-parse", "--show-toplevel"))
    # In a linked worktree. Git always lists the main one first.
    first = _git(repo, "worktree", "list", "--porcelain").split("\n\n")[0].splitlines()
    if "bare" in first:
        raise ShiftsError(f"{repo}: this worktree belongs to a bare repo, which has no main checkout")
    return Path(first[0][len("worktree ") :])


def prepare_state_dir(checkout: Path) -> Path:
    state_dir = checkout.with_name(f"{checkout.name}.nightshift")
    try:
        state_dir.mkdir(exist_ok=True)
    except OSError as error:
        raise ShiftsError(f"cannot create state directory {state_dir}: {error}") from error
    return state_dir


def check_lock(state_dir: Path) -> None:
    lock = state_dir / "run.lock"
    try:
        age = time.time() - lock.lstat().st_mtime
    except FileNotFoundError:
        return
    try:
        owner = " ".join(lock.read_text(encoding="utf-8", errors="replace").split())[:200]
    except OSError:
        owner = ""
    raise LockedError(
        f"another run is active: {lock} is {format_age(age)} old (run: {owner or 'unknown'}). "
        "If you are sure that run is dead, delete the lock and try again."
    )


def format_age(seconds: float) -> str:
    minutes = max(0, int(seconds)) // 60
    if minutes < 1:
        return "less than a minute"
    days, hours, minutes = minutes // 1440, minutes // 60 % 24, minutes % 60
    parts = [f"{value}{unit}" for value, unit in ((days, "d"), (hours, "h"), (minutes, "m")) if value]
    return " ".join(parts)


def build_prompt(args: argparse.Namespace, state_dir: Path) -> str:
    fetch = shlex.quote(str(FETCH))
    return (
        f"Run `{fetch} skill nightshift` and read all of its output. It is your instructions for "
        "this unattended run. Follow it exactly. Where it calls `shifts-fetch`, use "
        f"`{fetch}`.\n\n"
        "Settings:\n"
        f"- limit: {args.limit}\n"
        f"- max: {args.max}\n"
        f"- base: {args.base or 'the default branch of the repo'}\n"
        f"- state-dir: {state_dir}\n"
    )


def build_command(args: argparse.Namespace, checkout: Path, state_dir: Path) -> list[str]:
    model = ["--model", args.model] if args.model else []
    prompt = build_prompt(args, state_dir)
    if args.runtime == "claude":
        # --add-dir takes several values, so a flag has to follow it.
        return ["claude", "--permission-mode", "auto", "--add-dir", str(state_dir), *model, "-p", prompt]
    # Codex's sandbox has no network by default, and commits made in a worktree
    # write to the main checkout's git directory.
    git_dir = _git(checkout, "rev-parse", "--path-format=absolute", "--git-common-dir")
    sandbox = ["--sandbox", "workspace-write", "-c", "sandbox_workspace_write.network_access=true"]
    return ["codex", "exec", *sandbox, "--add-dir", str(state_dir), "--add-dir", git_dir, *model, prompt]


def _positive(text: str) -> int:
    if not text.isascii() or not text.isdigit() or int(text) < 1:
        raise argparse.ArgumentTypeError(f"expected a whole number above zero, got {text!r}")
    return int(text)


def _word(text: str) -> str:
    """A value that cannot be mistaken for a flag or break the prompt's lines."""
    if not text or text.startswith("-") or not text.isprintable() or " " in text:
        raise argparse.ArgumentTypeError(f"invalid value {text!r}")
    return text


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="nightshift",
        description="Work through a repo's GitHub issues labeled `nightshift`, unattended. "
        "Opens PRs and never merges them.",
        epilog="Exit codes: 1 cannot start, 2 bad flags, 3 another run is active. "
        "Once started, the exit code is the runtime's.",
    )
    parser.add_argument("--version", action="version", version=f"shifts {__version__}")
    parser.add_argument("--limit", type=_positive, default=3, metavar="N", help="issues built at once (default 3)")
    parser.add_argument("--max", type=_positive, default=5, metavar="N", help="issues built in total (default 5)")
    parser.add_argument("--base", type=_word, metavar="BRANCH", help="base branch (default: the repo's)")
    parser.add_argument("--model", type=_word, metavar="MODEL", help="model for the run (default: the runtime's)")
    parser.add_argument("--runtime", choices=RUNTIMES, default="claude", help="agent CLI to run (default claude)")
    parser.add_argument("--repo", type=Path, default=Path("."), metavar="PATH", help="repo to work on (default: here)")
    parser.add_argument("--dry-run", action="store_true", help="print the command instead of running it")
    return parser


def launch(args: argparse.Namespace) -> int:
    checkout = main_checkout(args.repo)
    state_dir = prepare_state_dir(checkout)
    check_lock(state_dir)
    command = build_command(args, checkout, state_dir)
    if args.dry_run:
        print(f"cd {shlex.quote(str(checkout))} && {shlex.join(command)}")
        return 0
    if shutil.which(command[0]) is None:
        raise ShiftsError(f"{command[0]} is not installed or not on PATH")
    print(f"nightshift: starting in {checkout}; the report will be {state_dir / 'report.md'}", file=sys.stderr)
    try:
        os.chdir(checkout)
        os.execvp(command[0], command)
    except OSError as error:
        raise ShiftsError(f"cannot start {command[0]}: {error}") from error


def main(argv: list[str] | None = None) -> int:
    args = _parser().parse_args(argv)
    try:
        return launch(args)
    except ShiftsError as error:
        print(f"nightshift: {error}", file=sys.stderr)
        return EXIT_LOCKED if isinstance(error, LockedError) else EXIT_FAILED
