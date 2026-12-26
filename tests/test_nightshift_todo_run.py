"""Full Nightshift runs with `docs/todo/` tracker and spec-area awareness."""

import json
import unittest
from unittest import mock

from nightshift_case import GOOD, NightshiftCase, issue
from shifts_lib import nightshift_runner
from test_nightshift_todo import bug_md

BUILT = {"outcome": "built", "contract": "1. Fixed.", "summary": "Fixed cleanly.", "review": "pass"}


class TodoRuns(NightshiftCase):
    def add_specs_and_todos(self, specs, todos):
        self.write("my repo/docs/specs/SPEC.md", "# Project\n")
        for area in specs:
            self.write(f"my repo/docs/specs/{area}.md", f"# {area}\n\n## Behavior\n\n- Works.\n")
        for name, content in todos.items():
            self.write(f"my repo/docs/todo/{name}", content)
        self.commit_and_push()

    def test_clear_bug_todo_becomes_ready_pr_and_deletes_todo(self):
        self.add_specs_and_todos(["storage"], {"storage-ttl.md": bug_md()})
        steps = [
            "rm docs/todo/storage-ttl.md && "
            "mkdir -p docs/plans && echo '# Plan' > docs/plans/2026-12-26-storage-ttl.md && "
            "echo '- Keys expire after ttl seconds.' >> docs/specs/storage.md && "
            "echo fixed > src/a1/ttl.py && git add -A && git commit -qm 'Fix storage TTL'",
            BUILT,
        ]
        self.github({}, agents={"build-storage-ttl": steps}, ci={"storage-ttl": [[GOOD], [GOOD]]})
        report = self.nightshift("--tracker", "todo")

        (pr,) = self.now["opened"].values()
        self.assertEqual((pr["base"], pr["title"], pr["ready"]), ("main", "Nightshift: Fix TTL expiry", True))
        self.assertIn("Resolves docs/todo/storage-ttl.md\n", pr["body"])
        self.assertIn("## Contract\n\n1. Fixed.", pr["body"])
        self.assertIn("docs/todo/storage-ttl.md (Fix TTL expiry)", self.section(report, "Ready to merge"))
        self.assertEqual(self.worktrees(), [])
        # Todo tracker never creates GitHub issue labels or edits issues.
        self.assertFalse(any(call[:2] in (["label", "create"], ["issue", "edit"]) for call in self.now["calls"]))
        # Todo was deleted on the pushed branch, untouched on main.
        self.assertTrue((self.repo / "docs/todo/storage-ttl.md").exists())
        diff = self.git("diff", "--name-status", f"main..{pr['head']}", cwd=self.origin)
        self.assertIn("D\tdocs/todo/storage-ttl.md", diff)
        self.assertIn("A\tdocs/plans/2026-12-26-storage-ttl.md", diff)

        classify, build, review = self.jobs()
        self.assertEqual(classify["facts"]["area"], "storage")
        self.assertEqual(classify["facts"]["spec"], "docs/specs/storage.md")
        self.assertEqual(build["facts"]["todo path"], "docs/todo/storage-ttl.md")
        self.assertEqual(review["facts"]["seat"], "reviewer-deep")

    def test_ambiguous_bug_todos_need_decision_and_stay_untouched(self):
        self.add_specs_and_todos(
            ["storage"],
            {
                "storage-undecided.md": bug_md("Undecided TTL", intended="Undecided"),
                "storage-breaking.md": bug_md("Breaking TTL", callers="Yes"),
                "storage-code-choice.md": bug_md("Code choice"),
            },
        )
        self.github(
            {},
            agents={
                "classify-storage-code-choice": [
                    {"outcome": "needs-decision", "reason": "Should empty key raise or return None?"}
                ]
            },
        )
        report = self.nightshift("--tracker", "todo")

        decision = self.section(report, "Needs your decision")
        self.assertIn("docs/todo/storage-undecided.md (Undecided TTL)", decision)
        self.assertIn("`What was intended` is `Undecided`", decision)
        self.assertIn("docs/todo/storage-breaking.md (Breaking TTL)", decision)
        self.assertIn("`Callers could depend on the current behavior` is `Yes`", decision)
        self.assertIn("docs/todo/storage-code-choice.md (Code choice)", decision)
        self.assertIn("Should empty key raise or return None?", decision)
        # Only the code-choice todo ran classify; deterministic rejections spent zero worker turns.
        self.assertEqual(self.job_names(), ["classify-storage-code-choice"])
        self.assertEqual(self.now["opened"], {})
        self.assertEqual(self.git("branch", "--list", "nightshift/*", cwd=self.origin), "")
        for name in ("storage-undecided.md", "storage-breaking.md", "storage-code-choice.md"):
            self.assertTrue((self.repo / "docs/todo" / name).exists())

    def test_untested_todo_removes_covered_items_and_writes_covers_lines(self):
        self.add_specs_and_todos(
            ["api"],
            {"api-untested.md": '# Untested: API\n\n- "Returns 404 on miss."\n- "Retries on 503."\n'},
        )
        open_pr = {
            "number": 9,
            "title": "Nightshift: API tests",
            "url": "https://github.com/octo/repo/pull/9",
            "headRefName": "nightshift/old-api",
            "isDraft": False,
            "body": 'Updates docs/todo/api-untested.md\n\n- Covers: "Returns 404 on miss."\n',
            "closingIssuesReferences": [],
            "files": [],
        }
        # Worker removes ONLY the uncovered statement, leaving the open-PR statement intact.
        steps = [
            "printf '# Untested: API\\n\\n- \"Returns 404 on miss.\"\\n' > docs/todo/api-untested.md && "
            "echo test > src/a1/test_retry.py && git add -A && git commit -qm 'Test retries'",
            BUILT,
        ]
        self.github({}, prs=[open_pr], agents={"build-api-untested": steps})
        report = self.nightshift("--tracker", "todo")

        (pr,) = self.now["opened"].values()
        self.assertTrue(pr["ready"])
        self.assertIn("Updates docs/todo/api-untested.md\n", pr["body"])
        self.assertIn('- Covers: "Retries on 503."', pr["body"])
        self.assertNotIn('- Covers: "Returns 404 on miss."', pr["body"])
        self.assertIn("skipped 1 statement(s)", report)
        # Worker's todo.json contained ONLY the uncovered statement.
        todo_json = json.loads((self.only_run() / "todo-api-untested/todo.json").read_text())
        self.assertEqual(todo_json["statements"], ["Retries on 503."])

    def test_untested_todo_deleted_when_empty_and_draft_when_cleanup_missed(self):
        self.add_specs_and_todos(
            ["api", "storage"],
            {
                "api-untested.md": '# Untested: API\n\n- "Returns 404 on miss."\n',
                "storage-ttl.md": bug_md(),
            },
        )
        # api-untested deleted cleanly; storage-ttl forgets to delete its todo file -> draft!
        self.github(
            {},
            agents={
                "build-api-untested": [
                    "rm docs/todo/api-untested.md && echo t > src/a1/t.py && git add -A && git commit -qm 'Add test'",
                    BUILT,
                ],
                "build-storage-ttl": [
                    "echo fix > src/a2/fix.py && git add -A && git commit -qm 'Forgot to delete todo'",
                    BUILT,
                ],
            },
        )
        report = self.nightshift("--tracker", "todo")
        by_title = {pr["title"]: pr for pr in self.now["opened"].values()}
        api_pr = by_title["Nightshift: Untested: API"]
        self.assertTrue(api_pr["ready"])
        self.assertIn("Resolves docs/todo/api-untested.md", api_pr["body"])
        self.assertIn('- Covers: "Returns 404 on miss."', api_pr["body"])

        storage_pr = by_title["Nightshift: Fix TTL expiry"]
        self.assertFalse(storage_pr["ready"])
        self.assertIn("did not delete docs/todo/storage-ttl.md", storage_pr["body"])
        self.assertIn("did not delete docs/todo/storage-ttl.md", self.section(report, "Stuck"))

    def test_same_area_todos_defer_additional_same_area_unit(self):
        self.add_specs_and_todos(
            ["api", "storage"],
            {
                "api-rate.md": bug_md("API rate"),
                "storage-a.md": bug_md("Storage A"),
                "storage-b.md": bug_md("Storage B"),
                "misc-x.md": bug_md("Misc X"),
            },
        )
        self.github({})
        seen_batches = []
        real_batches = nightshift_runner.batches

        def record(units, limit):
            grouped = real_batches(units, limit)
            seen_batches.extend([[u.todo_slug for u in batch] for batch in grouped])
            return grouped

        with mock.patch.object(nightshift_runner, "batches", side_effect=record):
            report = self.nightshift("--tracker", "todo", "--limit", "3")
        self.assertEqual(seen_batches, [["api-rate", "misc-x", "storage-a"]])
        self.assertIn("3 ready, 0 stuck, 0 need a decision, 1 not run.", report)
        self.assertIn("docs/todo/storage-b.md", self.section(report, "Deferred (area busy)"))

    def test_colliding_todo_slugs_get_distinct_worktrees_and_branches(self):
        area_a = "very-long-component-name-for-worktree-collision-a"
        area_b = "very-long-component-name-for-worktree-collision-b"
        self.add_specs_and_todos(
            [area_a, area_b],
            {f"{area_a}-read.md": bug_md("Expired read"), f"{area_b}-write.md": bug_md("Expired write")},
        )
        self.github({})
        report = self.nightshift("--tracker", "todo", "--limit", "2")
        self.assertIn("2 ready, 0 stuck", report)
        heads = sorted(pr["head"] for pr in self.now["opened"].values())
        self.assertEqual(len(set(heads)), 2)
        self.assertEqual(self.worktrees(), [])

    def test_tracker_auto_issues_and_todo_selection(self):
        self.add_specs_and_todos(["storage"], {"storage-ttl.md": bug_md()})

        # auto with 0 open issues + docs/todo/*.md -> todo tracker.
        self.github({})
        report = self.nightshift()
        self.assertIn("Tracker: todo (auto:", report)
        self.assertEqual(self.job_names(), ["build-storage-ttl", "classify-storage-ttl", "review-storage-ttl"])

        # auto with an open nightshift issue + docs/todo/*.md -> issues tracker.
        self.forget()
        (self.tmp / "agents.log").unlink()
        self.github({5: issue("Issue wins in auto")})
        report = self.nightshift()
        self.assertIn("Tracker: issues (auto: 1 open `nightshift` issue(s))", report)
        self.assertEqual(self.job_names(), ["build-5", "classify-5", "review-5"])
        # Issues classifier also receives canonical spec areas!
        classify_job = self.jobs()[0]
        self.assertEqual(classify_job["facts"]["spec areas"], "storage")

        # --tracker todo ignores open GitHub issues.
        self.forget()
        (self.tmp / "agents.log").unlink()
        self.github({5: issue("Ignored by --tracker todo")})
        report = self.nightshift("--tracker", "todo")
        self.assertIn("Tracker: todo (docs/todo/)", report)
        self.assertEqual(self.job_names(), ["build-storage-ttl", "classify-storage-ttl", "review-storage-ttl"])

        # --tracker issues ignores docs/todo/.
        self.forget()
        (self.tmp / "agents.log").unlink()
        self.github({})
        report = self.nightshift("--tracker", "issues")
        self.assertIn("Tracker: issues (GitHub issues labeled `nightshift`)", report)
        self.assertIn("Nothing was queued.", report)
        self.assertEqual(self.jobs(), [])

    def test_issues_defer_same_spec_area_from_docs_specs(self):
        self.add_specs_and_todos(["api", "storage"], {})
        self.github(
            {1: issue("S1"), 2: issue("S2"), 3: issue("A1")},
            agents={
                "classify-1": [{"outcome": "fixable", "area": "storage"}],
                "classify-2": [{"outcome": "fixable", "area": "storage"}],
                "classify-3": [{"outcome": "fixable", "area": "api"}],
            },
        )
        seen_batches = []
        real_batches = nightshift_runner.batches

        def record(units, limit):
            grouped = real_batches(units, limit)
            seen_batches.extend([[(u.number, u.area) for u in batch] for batch in grouped])
            return grouped

        with mock.patch.object(nightshift_runner, "batches", side_effect=record):
            report = self.nightshift("--tracker", "issues", "--limit", "3")
        self.assertEqual(seen_batches, [[(1, "storage"), (3, "api")]])
        self.assertIn("2 ready, 0 stuck, 0 need a decision, 1 not run.", report)
        self.assertIn("#2 S2", self.section(report, "Deferred (area busy)"))


if __name__ == "__main__":
    unittest.main()
