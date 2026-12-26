"""How a run starts and ends: preflight, reports, cleanup, and signals."""

import os
import signal
import subprocess
import sys
import time
import unittest
from unittest import mock

from helpers import ROOT
from nightshift_case import NightshiftCase, issue
from shifts_lib import ShiftsError, nightshift_runner


class Preflight(NightshiftCase):
    def aborts(self, reason, *flags):
        report = self.nightshift(*flags, code=1)
        self.assertIn(f"**Stopped early:** {reason}", report)
        self.assertEqual((self.jobs(), self.worktrees()), ([], []))
        self.assertEqual((self.state_dir / "report.md").read_text() + "\n", report)

    def test_a_red_base_aborts(self):
        self.write("my repo/broken", "")
        self.commit_and_push()
        self.github({1: issue()})
        self.aborts("the verifier exited 1 on the base branch")
        self.assertEqual(self.labels(1), ["nightshift"])

    def test_other_aborts(self):
        self.github({1: issue()}, fail=["repo view"])
        self.aborts("gh repo view: HTTP 500")
        self.github({1: issue()})
        self.aborts(f"{self.repo}: fatal: couldn't find remote ref", "--base", "gone")
        self.write("my repo/AGENTS.md", "# Nothing\n")
        self.commit_and_push()
        self.aborts("no verifier: AGENTS.md has no code block")

    def test_reports_are_filed_under_the_run_that_wrote_them(self):
        self.github({})
        stamps = iter(["20260101-000001", "20260102-000002", "20260102-000002"])
        real = time.strftime
        fake = lambda form, *rest: real(form, *rest) if rest else next(stamps)  # noqa: E731
        with mock.patch.object(nightshift_runner.time, "strftime", fake):
            first, second, third = (self.nightshift() for _ in range(3))
        self.assertIn("Nothing was queued.", first)
        reports = self.state_dir / "reports"
        self.assertEqual((reports / "report-20260101-000001.md").read_text() + "\n", first)
        self.assertEqual((reports / "report-20260102-000002.md").read_text() + "\n", second)
        self.assertTrue(third.startswith("# Nightshift 20260102-000002-2\n"))

    def test_codex_workers(self):
        self.github({1: issue()})
        self.nightshift("--runtime", "codex")
        classify, build, review = (job["argv"][1:-1] for job in self.jobs())
        for argv in (classify, build, review):
            self.assertIn("workspace-write", argv)
            self.assertIn('approval_policy="never"', argv)
            self.assertNotIn("--model", argv)
            self.assertEqual(argv[-1], "--")
        # Only a job that commits gets the shared git directory.
        self.assertIn(str(self.repo / ".git"), build)
        self.assertNotIn(str(self.repo / ".git"), classify)
        self.assertNotIn(str(self.repo / ".git"), review)


class Cleanup(NightshiftCase):
    def test_a_worktree_that_will_not_go_is_reported(self):
        self.github({1: issue()})
        failure = ShiftsError("busy")
        with mock.patch.object(nightshift_runner.nightshift_git, "remove_worktree", side_effect=failure):
            report = self.nightshift()
        self.assertIn("Could not remove the base worktree: busy", report)
        self.assertRegex(report, r"Kept the worktree for #1, .*: busy")
        self.assertIn("1 ready", report)

    def test_a_report_that_cannot_be_saved_is_still_printed(self):
        self.github({})
        with mock.patch.object(nightshift_runner.nightshift_report, "write", side_effect=OSError("disk full")):
            self.assertIn("Nothing was queued.", self.nightshift())

    def test_says_when_the_pr_list_may_be_cut_short(self):
        self.github({})
        with mock.patch.object(nightshift_runner, "LIST_LIMIT", 0):
            self.assertIn("Only the newest 0 open PRs were checked", self.nightshift())


class Signals(NightshiftCase):
    def test_a_stop_signal_ends_workers_and_still_reports(self):
        pid_file = self.tmp / "worker.pid"
        self.github({1: issue(), 2: issue()}, agents={
            "build-1": [f"echo x > x && git add x && git commit -qm x; sleep 300 & echo $! > '{pid_file}'; wait"]})
        process = subprocess.Popen([sys.executable, ROOT / "bin/nightshift", "--limit", "1"], cwd=self.repo,
                                   stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
        self.addCleanup(process.kill)
        deadline = time.monotonic() + 30
        while not (pid_file.exists() and pid_file.read_text().strip()) and time.monotonic() < deadline:
            time.sleep(0.02)
        process.send_signal(signal.SIGTERM)
        out, err = process.communicate(timeout=30)
        self.assertEqual(process.returncode, 128 + signal.SIGTERM, err)
        self.assertIn("**Stopped early:** stopped by SIGTERM", out)
        self.assertIn("#1 Fix it - no PR, still queued. the run was stopped", out)
        self.assertIn("#2 Fix it - still queued", out)
        self.assertIn("Kept the worktree for #1", out)
        self.assertEqual((self.state_dir / "report.md").read_text() + "\n", out)
        self.assertFalse((self.state_dir / "run.lock").exists())
        with self.assertRaises(ProcessLookupError):
            os.kill(int(pid_file.read_text()), 0)


if __name__ == "__main__":
    unittest.main()
