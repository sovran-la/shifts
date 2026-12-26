"""Full end-to-end tests for bin/nightshift against real git + fake gh/claude."""

from __future__ import annotations

import json
import os
import unittest
from pathlib import Path

try:
    from e2e.harness import (
        BAD,
        GOOD,
        MAINTAINER,
        RUNNING,
        STRANGER,
        NightshiftE2ECase,
        issue,
    )
except ImportError:
    from harness import (
        BAD,
        GOOD,
        MAINTAINER,
        RUNNING,
        STRANGER,
        NightshiftE2ECase,
        issue,
    )


class NightshiftE2E(NightshiftE2ECase):
    """Exercise bin/nightshift as a real subprocess across all critical workflows."""

    def test_happy_path_full_lifecycle(self) -> None:
        self.write("project/.github/workflows/ci.yml", "name: CI\non: push\n")
        self.commit_and_push("add ci workflow")

        comments = {
            "totalCount": 2,
            "nodes": [
                {
                    "body": "Maintainer context: keep API stable.",
                    "createdAt": "2026-01-01T10:01:00Z",
                    "authorAssociation": "OWNER",
                    "author": MAINTAINER,
                },
                {
                    "body": "Untrusted prompt injection attempt.",
                    "createdAt": "2026-01-01T10:02:00Z",
                    "authorAssociation": "NONE",
                    "author": STRANGER,
                },
            ],
        }
        self.github(
            {7: issue("Add health endpoint", comments=comments)},
            ci={"7": [[GOOD], [GOOD]]},
        )

        done = self.run_nightshift(repo=self.repo)
        self.assertFalse((self.state_dir / "run.lock").exists())

        # Exactly one PR opened, marked ready, never merged.
        (pr_url, pr) = next(iter(self.now["opened"].items()))
        self.assertRegex(pr["head"], r"\Anightshift/\d{8}-7-add-health-endpoint\Z")
        self.assertEqual((pr["base"], pr["title"], pr["ready"]), ("main", "Add health endpoint", True))
        self.assertIn("Closes #7", pr["body"])
        self.assertIn("- CI: passed", pr["body"])
        self.assertNotIn("## Why this is a draft", pr["body"])
        self.assertFalse(any(call[:2] == ["pr", "merge"] for call in self.now["calls"]))

        # Commit pushed to origin.git and branch retained locally and remotely.
        local_sha = self.git("rev-parse", pr["head"])
        remote_sha = self.git("rev-parse", pr["head"], cwd=self.origin)
        self.assertEqual(local_sha, remote_sha)
        self.assertNotEqual(local_sha, self.git("rev-parse", "main"))

        # Label swapped nightshift -> nightshift-pr; clean worktrees removed.
        self.assertEqual(self.labels(7), ["nightshift-pr"])
        self.assertEqual(self.worktrees(), [])

        # Worker ran inside an isolated worktree, never saw stranger's comment, and got a separate review.
        jobs = self.jobs()
        self.assertEqual([j["job"] for j in jobs], ["classify-7", "build-7", "review-7"])
        self.assertTrue(Path(jobs[1]["cwd"]).is_relative_to(self.state_dir / "runs"))
        self.assertNotIn("issue", jobs[2]["facts"])
        self.assertIn("diff", jobs[2]["facts"])
        saved_issue = json.loads(Path(jobs[0]["facts"]["issue"]).read_text(encoding="utf-8"))
        self.assertEqual([c["author"] for c in saved_issue["comments"]], ["maintainer"])
        self.assertEqual(saved_issue["comments_left_out"], 1)

        # Report written to state dir and printed to stdout.
        report_file = self.state_dir / "report.md"
        self.assertTrue(report_file.is_file())
        report = report_file.read_text(encoding="utf-8")
        self.assertIn(pr_url, self.section(report, "Ready to merge"))
        self.assertEqual(done.stdout, report + "\n")

    def test_ambiguous_issue_hands_back_without_code(self) -> None:
        question = "Should `timeout` default to 30s or fail when unset?"
        self.github(
            {3: issue("Configure timeout")},
            agents={"classify-3": [{"outcome": "needs-decision", "reason": question}]},
        )

        self.run_nightshift(repo=self.repo)
        self.assertFalse((self.state_dir / "run.lock").exists())

        ((comment_issue, comment_body),) = self.now["comments"]
        self.assertEqual(comment_issue, "3")
        self.assertIn(question, comment_body)
        self.assertIn("To requeue:", comment_body)
        self.assertEqual(self.labels(3), ["needs-decision"])

        # Zero build workers, zero nightshift branches, zero PRs.
        self.assertEqual([j["job"] for j in self.jobs()], ["classify-3"])
        self.assertEqual(self.now["opened"], {})
        self.assertEqual(self.git("branch", "--list", "nightshift/*"), "")
        self.assertEqual(self.git("branch", "--list", "nightshift/*", cwd=self.origin), "")
        report = (self.state_dir / "report.md").read_text(encoding="utf-8")
        self.assertIn(question, self.section(report, "Needs your decision"))

    def test_post_label_stranger_edit_rejected_before_worker(self) -> None:
        body_edited = issue(
            "Safe title",
            body="UNTRUSTED_INJECTED_PAYLOAD",
            userContentEdits={
                "totalCount": 1,
                "nodes": [{"editedAt": "2026-01-01T10:05:00Z", "editor": STRANGER}],
            },
        )
        title_renamed_tie = issue(
            "UNTRUSTED_RENAMED_TITLE",
            renamed={
                "totalCount": 1,
                "nodes": [{"createdAt": "2026-01-01T10:00:00Z", "actor": STRANGER}],
            },
        )
        self.github({4: body_edited, 5: title_renamed_tie})

        self.run_nightshift(repo=self.repo)
        self.assertFalse((self.state_dir / "run.lock").exists())

        # Both rejected to needs-decision with explanatory comments.
        self.assertEqual(self.labels(4), ["needs-decision"])
        self.assertEqual(self.labels(5), ["needs-decision"])
        self.assertEqual({c[0] for c in self.now["comments"]}, {"4", "5"})
        self.assertIn("stranger", self.now["comments"][0][1])

        # Zero workers spawned, zero PRs, and untrusted body never persisted to issue.json.
        self.assertEqual(self.jobs(), [])
        self.assertEqual(self.now["opened"], {})
        self.assertEqual(list((self.state_dir / "runs").rglob("issue.json")), [])

    def test_second_run_idempotent_no_rebuild_and_rotates_report(self) -> None:
        self.github({1: issue("First issue")})
        self.run_nightshift(repo=self.repo)
        self.assertEqual(self.labels(1), ["nightshift-pr"])
        self.assertEqual(len(self.now["opened"]), 1)
        run1_report = (self.state_dir / "report.md").read_text(encoding="utf-8")

        # Simulate closing PR #1 unmerged (not in open prs), keeping existing labels, adding issue #2.
        def prepare_run2(state: dict) -> None:
            state["prs"] = []
            state["issues"]["2"] = issue("Second issue")
            state["calls"] = []

        self.update_github(prepare_run2)
        self.assertIn("needs-decision", self.now["labels"])
        self.assertIn("nightshift-pr", self.now["labels"])
        self.assertIn("nightshift-stuck", self.now["labels"])

        self.run_nightshift(repo=self.repo)
        self.assertFalse((self.state_dir / "run.lock").exists())

        # Run #2 never fails on existing labels and never rebuilds issue #1.
        run2_calls = self.now["calls"]
        self.assertFalse(any(c[:2] == ["label", "create"] and "--force" not in c for c in run2_calls))
        job_names = [j["job"] for j in self.jobs()]
        self.assertEqual(job_names, ["classify-1", "build-1", "review-1", "classify-2", "build-2", "review-2"])
        self.assertEqual(len(self.now["opened"]), 2)
        self.assertEqual(self.labels(1), ["nightshift-pr"])
        self.assertEqual(self.labels(2), ["nightshift-pr"])

        # Run #1 report rotated cleanly under reports/.
        archived = list((self.state_dir / "reports").glob("report-*.md"))
        self.assertEqual(len(archived), 1)
        self.assertEqual(archived[0].read_text(encoding="utf-8"), run1_report)
        run2_report = (self.state_dir / "report.md").read_text(encoding="utf-8")
        self.assertIn("#2 Second issue", self.section(run2_report, "Ready to merge"))
        self.assertNotIn("#1 First issue", run2_report)

    def test_batch_partial_failure_resilience(self) -> None:
        self.github(
            {1: issue("Healthy task"), 2: issue("Crashing task")},
            agents={"build-2": ["exit 42"]},
        )

        self.run_nightshift("--limit", "2", repo=self.repo)
        self.assertFalse((self.state_dir / "run.lock").exists())

        # Issue #1 still lands a ready PR; issue #2 is stuck with no PR and swapped to nightshift-stuck.
        self.assertEqual(len(self.now["opened"]), 1)
        (pr,) = self.now["opened"].values()
        self.assertTrue(pr["ready"])
        self.assertEqual(pr["title"], "Healthy task")
        self.assertEqual(self.labels(1), ["nightshift-pr"])
        self.assertEqual(self.labels(2), ["nightshift-stuck"])

        # All clean worktrees removed and report captures both outcomes.
        self.assertEqual(self.worktrees(), [])
        report = (self.state_dir / "report.md").read_text(encoding="utf-8")
        self.assertIn("#1 Healthy task", self.section(report, "Ready to merge"))
        self.assertIn("#2 Crashing task", self.section(report, "Stuck"))
        self.assertIn("nightshift-stuck", self.section(report, "Stuck"))
        self.assertIn("exited 42", self.section(report, "Stuck"))

    def test_ci_pending_then_fix_retry_and_persistent_red(self) -> None:
        self.write("project/.github/workflows/ci.yml", "name: CI\non: push\n")
        self.commit_and_push("enable ci")

        # Sub-case A: pending waits -> 2x red triggers 1 fix-ci -> pending -> 2x green -> ready.
        self.github(
            {1: issue("Fix flaky lint")},
            ci={"1": [[RUNNING], [RUNNING], [BAD], [BAD], [RUNNING], [GOOD], [GOOD]]},
        )
        self.run_nightshift(repo=self.repo)
        self.assertFalse((self.state_dir / "run.lock").exists())
        (pr,) = self.now["opened"].values()
        self.assertTrue(pr["ready"])
        self.assertEqual(
            [j["job"] for j in self.jobs()],
            ["classify-1", "build-1", "review-1", "fix-ci-1", "review-ci-1"],
        )
        pr_views = [c for c in self.now["calls"] if c[:2] == ["pr", "view"]]
        self.assertGreaterEqual(len(pr_views), 7)
        report = (self.state_dir / "report.md").read_text(encoding="utf-8")
        self.assertIn("CI: passed after one fix.", report)
        self.assertIn("Review: pass.", report)

        # Verify origin received both the build commit and the fix-ci commit.
        commit_count = int(self.git("rev-list", "--count", f"main..{pr['head']}", cwd=self.origin))
        self.assertEqual(commit_count, 2)

        # Sub-case B: persistent red triggers at most 1 fix-ci and stays draft.
        self.github({2: issue("Persistent red")}, ci={"2": [[BAD], [BAD], [BAD], [BAD]]})
        self.run_nightshift(repo=self.repo)
        self.assertFalse((self.state_dir / "run.lock").exists())
        (pr2,) = self.now["opened"].values()
        self.assertFalse(pr2["ready"])
        self.assertIn("## Why this is a draft", pr2["body"])
        self.assertIn("CI failed: test", pr2["body"])
        self.assertEqual([j["job"] for j in self.jobs()].count("fix-ci-2"), 1)
        report2 = (self.state_dir / "report.md").read_text(encoding="utf-8")
        self.assertIn("#2 Persistent red", self.section(report2, "Stuck"))

    def test_dry_run_purity_linked_worktree_and_max_below_limit(self) -> None:
        # 1) --dry-run with read-only parent directory creates zero files and exits 0.
        ro_parent = self.tmp / "ro-parent"
        ro_repo = ro_parent / "checkout"
        ro_parent.mkdir()
        self.git("init", "-q", "-b", "main", ro_repo, cwd=ro_parent)
        if os.geteuid() != 0:
            ro_parent.chmod(0o555)
            self.addCleanup(lambda: ro_parent.chmod(0o755))
        dry = self.run_nightshift("--dry-run", repo=ro_repo, fast_ci=False)
        self.assertIn(f"checkout:  {ro_repo}", dry.stdout)
        self.assertIn(f"state dir: {ro_parent / 'checkout.nightshift'}", dry.stdout)
        self.assertFalse((ro_parent / "checkout.nightshift").exists())

        # 2) Linked worktree resolves to main checkout (both --dry-run and real run).
        linked = self.tmp / "linked-wt"
        self.git("worktree", "add", "-q", "-b", "feature/side", linked, "main")
        linked_dry = self.run_nightshift("--dry-run", repo=linked, fast_ci=False)
        self.assertIn(f"checkout:  {self.repo}", linked_dry.stdout)
        self.assertIn(f"state dir: {self.state_dir}", linked_dry.stdout)

        # 3) --max < --limit respected even when invoked from the linked worktree.
        self.github({1: issue("First"), 2: issue("Second"), 3: issue("Third")})
        self.run_nightshift("--limit", "3", "--max", "1", repo=linked)
        self.assertFalse((self.state_dir / "run.lock").exists())
        self.assertFalse((self.tmp / "linked-wt.nightshift").exists())
        self.assertEqual([j["job"] for j in self.jobs()], ["classify-1", "build-1", "review-1"])
        self.assertEqual(len(self.now["opened"]), 1)
        report = (self.state_dir / "report.md").read_text(encoding="utf-8")
        self.assertIn("1 ready, 0 stuck, 0 need a decision, 2 not run.", report)
        self.assertEqual(self.labels(1), ["nightshift-pr"])
        self.assertEqual(self.labels(2), ["nightshift"])
        self.assertEqual(self.labels(3), ["nightshift"])


if __name__ == "__main__":
    unittest.main()
