"""Finding the main checkout, the lock, and worktrees, against real git repos."""

import json
import os
import socket
import unittest
from pathlib import Path
from unittest import mock

from helpers import run
from nightshift_case import NightshiftCase
from shifts_lib import ShiftsError, proc
from shifts_lib import nightshift_git as ng


class MainCheckout(NightshiftCase):
    def finds(self, places, expected):
        for place in places:
            with self.subTest(str(place)):
                self.assertEqual(ng.main_checkout(place), expected)

    def test_plain_repo_from_everywhere(self):
        self.git("worktree", "add", "-q", "--detach", self.tmp / "linked")
        self.finds((self.repo, self.repo / "src/a1", self.tmp / "linked", self.tmp / "linked/src"), self.repo)
        self.assertEqual(ng.state_dir_for(self.repo), self.state_dir)

    def test_submodule_and_its_worktree_agree(self):
        parent = self.tmp / "parent"
        self.git("init", "-q", parent, cwd=self.tmp)
        self.git("-c", "protocol.file.allow=always", "submodule", "add", "-q", self.origin, "sub", cwd=parent)
        self.git("worktree", "add", "-q", "--detach", self.tmp / "sub-linked", cwd=parent / "sub")
        self.finds((parent / "sub", parent / "sub/src", self.tmp / "sub-linked"), parent / "sub")

    def test_a_separate_git_dir_is_found_or_refused_never_guessed(self):
        split = self.tmp / "split"
        self.git("clone", "-q", "--separate-git-dir", self.tmp / "meta.git", self.origin, split, cwd=self.tmp)
        self.git("worktree", "add", "-q", "--detach", self.tmp / "split-linked", cwd=split)
        self.finds((split, split / "src"), split)
        with self.assertRaisesRegex(ShiftsError, "run this from the main checkout"):
            ng.main_checkout(self.tmp / "split-linked")

    def test_a_main_checkout_that_is_gone_or_replaced(self):
        linked = self.tmp / "linked"
        self.git("worktree", "add", "-q", "--detach", linked)
        listed = ng.git(linked, "worktree", "list", "--porcelain")
        impostor = self.tmp / "impostor"
        self.git("init", "-q", impostor, cwd=self.tmp)
        plain = self.tmp / "plain"
        plain.mkdir()
        real = ng.git
        for path in (self.tmp / "gone", impostor, plain):
            def fake(repo, *args, path=path, **options):
                if args[:2] == ("worktree", "list"):
                    return listed.replace(f"worktree {self.repo}\n", f"worktree {path}\n")
                return real(repo, *args, **options)

            with self.subTest(path.name), mock.patch.object(ng, "git", fake):
                with self.assertRaisesRegex(ShiftsError, "run this from the main checkout"):
                    ng.main_checkout(linked)

    def test_places_that_are_not_a_checkout(self):
        plain = self.tmp / "plain"
        plain.mkdir()
        bare_linked = self.tmp / "wt"
        self.git("worktree", "add", "-q", "--detach", bare_linked, cwd=self.origin)
        for place, message in (
            (plain, "not a git repository"),
            (self.tmp / "gone", "not a directory"),
            (self.repo / ".git", "must be run in a work tree"),
            (self.origin, "must be run in a work tree"),
            (bare_linked, "belongs to a bare repo"),
        ):
            with self.subTest(str(place)), self.assertRaisesRegex(ShiftsError, message):
                ng.main_checkout(place)

    def test_root_checkout_cannot_have_a_sibling_state_dir(self):
        with self.assertRaisesRegex(ShiftsError, "cannot place a state directory next to /"):
            ng.state_dir_for(Path("/"))


