"""The `nightshift` command line: flags, dry runs, and refusals to start."""

import os
import shutil
import signal
import time
import unittest
from unittest import mock

from helpers import ROOT, call, run
from nightshift_case import NightshiftCase, issue
from shifts_lib import nightshift_cli as cli
from shifts_lib import nightshift_runner


class DryRun(NightshiftCase):
    def dry(self, *flags, repo=None):
        code, out, err = call(cli.main, "--dry-run", "--repo", repo or self.repo, *flags)
        self.assertEqual((code, err), (0, ""))
        return out

    def everything(self):
        return {path: path.lstat().st_mtime_ns for path in self.tmp.rglob("*")}

    def test_changes_nothing_and_calls_nothing(self):
        self.github({1: issue()})
        before = self.everything()
        out = self.dry()
        self.assertEqual(self.everything(), before)
        self.assertFalse(self.state_dir.exists())
        self.assertEqual((self.now["calls"], self.jobs()), ([], []))
        for text in (f"checkout:  {self.repo}\n", f"state dir: {self.state_dir}\n", "limit:     3 at once, 5 built"):
            self.assertIn(text, out)
        self.assertIn("claude --permission-mode auto --add-dir", out)

    def test_works_where_nothing_can_be_created(self):
        self.repo.parent.chmod(0o555)
        self.addCleanup(self.repo.parent.chmod, 0o755)
        self.assertIn("claude", self.dry())

    def test_an_active_lock_is_a_note(self):
        self.state_dir.mkdir()
        (self.state_dir / "run.lock").write_text("20260101-010101\n")
        code, out, err = call(cli.main, "--dry-run", "--repo", self.repo)
        self.assertEqual(code, 0)
        self.assertIn("claude", out)
        self.assertIn("note: another run is active", err)

    def test_flags_show(self):
        out = self.dry("--limit", "2", "--max", "9", "--base", "release/1.x", "--model", "sonnet", "--runtime", "codex")
        for text in (
            "2 at once, 9 built",
            "release/1.x",
            "codex exec --sandbox workspace-write",
            'approval_policy="never"',
            "--model sonnet -- '<prompt>'",
        ):
            self.assertIn(text, out)

    def test_codex_default_command_without_model(self):
        out = self.dry("--runtime", "codex")
        self.assertNotIn("--model", out)
        classify, build = out.split("build, once per issue:")
        self.assertIn('approval_policy="never"', classify)
        self.assertIn("-- '<prompt>'", classify)
        self.assertNotIn(str(self.repo / ".git"), classify)
        self.assertIn(str(self.repo / ".git"), build)
        self.assertIn("-- '<prompt>'", build)

    def test_the_command_runs_from_anywhere_through_a_symlink(self):
        link = self.tmp / "nightshift"
        link.symlink_to(ROOT / "bin/nightshift")
        done = run(link, "--dry-run", cwd=self.repo / "src")
        self.assertEqual((done.returncode, done.stderr), (0, ""))
        self.assertIn(f"checkout:  {self.repo}\n", done.stdout)


class Refusals(NightshiftCase):
    def fails(self, *flags, code=1):
        got, out, err = call(cli.main, "--repo", self.repo, *flags)
        self.assertEqual((got, out), (code, ""), err)
        return err

    def test_an_active_lock(self):
        self.state_dir.mkdir()
        lock = self.state_dir / "run.lock"
        lock.write_text("20260101-010101\n")
        os.utime(lock, (time.time() - 7510,) * 2)
        self.github({1: issue()})
        self.assertIn(f"{lock} is 2h 5m old (run: 20260101-010101)", self.fails(code=3))
        # It is another run's directory: no report, no worktree, and the lock stays.
        self.assertEqual(list(self.state_dir.iterdir()), [lock])
        self.assertEqual(self.now["calls"], [])

    def test_locks_that_cannot_be_read_still_count(self):
        self.state_dir.mkdir()
        lock = self.state_dir / "run.lock"
        for make in (lock.touch, lock.mkdir, lambda: lock.symlink_to("gone")):
            make()
            self.assertIn("(run: unknown)", self.fails(code=3))
            lock.rmdir() if lock.is_dir() else lock.unlink()

    def test_bad_flags(self):
        for flags in (
            ["--limit", "0"],
            ["--limit", "-1"],
            ["--max", "many"],
            ["--max", "\u00b2"],
            ["--runtime", "other"],
            ["--base", ""],
            ["--base=-x"],
            ["--base", "a\nb"],
            ["--model", "a b"],
            ["--bogus"],
            ["stray"],
        ):
            with self.subTest(flags):
                self.assertIn("usage: nightshift", self.fails(*flags, code=2))
        self.assertFalse(self.state_dir.exists())

    def test_state_dir_blocked(self):
        self.state_dir.write_text("a file")
        self.assertIn("cannot create state directory", self.fails())
        self.state_dir.unlink()
        self.repo.parent.chmod(0o555)
        self.addCleanup(self.repo.parent.chmod, 0o755)
        self.assertIn("cannot create", self.fails())

    def test_missing_programs(self):
        tools = self.tmp / "tools"
        tools.mkdir()
        os.environ["PATH"] = str(tools)
        self.assertIn("git is not installed", self.fails())
        (tools / "git").symlink_to(shutil.which("git", path="/usr/bin:/bin:/usr/local/bin:/opt/homebrew/bin"))
        self.assertIn("gh is not installed", self.fails())
        (tools / "gh").symlink_to("/bin/sh")
        self.assertIn("claude is not installed", self.fails())
        self.assertIn("codex is not installed", self.fails("--runtime", "codex"))
        self.assertFalse(self.state_dir.exists())

    def test_a_signal_before_the_run_starts(self):
        stop = nightshift_runner.Interrupted(signal.SIGINT)
        with mock.patch.object(nightshift_runner.nightshift_git, "RunLock", side_effect=stop):
            self.assertEqual(self.fails(code=130), "")


if __name__ == "__main__":
    unittest.main()
