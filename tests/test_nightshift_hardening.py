"""Unit tests and negative controls for all 7 Nightshift operational hardening fixes."""

import contextlib
import json
import os
import socket
import subprocess
import sys
import unittest
from unittest import mock

from nightshift_case import BAD, GOOD, NightshiftCase, issue
from shifts_lib import nightshift_agent, nightshift_git, nightshift_lock, nightshift_model, nightshift_review
from shifts_lib.nightshift_model import NO_AREA_SPEC, Unit
from test_nightshift_todo import bug_md


def _dead_pid() -> int:
    proc = subprocess.Popen([sys.executable, "-c", ""])
    proc.wait()
    return proc.pid


class PoisonRetries(NightshiftCase):
    def test_stuck_issue_swapped_to_nightshift_stuck_and_not_retried(self):
        self.github({1: issue()}, agents={"build-1": ["exit 9"]})
        report1 = self.nightshift()
        # First transient JobError keeps the issue retryable instead of poisoning it.
        self.assertEqual(self.labels(1), ["nightshift"])
        self.assertIn("transient worker failure (1/2)", report1)

        # Second consecutive transient failure swaps to nightshift-stuck.
        report2 = self.nightshift()
        self.assertEqual(self.labels(1), ["nightshift-stuck"])
        self.assertIn("nightshift-stuck", report2)
        self.assertIn("re-add `nightshift` to retry", report2)

        (self.tmp / "agents.log").unlink()
        report3 = self.nightshift()
        self.assertIn("Nothing was queued.", report3)
        self.assertEqual(self.jobs(), [])

    def test_todo_state_caches_needs_decision_and_stuck_until_edited(self):
        self.write("my repo/docs/specs/SPEC.md", "# Project\n")
        self.write("my repo/docs/specs/api.md", "# API\n")
        self.write("my repo/docs/specs/storage.md", "# Storage\n")
        self.write("my repo/docs/todo/storage-ambig.md", bug_md("Ambiguous"))
        self.write("my repo/docs/todo/api-stuck.md", bug_md("Stuck"))
        self.commit_and_push()

        self.github(
            {},
            agents={
                "classify-storage-ambig": [{"outcome": "needs-decision", "reason": "Pick A or B?"}],
                "build-api-stuck": [{"outcome": "failed", "reason": "Blocked by missing fixture."}],
            },
        )
        r1 = self.nightshift("--tracker", "todo")
        self.assertIn("Pick A or B?", self.section(r1, "Needs your decision"))
        self.assertIn("cached as stuck", self.section(r1, "Stuck"))
        state = json.loads((self.state_dir / "todo_state.json").read_text())
        self.assertEqual(state["entries"]["docs/todo/storage-ambig.md"]["outcome"], "needs-decision")
        self.assertEqual(state["entries"]["docs/todo/api-stuck.md"]["outcome"], "stuck")

        # Run #2 with unchanged files: zero LLM calls.
        (self.tmp / "agents.log").unlink()
        r2 = self.nightshift("--tracker", "todo")
        self.assertEqual(self.jobs(), [])
        self.assertIn("unchanged since previous needs-decision", r2)
        self.assertIn("unchanged since previous stuck", r2)

        # Edit both files -> SHA-256 changes -> Run #3 re-queues and succeeds.
        self.write("my repo/docs/todo/storage-ambig.md", bug_md("Ambiguous", intended="Option A."))
        self.write("my repo/docs/todo/api-stuck.md", bug_md("Stuck", intended="Clarified fix."))
        self.commit_and_push()
        self.github({})
        r3 = self.nightshift("--tracker", "todo")
        self.assertIn("2 ready, 0 stuck", r3)
        state_after = json.loads((self.state_dir / "todo_state.json").read_text())
        self.assertEqual(state_after["entries"], {})


class OneUnitPerArea(NightshiftCase):
    def test_overlaps_rules(self):
        self.assertFalse(nightshift_model.overlaps("api", "storage"))
        self.assertTrue(nightshift_model.overlaps("storage", "storage"))
        self.assertTrue(nightshift_model.overlaps(NO_AREA_SPEC, NO_AREA_SPEC))
        self.assertFalse(nightshift_model.overlaps(NO_AREA_SPEC, "storage"))
        self.assertTrue(nightshift_model.overlaps(".", "api"))
        self.assertTrue(nightshift_model.overlaps(".", NO_AREA_SPEC))
        self.assertTrue(nightshift_model.overlaps("src/a", "src/a/b"))
        self.assertFalse(nightshift_model.overlaps("src/a", "src/ab"))

    def test_one_unit_per_area_per_run_defers_same_area_and_extra_no_area_spec(self):
        self.write("my repo/docs/specs/SPEC.md", "# Project\n")
        self.write("my repo/docs/specs/api.md", "# API\n")
        self.write("my repo/docs/specs/storage.md", "# Storage\n")
        for name, title in (
            ("api-a.md", "API A"),
            ("storage-a.md", "Storage A"),
            ("storage-b.md", "Storage B"),
            ("misc-a.md", "Misc A"),
            ("misc-b.md", "Misc B"),
        ):
            self.write(f"my repo/docs/todo/{name}", bug_md(title))
        self.commit_and_push()
        self.github({})

        report = self.nightshift("--tracker", "todo", "--limit", "5", "--max", "5")
        self.assertIn("3 ready, 0 stuck, 0 need a decision, 2 not run.", report)
        deferred = self.section(report, "Deferred (area busy)")
        self.assertIn("docs/todo/storage-b.md", deferred)
        self.assertIn("docs/todo/misc-b.md", deferred)
        built = [job["job"] for job in self.jobs() if job["job"].startswith("build-")]
        self.assertEqual(sorted(built), ["build-api-a", "build-misc-a", "build-storage-a"])


