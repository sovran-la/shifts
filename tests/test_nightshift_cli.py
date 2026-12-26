"""The `nightshift` launcher against real git repos, worktrees, and processes."""

import os
import shlex
import time
import unittest
from unittest import mock

from helpers import ROOT, TempCase, call, run
from shifts_lib import nightshift_cli as cli

FETCH = ROOT / "bin/shifts-fetch"


class LauncherCase(TempCase):
    def setUp(self):
        super().setUp()
        for name in [name for name in os.environ if name.startswith("GIT_")]:
            del os.environ[name]
        os.environ["GIT_CONFIG_GLOBAL"] = os.environ["GIT_CONFIG_SYSTEM"] = os.devnull
        # A broken refusal must fail its test, not start a real agent.
        no_exec = mock.patch.object(cli.os, "execvp", side_effect=AssertionError("tried to start a run"))
        no_exec.start()
        self.addCleanup(no_exec.stop)
        self.repo = self.tmp / "my repo"
        self.state = self.tmp / "my repo.nightshift"
        self.git("init", "-q", "-b", "main", self.repo, cwd=self.tmp)
        identity = ("-c", "user.name=t", "-c", "user.email=t@example.com")
        self.git(*identity, "commit", "-q", "--allow-empty", "-m", "start")

    def git(self, *args, cwd=None):
        done = run("git", *args, cwd=cwd or self.repo)
        self.assertEqual(done.returncode, 0, done.stderr)
        return done.stdout

    def dry(self, *flags, repo=None):
        """The directory and argv a dry run prints, parsed back from shell."""
        code, out, err = call(cli.main, "--dry-run", "--repo", repo or self.repo, *flags)
        self.assertEqual((code, err), (0, ""))
        words = shlex.split(out)
        self.assertEqual((words[0], words[2]), ("cd", "&&"))
        return words[1], words[3:]

    def fails(self, *flags, code=1):
        got, out, err = call(cli.main, *flags)
        self.assertEqual((got, out), (code, ""), err)
        return err


class DryRun(LauncherCase):
    def test_claude_command(self):
        where, argv = self.dry()
        self.assertEqual(where, str(self.repo))
        self.assertEqual(
            argv[:-1], ["claude", "--permission-mode", "auto", "--add-dir", str(self.state), "-p"]
        )
        prompt = argv[-1]
        self.assertIn(f"`{FETCH} skill nightshift`", prompt)
        for setting in ("limit: 3", "max: 5", "base: the default branch of the repo", f"state-dir: {self.state}"):
            self.assertIn(f"\n- {setting}\n", prompt)
        self.assertTrue(self.state.is_dir())
        self.assertEqual(list(self.state.iterdir()), [])

    def test_flags_reach_the_command(self):
        _, argv = self.dry("--limit", "2", "--max", "9", "--base", "release/1.x", "--model", "sonnet")
        self.assertEqual(argv[5:8], ["--model", "sonnet", "-p"])
        for setting in ("limit: 2", "max: 9", "base: release/1.x"):
            self.assertIn(f"\n- {setting}\n", argv[-1])

    def test_codex_command(self):
        _, argv = self.dry("--runtime", "codex", "--model", "m")
        self.assertEqual(
            argv[:-1],
            ["codex", "exec", "--sandbox", "workspace-write"]
            + ["-c", "sandbox_workspace_write.network_access=true"]
            + ["--add-dir", str(self.state), "--add-dir", str(self.repo / ".git"), "--model", "m"],
        )
        self.assertIn("skill nightshift", argv[-1])

    def test_resolves_the_main_checkout(self):
        self.git("worktree", "add", "-q", "--detach", self.tmp / "linked")
        for place in (self.repo / "src", self.tmp / "linked", self.tmp / "linked/deep"):
            place.mkdir(exist_ok=True)
            with self.subTest(place):
                where, argv = self.dry(repo=place)
                self.assertEqual((where, argv[4]), (str(self.repo), str(self.state)))
        self.assertFalse((self.tmp / "linked.nightshift").exists())

    def test_separate_git_dir(self):
        self.git("init", "-q", "--separate-git-dir", self.tmp / "meta", self.tmp / "split", cwd=self.tmp)
        self.assertEqual(self.dry(repo=self.tmp / "split")[0], str(self.tmp / "split"))


