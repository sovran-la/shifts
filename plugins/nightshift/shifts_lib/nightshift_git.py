"""Git for a nightshift run: the checkout, its state directory, lock, and worktrees.

Nothing here deletes a branch, forces a push, or touches the main checkout's files.
"""

from __future__ import annotations

import os
import re
import threading
from pathlib import Path

from shifts_lib import ShiftsError, proc
from shifts_lib.nightshift_lock import LockedError, RunLock, describe_lock, format_age, parse_lock

__all__ = [
    "LockedError",
    "RunLock",
    "add_base_worktree",
    "add_worktree",
    "common_dir",
    "describe_lock",
    "fetch_base",
    "format_age",
    "git",
    "git_ok",
    "head",
    "is_clean",
    "main_checkout",
    "parse_lock",
    "push",
    "remove_worktree",
    "slugify",
    "state_dir_for",
    "tree_problem",
]

QUICK = 120
NETWORK = 600  # a push runs the repo's own hooks

_adding = threading.Lock()


def git(repo: Path, *args: str, timeout: float = QUICK) -> str:
    done = proc.run(["git", "-C", str(repo), *args], Path("."), timeout)
    if done.timed_out:
        raise ShiftsError(f"{repo}: git {args[0]} took longer than {timeout}s")
    if done.code:
        raise ShiftsError(f"{repo}: {done.err.strip() or f'git {args[0]} failed'}")
    return done.out.rstrip("\n")


def git_ok(repo: Path, *args: str) -> bool:
    return proc.run(["git", "-C", str(repo), *args], Path("."), QUICK).code == 0


# --- the checkout ---------------------------------------------------------


def common_dir(repo: Path) -> Path:
    """The git directory that every worktree of `repo` shares."""
    # Git may answer relative to `repo`. Joining an absolute answer leaves it alone.
    return (repo / git(repo, "rev-parse", "--git-common-dir")).resolve()


def main_checkout(repo: Path) -> Path:
    """The repo's main checkout, from anywhere inside it or a linked worktree."""
    if not repo.is_dir():
        raise ShiftsError(f"not a directory: {repo}")
    shared = common_dir(repo)
    if (repo / git(repo, "rev-parse", "--git-dir")).resolve() == shared:
        return Path(git(repo, "rev-parse", "--show-toplevel"))

    # In a linked worktree. Git lists the main one first, but for a submodule or a
    # separate git directory that entry is the git directory, not the checkout.
    first = git(repo, "worktree", "list", "--porcelain").split("\n\n")[0].splitlines()
    if "bare" in first:
        raise ShiftsError(f"{repo}: this worktree belongs to a bare repo, which has no main checkout")
    candidates = [Path(first[0][len("worktree ") :])]
    if git_ok(repo, "config", "--file", str(shared / "config"), "core.worktree"):
        candidates.append(shared / git(repo, "config", "--file", str(shared / "config"), "core.worktree"))
    for candidate in candidates:
        if _is_main_checkout(candidate, shared):
            return candidate.resolve()
    raise ShiftsError(f"{repo}: cannot tell where the main checkout is - run this from the main checkout")


def _is_main_checkout(path: Path, shared: Path) -> bool:
    if not path.is_dir():
        return False
    try:
        top = Path(git(path, "rev-parse", "--show-toplevel"))
        return top.resolve() == path.resolve() and common_dir(path) == shared
    except ShiftsError:
        return False


def state_dir_for(checkout: Path) -> Path:
    """Where a run keeps its lock, worktrees, and reports. Computed, not created."""
    if not checkout.name:
        raise ShiftsError(f"cannot place a state directory next to {checkout}")
    return checkout.with_name(f"{checkout.name}.nightshift")


# --- base, branches, and worktrees ----------------------------------------


def fetch_base(checkout: Path, base: str) -> str:
    """Fetch `base` from origin and return the commit it is at."""
    remote = f"refs/remotes/origin/{base}"
    git(checkout, "fetch", "--quiet", "origin", f"+refs/heads/{base}:{remote}", timeout=NETWORK)
    return git(checkout, "rev-parse", "--verify", f"{remote}^{{commit}}")


def add_base_worktree(checkout: Path, path: Path, sha: str) -> None:
    git(checkout, "worktree", "add", "--quiet", "--detach", str(path), sha, timeout=NETWORK)


def add_worktree(checkout: Path, path: Path, wanted: str, sha: str) -> str:
    """Create `path` on a new branch from `sha`. Returns the branch, suffixed if taken."""
    with _adding:
        branch, suffix = wanted, 1
        while git_ok(checkout, "show-ref", "--verify", "--quiet", f"refs/heads/{branch}") or git(
            checkout, "ls-remote", "origin", f"refs/heads/{branch}"
        ):
            suffix += 1
            branch = f"{wanted}-{suffix}"
        git(checkout, "worktree", "add", "--quiet", "-b", branch, str(path), sha, timeout=NETWORK)
        return branch


def head(worktree: Path) -> str:
    return git(worktree, "rev-parse", "HEAD")


def is_clean(worktree: Path) -> bool:
    return not git(worktree, "status", "--porcelain")


def tree_problem(worktree: Path, branch: str, base_sha: str) -> str | None:
    """Why the commits here are not simply new work on `branch`, if they are not."""
    if not git_ok(worktree, "symbolic-ref", "--quiet", "HEAD") or (
        git(worktree, "symbolic-ref", "HEAD") != f"refs/heads/{branch}"
    ):
        return f"the worker left the worktree on something other than {branch}"
    if not git_ok(worktree, "merge-base", "--is-ancestor", base_sha, "HEAD"):
        return "the worker rewrote history: the branch no longer contains its base commit"
    return None


def push(worktree: Path, branch: str) -> str:
    """Push `branch`, never forced. Returns the commit now on origin."""
    sha = head(worktree)
    git(worktree, "push", "--quiet", "origin", f"{sha}:refs/heads/{branch}", timeout=NETWORK)
    return sha


def remove_worktree(checkout: Path, path: Path, force: bool = False) -> None:
    git(checkout, "worktree", "remove", *(["--force"] if force else []), str(path))


def slugify(text: str) -> str:
    slug = re.sub(r"[^a-z0-9]+", "-", text.lower()).strip("-")[:40].strip("-")
    return slug or "issue"
