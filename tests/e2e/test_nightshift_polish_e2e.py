"""Subprocess E2E tests for authoritative review contracts, outage abort, transient retries, and cross-night Area deferral."""

from __future__ import annotations

import json
import unittest
from pathlib import Path

try:
    from e2e.harness import NightshiftE2ECase, issue
except ImportError:
    from harness import NightshiftE2ECase, issue


def _bug_todo(title: str, intended: str = "Evict expired entries.") -> str:
    return (
        f"# {title}\n\n"
        "- **Where:** `src/storage/mod.py:1`\n"
        "- **What the code does:** Leaves stale data.\n"
        f"- **What was intended:** {intended}\n"
        "- **Evidence:** Unit test.\n"
        "- **Callers could depend on the current behavior:** No\n"
    )


class NightshiftPolishE2E(NightshiftE2ECase):
    def _add_specs_and_todos(self, areas: list[str], todos: dict[str, str]) -> None:
        links = "\n".join(f"- [{area}]({area}.md): {area}." for area in areas)
        self.write("project/docs/specs/SPEC.md", f"# Project\n\n## Areas\n\n{links}\n")
        for area in areas:
            self.write(f"project/docs/specs/{area}.md", f"# {area}\n\n## Behavior\n\n- Works.\n")
        for name, body in todos.items():
            self.write(f"project/docs/todo/{name}", body)
        self.commit_and_push("add specs and todos")

    def test_cross_night_area_deferral_defers_storage_while_open_nightshift_pr_exists(self) -> None:
        self._add_specs_and_todos(["api", "storage"], {"storage-a.md": _bug_todo("Storage A")})
        self.github({})

        # Night 1: builds storage-a and writes `Area: storage` into the PR body.
        self.run_nightshift("--tracker", "todo", repo=self.repo)
        (pr_url, pr1) = next(iter(self.now["opened"].items()))
        self.assertTrue(pr1["ready"])
        self.assertIn("Area: storage\n", pr1["body"])

        # Night 2: PR #100 remains open; add storage-b and api-a todos.
        self.write("project/docs/todo/storage-b.md", _bug_todo("Storage B"))
        self.write("project/docs/todo/api-a.md", _bug_todo("API A"))
        self.commit_and_push("add night 2 todos")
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
        self.agents_log.unlink()
        self.github({}, prs=[open_pr])

        self.run_nightshift("--tracker", "todo", "--limit", "3", repo=self.repo)
        self.assertEqual(len(self.now["opened"]), 1)
        (pr2,) = self.now["opened"].values()
        self.assertEqual(pr2["title"], "Nightshift: API A")
        self.assertIn("Area: api\n", pr2["body"])
        self.assertNotIn("build-storage-b", [j["job"] for j in self.jobs()])
        report = (self.state_dir / "report.md").read_text(encoding="utf-8")
        deferred = self.section(report, "Deferred (area busy)")
        self.assertIn("docs/todo/storage-b.md (Storage B)", deferred)
        self.assertIn(f"area `storage` already taken by open PR {pr_url}", deferred)

    def test_whole_wave_classify_outage_aborts_early_without_stuck_labels(self) -> None:
        self.github(
            {n: issue(f"Queued issue {n}") for n in range(1, 5)},
            agents={"classify-1": ["exit 1"], "classify-2": ["exit 1"]},
        )

        self.run_nightshift("--limit", "2", repo=self.repo, expected_code=1)
        self.assertFalse((self.state_dir / "run.lock").exists())
        self.assertEqual(sorted(j["job"] for j in self.jobs()), ["classify-1", "classify-2"])
        for number in range(1, 5):
            self.assertEqual(self.labels(number), ["nightshift"])
        report = (self.state_dir / "report.md").read_text(encoding="utf-8")
        self.assertIn("**Stopped early:** all 2 classify worker(s) failed with runtime errors", report)
        self.assertIn("#3 Queued issue 3 - still queued", report)

    def test_authoritative_contract_passed_to_reviewer_with_supplementary_plan(self) -> None:
        self._add_specs_and_todos(["storage"], {"storage-ttl.md": _bug_todo("TTL fix", intended="Expire at >= ttl.")})
        plan_rel = "docs/plans/2026-12-26-storage-ttl.md"
        self.github(
            {},
            agents={
                "build-storage-ttl": [
                    f"rm docs/todo/storage-ttl.md && mkdir -p docs/plans && "
                    f"echo '# Settled plan' > {plan_rel} && echo ok > src/a1/ttl.py && "
                    f"git add -A && git commit -qm 'Fix TTL'",
                    {"outcome": "built", "contract": "MISLEADING_CONTRACT", "summary": "PRIVATE_NOTE"},
                ]
            },
        )

        self.run_nightshift("--tracker", "todo", repo=self.repo)
        review_job = next(j for j in self.jobs() if j["job"] == "review-storage-ttl")
        contract_path = Path(review_job["facts"]["contract"])
        self.assertTrue(str(contract_path).endswith("/todo-storage-ttl/todo.json"))
        raw = contract_path.read_text(encoding="utf-8")
        self.assertIn("Expire at >= ttl.", raw)
        self.assertNotIn("MISLEADING_CONTRACT", raw)
        self.assertNotIn("PRIVATE_NOTE", raw)
        self.assertEqual(review_job["facts"].get("plan"), plan_rel)

    def test_todo_transient_error_retries_once_then_caches_stuck(self) -> None:
        self._add_specs_and_todos(["api"], {"api-crash.md": _bug_todo("Crash bug")})
        self.github({}, agents={"build-api-crash": ["exit 7"]})

        # Run 1: transient JobError does NOT poison todo_state.json.
        self.run_nightshift("--tracker", "todo", repo=self.repo)
        state_path = self.state_dir / "todo_state.json"
        self.assertFalse(state_path.exists() and "docs/todo/api-crash.md" in json.loads(state_path.read_text()).get("entries", {}))

        # Run 2: second transient JobError caches stuck.
        self.run_nightshift("--tracker", "todo", repo=self.repo)
        entries = json.loads(state_path.read_text(encoding="utf-8"))["entries"]
        self.assertEqual(entries["docs/todo/api-crash.md"]["outcome"], "stuck")

        # Run 3: cached stuck skips with zero workers.
        self.agents_log.unlink()
        self.run_nightshift("--tracker", "todo", repo=self.repo)
        self.assertEqual(self.jobs(), [])

    def test_prose_mention_of_sibling_todo_in_pr_body_does_not_mark_it_covered(self) -> None:
        self._add_specs_and_todos(
            ["limiter"],
            {
                "limiter-untested.md": '# Untested: Limiter\n\n- "Enforces quota."\n',
                "limiter-zero-window.md": _bug_todo("Zero-tick window", intended="Undecided"),
            },
        )
        open_pr = {
            "number": 7,
            "url": "https://github.com/example/repo/pull/7",
            "title": "Nightshift: Untested: Limiter",
            "headRefName": "nightshift/20261226-limiter-untested",
            "body": (
                "Resolves docs/todo/limiter-untested.md\n\n"
                "Area: limiter\n\n"
                "The undecided behavior (docs/todo/limiter-zero-window.md) is left untouched.\n"
            ),
            "isDraft": False,
            "closingIssuesReferences": [],
            "files": [],
        }
        self.github({}, prs=[open_pr])
        self.run_nightshift("--tracker", "todo", repo=self.repo)
        report = (self.state_dir / "report.md").read_text(encoding="utf-8")
        self.assertIn("docs/todo/limiter-untested.md (Untested: Limiter) - skipped: an open PR already covers it", report)
        decisions = self.section(report, "Needs your decision")
        self.assertIn("docs/todo/limiter-zero-window.md (Zero-tick window)", decisions)


if __name__ == "__main__":
    unittest.main()