class Refusals(LauncherCase):
    def lock(self, age, text="20260101-010101\n"):
        self.state.mkdir(exist_ok=True)
        lock = self.state / "run.lock"
        lock.write_text(text)
        os.utime(lock, (time.time() - age,) * 2)
        return lock

    def test_active_lock(self):
        lock = self.lock(2 * 3600 + 5 * 60 + 10)
        for extra in ([], ["--dry-run"]):
            err = self.fails("--repo", self.repo, *extra, code=3)
            self.assertIn(f"{lock} is 2h 5m old (run: 20260101-010101)", err)
        self.assertTrue(lock.exists())

    def test_locks_that_cannot_be_read_still_count(self):
        self.lock(0, text="")
        self.assertIn("(run: unknown)", self.fails("--repo", self.repo, code=3))
        (self.state / "run.lock").unlink()
        (self.state / "run.lock").mkdir()
        self.assertIn("(run: unknown)", self.fails("--repo", self.repo, code=3))
        (self.state / "run.lock").rmdir()
        (self.state / "run.lock").symlink_to("gone")
        self.assertIn("another run is active", self.fails("--repo", self.repo, code=3))

    def test_format_age(self):
        cases = {-5: "less than a minute", 59: "less than a minute", 60: "1m", 3600: "1h", 90061: "1d 1h 1m"}
        for seconds, expected in cases.items():
            self.assertEqual(cli.format_age(seconds), expected)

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
                self.assertIn("usage: nightshift", self.fails("--repo", self.repo, *flags, code=2))
        self.assertFalse(self.state.exists())

    def test_places_that_are_not_a_checkout(self):
        plain = self.tmp / "plain"
        plain.mkdir()
        self.assertIn("not a git repository", self.fails("--repo", plain))
        self.assertIn("not a directory", self.fails("--repo", self.tmp / "gone"))
        self.fails("--repo", self.repo / ".git")
        self.git("clone", "-q", "--bare", self.repo, self.tmp / "bare.git", cwd=self.tmp)
        self.fails("--repo", self.tmp / "bare.git")
        self.git("worktree", "add", "-q", "--detach", self.tmp / "wt", cwd=self.tmp / "bare.git")
        self.assertIn("belongs to a bare repo", self.fails("--repo", self.tmp / "wt"))
        self.assertEqual(list(self.tmp.glob("*.nightshift")), [])

    def test_state_dir_blocked(self):
        self.state.write_text("a file")
        self.assertIn("cannot create state directory", self.fails("--repo", self.repo))

    def test_missing_programs(self):
        os.environ["PATH"] = str(self.tmp)
        self.assertIn("git is not installed", self.fails("--repo", self.repo))
        with mock.patch.object(cli, "main_checkout", return_value=self.repo):
            self.assertIn("claude is not installed", self.fails("--repo", self.repo))

    def test_exec_failure_is_reported(self):
        with (
            mock.patch.object(cli.shutil, "which", return_value="/x"),
            mock.patch.object(cli.os, "chdir"),
            mock.patch.object(cli.os, "execvp", side_effect=PermissionError("denied")),
        ):
            self.assertIn("cannot start claude: denied", self.fails("--repo", self.repo))


class Exec(LauncherCase):
    def test_replaces_itself_with_the_runtime(self):
        fake = self.write("fake/claude", '#!/bin/sh\npwd\nprintf "%s\\n" "$@"\nexit 7\n')
        fake.chmod(0o755)
        env = {**os.environ, "PATH": f"{fake.parent}:{os.environ['PATH']}"}
        done = run(ROOT / "bin/nightshift", "--limit", "1", cwd=self.repo, env=env)
        self.assertEqual(done.returncode, 7, done.stderr)
        lines = done.stdout.splitlines()
        self.assertEqual(lines[0], str(self.repo))
        self.assertEqual(lines[1:6], ["--permission-mode", "auto", "--add-dir", str(self.state), "-p"])
        self.assertIn("- limit: 1", lines)
        self.assertIn(f"report will be {self.state / 'report.md'}", done.stderr)

    def test_dry_run_starts_nothing_through_a_symlink(self):
        link = self.tmp / "nightshift"
        link.symlink_to(ROOT / "bin/nightshift")
        done = run(link, "--dry-run", cwd=self.repo)
        self.assertEqual((done.returncode, done.stderr), (0, ""))
        self.assertTrue(done.stdout.startswith("cd "))

    def test_the_fetch_command_in_the_prompt_works(self):
        done = run(FETCH, "skill", "nightshift", cwd=self.repo)
        self.assertIn("# Nightshift", done.stdout)
        self.assertEqual(cli.FETCH, FETCH)


if __name__ == "__main__":
    unittest.main()