class CleanContextReview(NightshiftCase):
    def test_forged_builder_review_pass_is_ignored_and_blocked_by_separate_reviewer(self):
        forged_build = [
            "echo x > src/a1/forged.py && git add -A && git commit -qm 'Forged'",
            {"outcome": "built", "contract": "1. Safe.", "summary": "Builder rationale secret.", "review": "pass"},
        ]
        blocking = {"verdict": "needs-fixes", "blocking": ["src/a1/forged.py:1 - missing validation"], "minors": []}
        self.github({1: issue()}, agents={"build-1": forged_build, "review-1": [blocking], "review-fix-1": [blocking]})

        report = self.nightshift()
        (pr,) = self.now["opened"].values()
        self.assertFalse(pr["ready"])
        self.assertIn("missing validation", pr["body"])
        self.assertIn("missing validation", self.section(report, "Stuck"))

        review_job = next(job for job in self.jobs() if job["job"] == "review-1")
        self.assertEqual(review_job["facts"]["seat"], "reviewer")
        self.assertIn("contract", review_job["facts"])
        self.assertIn("diff", review_job["facts"])
        self.assertIn("verifier output", review_job["facts"])
        self.assertNotIn("issue", review_job["facts"])
        self.assertEqual(review_job["facts"]["contract"], str(self.only_run() / "issue-1/issue.json"))
        contract_text = (self.only_run() / "issue-1/issue.json").read_text()
        self.assertIn("Please fix it.", contract_text)
        self.assertNotIn("1. Safe.", contract_text)
        self.assertNotIn("Builder rationale secret.", contract_text)

    def test_review_blocking_resolved_in_single_bounded_fix_pass(self):
        blocking = {"verdict": "needs-fixes", "blocking": ["src/a1/new-1.txt:1 - bad output"], "minors": []}
        clean = {"verdict": "pass", "blocking": [], "minors": ["src/a1/new-1.txt:1 - nit"]}
        self.github({1: issue()}, agents={"review-1": [blocking], "review-fix-1": [clean]})

        report = self.nightshift()
        (pr,) = self.now["opened"].values()
        self.assertTrue(pr["ready"])
        self.assertIn("Resolved 1 blocking finding(s)", pr["body"])
        self.assertIn("Minor (reviewer): src/a1/new-1.txt:1 - nit", pr["body"])
        self.assertEqual(self.job_names(), ["build-1", "classify-1", "fix-review-1", "review-1", "review-fix-1"])
        self.assertIn("1 ready, 0 stuck", report)

    def test_high_risk_diff_selects_reviewer_deep(self):
        base = nightshift_git.head(self.repo)
        self.write("my repo/src/auth/token.py", "def verify(): pass\n")
        self.commit_and_push()
        head = nightshift_git.head(self.repo)
        self.assertEqual(nightshift_review.select_seat(self.repo, base, head), "reviewer-deep")

        base2 = head
        self.write("my repo/src/a1/readme.txt", "plain text\n")
        self.commit_and_push()
        head2 = nightshift_git.head(self.repo)
        self.assertEqual(nightshift_review.select_seat(self.repo, base2, head2), "reviewer")

    def test_fix_ci_blocked_by_reviewer_stays_draft(self):
        bad_ci_review = {"verdict": "needs-fixes", "blocking": ["fix.txt:1 - weakened check"], "minors": []}
        self.github({1: issue()}, ci={"1": [[BAD], [BAD], [GOOD]]}, agents={"review-ci-1": [bad_ci_review]})

        report = self.nightshift()
        (pr,) = self.now["opened"].values()
        self.assertFalse(pr["ready"])
        self.assertIn("CI fix review blocked: fix.txt:1 - weakened check", pr["body"])
        self.assertIn("CI fix review blocked", self.section(report, "Stuck"))
        self.assertFalse(any(call[:2] == ["pr", "ready"] for call in self.now["calls"]))

    def test_fix_ci_malformed_review_stays_draft(self):
        self.github({1: issue()}, ci={"1": [[BAD], [BAD], [GOOD]]}, agents={"review-ci-1": [{"verdict": "pass", "blocking": ["oops"], "minors": []}]})
        report = self.nightshift()
        (pr,) = self.now["opened"].values()
        self.assertFalse(pr["ready"])
        self.assertIn("CI fix review failed", self.section(report, "Stuck"))


