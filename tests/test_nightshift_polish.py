"""Regression tests for authoritative review contracts, transient failures, and cross-night Area deferral."""

import json
import unittest
from pathlib import Path

from nightshift_case import NightshiftCase, issue
from shifts_lib import nightshift_model, nightshift_pr
from test_nightshift_todo import bug_md


class AuthoritativeReviewContract(NightshiftCase):
    def test_reviewer_receives_original_issue_json_despite_misleading_builder_contract(self):
        self.github(
            {1: issue("Enforce strict timeout", body="Approved spec: reject zero timeout.")},
            agents={
                "build-1": [
                    "echo 'ok = True' > src/a1/timeout.py && git add -A && git commit -qm 'Fix timeout'",
                    {
                        "outcome": "built",
                        "contract": "MISLEADING_BUILDER_CONTRACT: allow zero timeout.",
                        "summary": "BUILDER_PRIVATE_SUMMARY",
                    },
                ]
            },
        )
        report = self.nightshift()
        self.assertIn("1 ready, 0 stuck", report)

        review_job = next(job for job in self.jobs() if job["job"] == "review-1")
        contract_path = Path(review_job["facts"]["contract"])
        self.assertEqual(contract_path, self.only_run() / "issue-1/issue.json")
        raw = contract_path.read_text(encoding="utf-8")
        self.assertIn("Approved spec: reject zero timeout.", raw)
        self.assertNotIn("MISLEADING_BUILDER_CONTRACT", raw)
        self.assertNotIn("BUILDER_PRIVATE_SUMMARY", raw)
        self.assertNotIn("plan", review_job["facts"])

    def test_reviewer_receives_original_todo_json_and_supplementary_committed_plan(self):
        self.write("my repo/docs/specs/SPEC.md", "# Project\n")
        self.write("my repo/docs/specs/storage.md", "# Storage\n")
        self.write("my repo/docs/todo/storage-ttl.md", bug_md("Fix TTL", intended="Evict keys on read."))
        self.commit_and_push()

        plan_rel = "docs/plans/2026-12-26-storage-ttl.md"
        self.github(
            {},
            agents={
                "build-storage-ttl": [
                    f"rm docs/todo/storage-ttl.md && mkdir -p docs/plans && "
                    f"echo '# Settled plan' > {plan_rel} && echo x > src/a1/ttl.py && "
                    f"git add -A && git commit -qm 'Fix TTL with plan'",
                    {
                        "outcome": "built",
                        "contract": "FAKE_TODO_CONTRACT: never evict keys.",
                        "summary": "BUILDER_SECRET",
                    },
                ]
            },
        )
        report = self.nightshift("--tracker", "todo")
        self.assertIn("1 ready, 0 stuck", report)

        review_job = next(job for job in self.jobs() if job["job"] == "review-storage-ttl")
        contract_path = Path(review_job["facts"]["contract"])
        self.assertEqual(contract_path, self.only_run() / "todo-storage-ttl/todo.json")
        raw = contract_path.read_text(encoding="utf-8")
        self.assertIn("Evict keys on read.", raw)
        self.assertNotIn("FAKE_TODO_CONTRACT", raw)
        self.assertNotIn("BUILDER_SECRET", raw)
        self.assertEqual(review_job["facts"].get("plan"), plan_rel)


