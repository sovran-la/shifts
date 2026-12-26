"""Git for a nightshift run: the checkout, its state directory, lock, and worktrees.

Nothing here deletes a branch, forces a push, or touches the main checkout's files.
"""

from __future__ import annotations

import os
import re
import threading
import time
from pathlib import Path

from shifts_lib import ShiftsError, proc

QUICK = 120
NETWORK = 600  # a push runs the repo's own hooks

_adding = threading.Lock()


class LockedError(ShiftsError):
    """Another run holds this checkout's lock."""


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


# --- the lock -------------------------------------------------------------


class RunLock:
    """One run per checkout. Creates the state directory; releases only its own lock."""

    def __init__(self, state_dir: Path, run_id: str):
        self.path = state_dir / "run.lock"
        self.run_id = run_id

    def __enter__(self) -> RunLock:
        try:
            self.path.parent.mkdir(exist_ok=True)
            handle = os.open(self.path, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o644)
        except FileExistsError as error:
            message = describe_lock(self.path.parent)
            if message is None:
                raise ShiftsError(f"cannot create state directory {self.path.parent}: it is not a directory") from error
            raise LockedError(message) from error
        except OSError as error:
            raise ShiftsError(f"cannot create {self.path}: {error}") from error
        try:
            with os.fdopen(handle, "w", encoding="utf-8") as lock:
                handle = -1
                lock.write(f"{self.run_id}\n")
        except OSError as error:
            if handle >= 0:
                os.close(handle)
            self.path.unlink(missing_ok=True)
            raise ShiftsError(f"cannot write {self.path}: {error}") from error
        except BaseException:
            # `__exit__` does not run for a lock that was never entered.
            if handle >= 0:
                os.close(handle)
            self.path.unlink(missing_ok=True)
            raise
        return self

    def __exit__(self, *_) -> None:
        try:
            if self.path.read_text(encoding="utf-8").split() == [self.run_id]:
                self.path.unlink()
        except OSError:
            pass


def describe_lock(state_dir: Path) -> str | None:
    """Who holds the lock and for how long, or None when nobody does."""
    lock = state_dir / "run.lock"
    try:
        age = time.time() - lock.lstat().st_mtime
    except (FileNotFoundError, NotADirectoryError):
        return None
    except OSError as error:
        raise ShiftsError(f"cannot inspect {lock}: {error}") from error
    try:
        owner = " ".join(lock.read_text(encoding="utf-8", errors="replace").split())[:200]
    except OSError:
        owner = ""
    return (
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
