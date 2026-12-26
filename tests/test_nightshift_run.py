"""Whole nightshift runs: real git and processes, a fake GitHub, and fake agents."""

import unittest
from unittest import mock

from nightshift_case import BAD, GOOD, NightshiftCase, issue
from shifts_lib import nightshift_runner, nightshift_unit

BUILT = {"outcome": "built", "contract": "1. C.", "summary": "S.", "review": "pass"}


class Runs(NightshiftCase):
    def test_a_settled_issue_becomes_a_ready_pr(self):
        self.github({7: issue("Fix the: Thing!")})
        report = self.nightshift("--model", "m")
        (pr,) = self.now["opened"].values()
        self.assertRegex(pr["head"], r"\Anightshift/\d{8}-7-fix-the-thing\Z")
        self.assertEqual((pr["base"], pr["title"], pr["ready"]), ("main", "Fix the: Thing!", True))
        for text in ("Closes #7\n", "## Contract\n\n1. Contract 7.\n", "- Review: pass", "- CI: none"):
            self.assertIn(text, pr["body"])
        self.assertNotIn("draft", pr["body"])
        # Out of the queue for good, whatever happens to the PR.
        self.assertEqual(self.labels(7), ["nightshift-pr"])
        line = "- #7 Fix the: Thing! - https://github.com/octo/repo/pull/100. Built 7. Review: pass. CI: none."
        self.assertEqual(self.section(report, "Ready to merge"), line)
        self.assertEqual((self.state_dir / "report.md").read_text() + "\n", report)
        self.assertEqual(self.git("rev-parse", pr["head"]), self.git("rev-parse", pr["head"], cwd=self.origin))
        self.assertEqual(self.worktrees(), [])
        self.assertEqual({"needs-decision", "nightshift-pr", "nightshift-stuck"} - set(self.now["labels"]), set())
        self.assertFalse(any(call[:2] == ["pr", "merge"] for call in self.now["calls"]))

        classify, build, review = self.jobs()
        self.assertEqual(classify["cwd"], str(self.only_run() / "base"))
        self.assertEqual(build["cwd"], str(self.only_run() / "7-fix-the-thing"))
        self.assertEqual(review["cwd"], str(self.only_run() / "7-fix-the-thing"))
        flags = ["--permission-mode", "auto", "--add-dir", str(self.only_run() / "issue-7"), "--model", "m", "-p"]
        self.assertEqual(build["argv"][1:-1], flags)
        self.assertIn("# Nightshift", build["argv"][-1])
        self.assertEqual(build["facts"]["verifier"], f"`{self.VERIFIER}`")

    def test_label_creation_is_idempotent(self):
        self.github({})
        self.nightshift()
        created = [call for call in self.now["calls"] if call[:2] == ["label", "create"]]
        self.assertEqual(len(created), 3)
        self.assertTrue(all("--force" in call for call in created))

        # Run #2: labels already exist, so nothing is re-created and preflight passes.
        before = len(self.now["calls"])
        self.nightshift()
        after = self.now["calls"][before:]
        self.assertFalse(any(call[:2] == ["label", "create"] for call in after))

        # Even if `label list` missed an existing label, `--force` keeps creation idempotent.
        from shifts_lib.nightshift_gh import GitHub

        github = GitHub(self.repo)
        with mock.patch.object(github, "json", return_value=[]):
            github.ensure_labels()

    def test_a_question_goes_back_and_nothing_is_built(self):
        self.github({3: issue()}, agents={"classify-3": [{"outcome": "needs-decision", "reason": "**Which?**"}]})
        report = self.nightshift()
        self.assertEqual(self.section(report, "Needs your decision"), "- #3 Fix it - **Which?**")
        ((number, comment),) = self.now["comments"]
        self.assertEqual(number, "3")
        self.assertTrue(comment.startswith("**Which?**\n\nTo requeue: "))
        self.assertEqual(self.labels(3), ["needs-decision"])
        self.assertEqual((self.job_names(), self.now["opened"]), (["classify-3"], {}))

    def test_a_failed_comment_leaves_the_labels_alone(self):
        self.github({3: issue()}, fail=["issue comment"],
                    agents={"classify-3": [{"outcome": "needs-decision", "reason": "Which?"}]})
        self.assertIn("could not hand the issue back", self.nightshift())
        self.assertEqual(self.labels(3), ["nightshift"])

    def test_a_question_found_while_building(self):
        steps = ["echo x > x && git add x && git commit -qm x", {"outcome": "needs-decision", "reason": "Which?"}]
        self.github({3: issue()}, agents={"build-3": steps})
        report = self.nightshift()
        self.assertEqual((self.labels(3), self.now["opened"]), (["needs-decision"], {}))
        self.assertIn("Kept the worktree for #3", report)
        self.assertIn("commits that were not pushed", report)
        self.assertEqual(len(self.worktrees()), 1)

    def test_open_prs_past_the_first_thirty_still_count(self):
        other = [
            {"number": n, "title": "t", "url": f"u{n}", "headRefName": "x", "isDraft": False, "body": "",
             "closingIssuesReferences": []}
            for n in range(40)
        ]
        by_body = {**other[0], "url": "by-body", "headRefName": "nightshift/old", "body": "This fixes: #1"}
        by_link = {**other[0], "url": "by-link",
                   "closingIssuesReferences": [{"url": "https://github.com/Octo/repo/issues/2"},
                                               {"url": "https://github.com/else/where/issues/3"}]}
        self.github({1: issue(), 2: issue(), 3: issue()}, prs=[*other, by_body, by_link])
        report = self.nightshift()
        self.assertEqual(self.job_names(), ["build-3", "classify-3", "review-3"])
        self.assertIn("#1 Fix it - skipped: an open PR already covers it: by-body", report)
        self.assertIn("#2 Fix it - skipped: an open PR already covers it: by-link", report)
        self.assertIn("Still open from an earlier run (ready): by-body", report)

    def test_max_counts_issues_built_and_takes_the_oldest(self):
        numbers = range(1, 41)  # more than `gh` lists by default
        question = [{"outcome": "needs-decision", "reason": "?"}]
        self.github({n: issue() for n in numbers}, agents={"classify-2": question})
        report = self.nightshift("--limit", "2", "--max", "3")
        classified = [f"classify-{n}" for n in (1, 2, 3, 4)]
        self.assertEqual(
            self.job_names(),
            ["build-1", "build-3", "build-4", *classified, "review-1", "review-3", "review-4"],
        )
        self.assertIn("3 ready, 0 stuck, 1 need a decision, 36 not run.", report)
        self.assertIn("#40 Fix it - still queued: not reached", report)

    def test_max_below_limit(self):
        self.github({n: issue() for n in (1, 2, 3)})
        self.assertIn("1 ready, 0 stuck, 0 need a decision, 2 not run.", self.nightshift("--max", "1"))
        self.assertEqual(self.job_names(), ["build-1", "classify-1", "review-1"])

    def test_one_failure_does_not_stop_the_others(self):
        bad_json = [{"outcome": "fixable"}]
        self.github({n: issue() for n in range(1, 6)}, agents={
            "classify-1": ["exit 3"], "classify-2": [], "classify-3": bad_json, "build-4": ["exit 9"]})
        report = self.nightshift()
        stuck = self.section(report, "Stuck")
        prefix = "no PR, labeled `nightshift-stuck` (re-add `nightshift` to retry)."
        for line in (
            f"#1 Fix it - {prefix} the classify worker exited 3",
            f"#2 Fix it - {prefix} the classify worker left no readable result",
            f"#3 Fix it - {prefix} the classify worker reported `fixable` without `area`",
            f"#4 Fix it - {prefix} the build worker exited 9",
        ):
            self.assertIn(line, stuck)
        self.assertIn("#5", self.section(report, "Ready to merge"))
        self.assertEqual(self.labels(4), ["nightshift-stuck"])

    def test_an_issue_that_left_the_queue_after_it_was_read(self):
        self.github({1: issue(labels=["nightshift", "needs-decision"])})
        self.assertIn("#1 Fix it - skipped: also labeled `needs-decision`", self.nightshift())
        self.assertEqual((self.jobs(), self.now["comments"]), ([], []))

    def test_review_notes_reach_the_pr(self):
        steps = ["echo x > x && git add x && git commit -qm x", {**BUILT, "review_notes": "Rejected one: guarded."}]
        self.github({1: issue()}, agents={"build-1": steps})
        self.nightshift()
        (pr,) = self.now["opened"].values()
        self.assertIn("## Review notes\n\nRejected one: guarded.", pr["body"])

    def test_a_crash_in_our_own_code_still_cleans_up(self):
        real = nightshift_unit.build

        def build(context, unit):
            real(context, unit) if unit.number != 3 else 1 / 0

        self.github({1: issue(), 2: issue(), 3: issue()})
        with mock.patch.object(nightshift_runner, "build", build):
            report = self.nightshift()
        self.assertIn("labeled `nightshift-stuck` (re-add `nightshift` to retry). internal error: ZeroDivisionError", report)
        self.assertIn("2 ready", report)
        self.assertEqual(self.worktrees(), [])

    def test_a_crash_in_the_run_itself_still_reports_and_unlocks(self):
        self.github({1: issue(), 2: issue(), 3: issue()})
        with mock.patch.object(nightshift_runner, "batches", side_effect=KeyError("bug")):
            with self.assertRaises(KeyError):
                self.nightshift()
        report = (self.state_dir / "report.md").read_text()
        self.assertIn("**Stopped early:** internal error: KeyError('bug')", report)
        self.assertIn("3 not run", report)
        self.assertEqual((self.worktrees(), list(self.state_dir.glob("run.lock"))), ([], []))