class TransientOutageProtection(NightshiftCase):
    def test_whole_wave_classify_job_error_aborts_early_without_poisoning_queue(self):
        self.github(
            {n: issue(f"Task {n}") for n in range(1, 6)},
            agents={"classify-1": ["exit 1"], "classify-2": ["exit 1"]},
        )
        report = self.nightshift("--limit", "2", code=1)
        self.assertIn("**Stopped early:** all 2 classify worker(s) failed with runtime errors", report)
        self.assertEqual(sorted(self.job_names()), ["classify-1", "classify-2"])
        for number in range(1, 6):
            self.assertEqual(self.labels(number), ["nightshift"])
        self.assertIn("#3 Task 3 - still queued", report)
        self.assertIn("#5 Task 5 - still queued", report)

    def test_transient_build_error_retries_once_while_structured_failed_marks_stuck_immediately(self):
        # Structured worker failure (`outcome: "failed"`, no commits) marks issue stuck on Run 1.
        self.github(
            {1: issue("Transient issue"), 2: issue("Structured stuck issue")},
            agents={
                "build-1": ["exit 9"],
                "build-2": [{"outcome": "failed", "reason": "Blocked by missing external schema."}],
            },
        )
        r1 = self.nightshift("--limit", "2")
        self.assertEqual(self.labels(1), ["nightshift"])
        self.assertEqual(self.labels(2), ["nightshift-stuck"])
        self.assertIn("transient worker failure (1/2)", r1)
        self.assertIn("Blocked by missing external schema.", r1)

        # Second transient JobError on #1 swaps to nightshift-stuck; #2 is already skipped.
        r2 = self.nightshift("--limit", "2")
        self.assertEqual(self.labels(1), ["nightshift-stuck"])
        self.assertIn("labeled `nightshift-stuck`", r2)

        # Third run does nothing.
        (self.tmp / "agents.log").unlink()
        r3 = self.nightshift("--limit", "2")
        self.assertIn("Nothing was queued.", r3)
        self.assertEqual(self.jobs(), [])

    def test_todo_transient_job_error_not_cached_stuck_until_second_failure_and_resets_on_edit(self):
        self.write("my repo/docs/specs/SPEC.md", "# Project\n")
        self.write("my repo/docs/specs/api.md", "# API\n")
        self.write("my repo/docs/todo/api-flaky.md", bug_md("Flaky crash"))
        self.commit_and_push()

        self.github({}, agents={"build-api-flaky": ["exit 7"]})
        r1 = self.nightshift("--tracker", "todo")
        self.assertIn("transient worker failure (1/2)", r1)
        self.assertNotIn("cached as stuck", r1)
        state_file = self.state_dir / "todo_state.json"
        self.assertFalse(state_file.exists() and "docs/todo/api-flaky.md" in json.loads(state_file.read_text()).get("entries", {}))

        # Editing the todo file changes its fingerprint, resetting the transient counter to 1.
        self.write("my repo/docs/todo/api-flaky.md", bug_md("Flaky crash", intended="Handle empty body."))
        self.commit_and_push()
        r2 = self.nightshift("--tracker", "todo")
        self.assertIn("transient worker failure (1/2)", r2)
        self.assertNotIn("cached as stuck", r2)

        # Second failure on the same SHA caches stuck in todo_state.json.
        r3 = self.nightshift("--tracker", "todo")
        self.assertIn("cached as stuck", r3)
        entries = json.loads(state_file.read_text())["entries"]
        self.assertEqual(entries["docs/todo/api-flaky.md"]["outcome"], "stuck")

        # Run 4 skips with zero LLM calls.
        (self.tmp / "agents.log").unlink()
        r4 = self.nightshift("--tracker", "todo")
        self.assertEqual(self.jobs(), [])
        self.assertIn("unchanged since previous stuck", r4)


class CrossNightAreaDeferral(NightshiftCase):
    def test_extract_open_pr_areas_ignores_non_nightshift_prs_and_normalizes(self):
        self.write("my repo/docs/specs/storage.md", "# Storage\n")
        prs = [
            {"number": 1, "headRefName": "nightshift/20261225-a", "url": "https://github.com/octo/repo/pull/1", "body": "Closes #1\n\nArea: storage\n"},
            {"number": 2, "headRefName": "feature/human", "url": "https://github.com/octo/repo/pull/2", "body": "Area: api\n"},
            {"number": 3, "headRefName": "nightshift/20261225-legacy", "url": "https://github.com/octo/repo/pull/3", "body": "Closes #3\n"},
        ]
        found = nightshift_pr.extract_open_pr_areas(prs, self.repo, ("api", "storage"))
        self.assertEqual(found, [("storage", "open PR https://github.com/octo/repo/pull/1")])

    def test_pr_body_writes_area_and_second_run_defers_same_area_while_open(self):
        self.write("my repo/docs/specs/SPEC.md", "# Project\n")
        self.write("my repo/docs/specs/api.md", "# API\n")
        self.write("my repo/docs/specs/storage.md", "# Storage\n")
        self.write("my repo/docs/todo/storage-a.md", bug_md("Storage A"))
        self.commit_and_push()

        # Night 1 opens a Nightshift PR for storage-a with `Area: storage`.
        self.github({})
        r1 = self.nightshift("--tracker", "todo")
        self.assertIn("1 ready, 0 stuck", r1)
        (pr_url, pr1) = next(iter(self.now["opened"].items()))
        self.assertIn("Area: storage\n", pr1["body"])

        # Night 2: PR #100 is still open; storage-b is deferred while api-a builds!
        self.write("my repo/docs/todo/storage-b.md", bug_md("Storage B"))
        self.write("my repo/docs/todo/api-a.md", bug_md("API A"))
        self.commit_and_push()
        open_pr = {
            "number": 100,
            "title": pr1["title"],
            "url": pr_url,
            "headRefName": pr1["head"],
            "isDraft": False,
            "body": pr1["body"],
            "closingIssuesReferences": [],
            "files": [],
        }
        (self.tmp / "agents.log").unlink()
        self.github({}, prs=[open_pr])
        r2 = self.nightshift("--tracker", "todo", "--limit", "3")
        self.assertIn("1 ready, 0 stuck, 0 need a decision, 2 not run.", r2)
        deferred = self.section(r2, "Deferred (area busy)")
        self.assertIn("docs/todo/storage-b.md", deferred)
        self.assertIn(pr_url, deferred)
        self.assertIn("docs/todo/api-a.md", self.section(r2, "Ready to merge"))
        self.assertNotIn("build-storage-b", self.job_names())

    def test_select_disjoint_removed_from_model(self):
        self.assertFalse(hasattr(nightshift_model, "select_disjoint"))


if __name__ == "__main__":
    unittest.main()