class Lock(NightshiftCase):
    def test_exclusive_and_released_after_a_crash(self):
        lock = self.state_dir / "run.lock"
        with self.assertRaises(ZeroDivisionError):
            with ng.RunLock(self.state_dir, "one"):
                meta = json.loads(lock.read_text())
                self.assertEqual(
                    (meta["run"], meta["pid"], meta["hostname"]),
                    ("one", os.getpid(), socket.gethostname()),
                )
                self.assertTrue(meta["started"])
                with self.assertRaisesRegex(ng.LockedError, r"\(run: one, pid: "):
                    ng.RunLock(self.state_dir, "two").__enter__()
                1 / 0
        self.assertFalse(lock.exists())
        self.assertIsNone(ng.describe_lock(self.state_dir))

    def test_never_removes_a_lock_it_does_not_hold(self):
        lock = self.state_dir / "run.lock"
        with ng.RunLock(self.state_dir, "one"):
            lock.write_text("someone else\n")
        self.assertEqual(lock.read_text(), "someone else\n")
        lock.unlink()
        with ng.RunLock(self.state_dir, "one"):
            lock.unlink()

    def test_a_failure_while_taking_it_leaves_none(self):
        with mock.patch.object(ng.os, "fdopen", side_effect=OSError("disk full")), self.assertRaises(ShiftsError):
            ng.RunLock(self.state_dir, "one").__enter__()
        self.assertFalse((self.state_dir / "run.lock").exists())

    @unittest.skipIf(os.geteuid() == 0, "root can inspect unreadable directories")
    def test_unreadable_state_dir_raises_shifts_error(self):
        self.state_dir.mkdir(mode=0o000)
        self.addCleanup(self.state_dir.chmod, 0o755)
        with self.assertRaisesRegex(ShiftsError, "cannot inspect"):
            ng.describe_lock(self.state_dir)

    def test_format_age(self):
        cases = {-5: "less than a minute", 59: "less than a minute", 60: "1m", 3600: "1h", 90061: "1d 1h 1m"}
        for seconds, expected in cases.items():
            self.assertEqual(ng.format_age(seconds), expected)


class Branches(NightshiftCase):
    def test_a_taken_branch_gets_a_suffix_wherever_it_is_taken(self):
        sha = ng.fetch_base(self.repo, "main")
        self.git("branch", "n/x")
        self.git("push", "-q", "origin", "main:refs/heads/n/x-2")
        self.assertEqual(ng.add_worktree(self.repo, self.tmp / "w", "n/x", sha), "n/x-3")
        self.assertEqual(ng.head(self.tmp / "w"), sha)

    def test_fetch_base_sees_new_commits_on_origin(self):
        other = self.tmp / "other"
        self.git("clone", "-q", self.origin, other, cwd=self.tmp)
        self.git("commit", "-q", "--allow-empty", "-m", "new", cwd=other)
        self.git("push", "-q", cwd=other)
        self.assertEqual(ng.fetch_base(self.repo, "main"), self.git("rev-parse", "HEAD", cwd=other))
        self.assertNotEqual(ng.head(self.repo), ng.fetch_base(self.repo, "main"))

    def test_push_is_never_forced(self):
        sha = ng.fetch_base(self.repo, "main")
        self.git("push", "-q", "origin", f"{sha}:refs/heads/taken")
        lone = self.git("commit-tree", "-m", "x", f"{sha}^{{tree}}")
        self.git("checkout", "-q", "--detach", lone)
        with self.assertRaisesRegex(ShiftsError, "rejected"):
            ng.push(self.repo, "taken")

    def test_slugify(self):
        cases = {"Fix: the THING!": "fix-the-thing", "\u2603": "issue", "": "issue", "a" * 60: "a" * 40}
        for title, slug in cases.items():
            self.assertEqual(ng.slugify(title), slug)
        self.assertEqual(run("git", "check-ref-format", f"refs/heads/{ng.slugify('a..b~^:?*[@{')}").returncode, 0)

    def test_git_timeout_is_reported(self):
        with mock.patch.object(ng.proc, "run", return_value=proc.Done(-15, timed_out=True)):
            with self.assertRaisesRegex(ShiftsError, "git fetch took longer than"):
                ng.git(self.repo, "fetch")


if __name__ == "__main__":
    unittest.main()