class Drafts(NightshiftCase):
    """Work that is not good enough stays a draft, says why, and leaves the queue."""

    def one_draft(self, reason, **state):
        self.github({1: issue()}, **state)
        report = self.nightshift()
        (pr,) = self.now["opened"].values()
        self.assertFalse(pr["ready"])
        self.assertIn(reason, pr["body"].split("## Why this is a draft")[1])
        self.assertIn(reason, self.section(report, "Stuck"))
        self.assertEqual(self.labels(1), ["nightshift-pr"])
        self.forget()
        return report

    def test_reasons(self):
        commit = "echo x > {0} && git add -A && git commit -qm x"
        cases = {
            # The worker says it passed. The verifier decides.
            "the verifier exited 1": [commit.format("broken"), BUILT],
            "left uncommitted changes": [commit.format("x"), "echo y > y", BUILT],
            "out of ideas": [commit.format("x"), {"outcome": "failed", "reason": "out of ideas"}],
            "the build worker exited 5": [commit.format("x"), "exit 5"],
        }
        for reason, steps in cases.items():
            with self.subTest(reason):
                report = self.one_draft(reason, agents={"build-1": steps})
                self.assertEqual("uncommitted changes" in self.section(report, "Run notes"), "uncommitted" in reason)
                self.git("worktree", "prune")

    def test_the_verifier_comes_from_the_base(self):
        weaken = "sed 's/^test .*/true/' AGENTS.md >x && mv x AGENTS.md && touch broken"
        weaken += " && git add -A && git commit -qm x"
        self.one_draft("the verifier exited 1", agents={"build-1": [weaken, BUILT]})

    def test_nothing_is_published_from_a_tree_we_cannot_trust(self):
        rewrite = "git update-ref refs/heads/$(git branch --show-current) $(git commit-tree -m x HEAD^{tree})"
        cases = {
            "committed nothing": [BUILT],
            "rewrote history": [rewrite, BUILT],
            "on something other than": ["git checkout -qb other && echo x > x && git add x && git commit -qm x", BUILT],
        }
        for reason, steps in cases.items():
            with self.subTest(reason):
                self.github({1: issue()}, agents={"build-1": steps})
                self.assertIn(reason, self.section(self.nightshift(), "Stuck"))
                self.assertEqual((self.now["opened"], self.labels(1)), ({}, ["nightshift-stuck"]))
                self.assertEqual(self.git("branch", "--list", "nightshift/*", cwd=self.origin), "")
                self.forget()
                self.git("worktree", "prune")

    def test_ci_failure_fixed_once(self):
        self.github({1: issue()}, ci={"1": [[BAD], [BAD], [GOOD]]})
        report = self.nightshift()
        self.assertIn("CI: passed after one fix.", report)
        self.assertNotIn("has not been reviewed", report)
        (pr,) = self.now["opened"].values()
        self.assertTrue(pr["ready"])
        self.assertEqual(self.job_names(), ["build-1", "classify-1", "fix-ci-1", "review-1", "review-ci-1"])
        fix_ci_job = next(job for job in self.jobs() if job["job"] == "fix-ci-1")
        self.assertEqual(fix_ci_job["facts"]["failed checks"], "test")

    def test_ci_failures_that_stay_drafts(self):
        always = {"1": [[BAD]]}
        built = {"outcome": "built", "summary": "s"}
        self.one_draft("CI failed: test", ci=always)
        for reason, steps in {
            "was not fixed: flaky": [{"outcome": "failed", "reason": "flaky"}],
            "was not fixed: the fix-ci worker exited 2": ["exit 2"],
            "the fix committed nothing": [built],
            "the verifier exited 1": ["touch broken && git add -A && git commit -qm x", built],
        }.items():
            with self.subTest(reason):
                self.git("worktree", "prune")
                self.one_draft(reason, ci=always, agents={"fix-ci-1": steps})
        self.assertEqual(self.job_names().count("fix-ci-1"), 5)

    def test_github_failures_around_the_pr(self):
        for call, status, message in (
            ("pr create", "labeled `nightshift-stuck`", "was pushed, but its PR could not be opened"),
            ("issue edit", "Review: pass", "could not swap the label"),
            ("pr edit", "Review: pass", "the PR body is out of date"),
            ("pr ready", "pull/100. gh pr ready", "HTTP 500"),
        ):
            with self.subTest(call):
                self.github({1: issue()}, fail=[call])
                report = self.nightshift()
                self.assertIn(status, report)
                self.assertIn(message, report)
                self.forget()
                self.git("worktree", "prune")


if __name__ == "__main__":
    unittest.main()