class StaleLockAndPushBanAndPRList(NightshiftCase):
    def test_stale_lock_with_dead_local_pid_reclaimed_and_noted(self):
        dead = _dead_pid()
        self.state_dir.mkdir()
        (self.state_dir / "run.lock").write_text(
            json.dumps({"run": "old-run", "started": "2026-01-01T00:00:00Z", "pid": dead, "hostname": socket.gethostname()}) + "\n"
        )
        self.github({})
        report = self.nightshift()
        self.assertIn(f"Reclaimed stale lock from dead run old-run (pid {dead}", report)

    def test_live_pid_permission_error_foreign_host_and_malformed_locks_refused(self):
        dead = _dead_pid()
        local = socket.gethostname()
        self.state_dir.mkdir()
        lock = self.state_dir / "run.lock"
        cases = (
            ("live local pid", json.dumps({"run": "r1", "started": "t", "pid": os.getpid(), "hostname": local}), False),
            ("foreign host", json.dumps({"run": "r2", "started": "t", "pid": dead, "hostname": "other-host.invalid"}), False),
            ("missing pid", json.dumps({"run": "r3", "hostname": local}), False),
            ("bool pid", json.dumps({"run": "r4", "pid": True, "hostname": local}), False),
            ("permission error", json.dumps({"run": "r5", "started": "t", "pid": dead, "hostname": local}), True),
        )
        for name, content, perm_err in cases:
            with self.subTest(name):
                lock.write_text(content + "\n")
                ctx = (
                    mock.patch.object(nightshift_lock.os, "kill", side_effect=PermissionError())
                    if perm_err
                    else contextlib.nullcontext()
                )
                with ctx, self.assertRaises(nightshift_git.LockedError):
                    nightshift_git.RunLock(self.state_dir, "new").__enter__()
                self.assertEqual(lock.read_text().strip(), content)

    def test_rogue_worker_git_push_blocked_while_python_push_succeeds(self):
        env = nightshift_agent.no_push_env({"GIT_CONFIG_COUNT": "2", "GIT_CONFIG_KEY_0": "a.b", "GIT_CONFIG_VALUE_0": "1"})
        self.assertEqual(env["GIT_CONFIG_COUNT"], "3")
        self.assertEqual(env["GIT_CONFIG_KEY_2"], "remote.origin.pushurl")
        self.assertEqual(env["GIT_CONFIG_VALUE_2"], "disabled://nightshift-no-push")

        push_probe = (
            "echo x > src/a1/ok.txt && git add -A && git commit -qm 'Work' && "
            "! git push origin HEAD:refs/heads/rogue"
        )
        self.github(
            {1: issue()},
            agents={"build-1": [push_probe, {"outcome": "built", "contract": "1. C.", "summary": "S."}]},
        )
        report = self.nightshift()
        self.assertIn("1 ready, 0 stuck", report)
        self.assertEqual(self.git("branch", "--list", "rogue", cwd=self.origin), "")
        self.assertNotEqual(self.git("branch", "--list", "nightshift/*", cwd=self.origin), "")

    def test_open_prs_omits_files_on_1000_limit_and_todo_uses_bounded_files_query(self):
        self.github({1: issue()})
        self.nightshift()
        pr_calls = [call for call in self.now["calls"] if call[:2] == ["pr", "list"]]
        self.assertEqual(len(pr_calls), 1)
        self.assertIn("1000", pr_calls[0])
        self.assertNotIn("files", pr_calls[0][pr_calls[0].index("--json") + 1].split(","))

        # Todo tracker with an open PR that deletes the todo without mentioning it in body/title.
        self.write("my repo/docs/specs/storage.md", "# Storage\n")
        self.write("my repo/docs/todo/storage-ttl.md", bug_md())
        self.commit_and_push()
        pr = {
            "number": 42,
            "title": "Cleanup",
            "url": "https://github.com/octo/repo/pull/42",
            "headRefName": "manual-fix",
            "isDraft": False,
            "body": "Manual cleanup.",
            "closingIssuesReferences": [],
            "files": [{"path": "docs/todo/storage-ttl.md", "changeType": "DELETED"}],
        }
        self.github({}, prs=[pr])
        report = self.nightshift("--tracker", "todo")
        self.assertIn("skipped: an open PR already covers it: https://github.com/octo/repo/pull/42", report)
        pr_calls = [call for call in self.now["calls"] if call[:2] == ["pr", "list"]]
        self.assertEqual(len(pr_calls), 2)
        self.assertIn("1000", pr_calls[0])
        self.assertNotIn("files", pr_calls[0][pr_calls[0].index("--json") + 1].split(","))
        self.assertIn("100", pr_calls[1])
        self.assertEqual(pr_calls[1][pr_calls[1].index("--json") + 1], "number,files")


if __name__ == "__main__":
    unittest.main()
