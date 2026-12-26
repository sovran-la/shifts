"""End-to-end tests for bin/nightshift with `--tracker todo` and `--tracker auto`."""

from __future__ import annotations

import json
import os
import shlex
import unittest
from pathlib import Path

try:
    from e2e.harness import GOOD, RUNNING, NightshiftE2ECase, issue
except ImportError:
    from harness import GOOD, RUNNING, NightshiftE2ECase, issue

BUILT = {"outcome": "built", "contract": "1. Behavior verified.", "summary": "Resolved cleanly.", "review": "pass"}


def bug_todo(
    title: str = "Fix TTL expiry",
    *,
    where: str = "src/storage/ttl.py:12",
    intended: str = "Evict entries once elapsed time reaches ttl.",
    callers: str = "No",
) -> str:
    return (
        f"# {title}\n\n"
        f"- **Where:** `{where}`\n"
        f"- **What the code does:** Expired entries stay cached.\n"
        f"- **What was intended:** {intended}\n"
        f"- **Evidence:** Unit test expectation and spec.\n"
        f"- **Callers could depend on the current behavior:** {callers}\n"
        f"- **Spec statement left out:** Expired entries are evicted on read.\n"
    )


def wait_for(path: Path) -> str:
    q = shlex.quote(str(path))
    return f"i=0; while [ ! -f {q} ] && [ $i -lt 100 ]; do sleep 0.05; i=$((i+1)); done; test -f {q}"


class TodoNightshiftE2E(NightshiftE2ECase):
    """Real git + bare origin.git + fake gh/claude E2E tests for `docs/todo/`."""

    def add_specs_and_todos(self, areas: list[str], todos: dict[str, str], *, message: str = "add specs") -> None:
        links = "\n".join(f"- [{area}]({area}.md): {area} behavior." for area in areas)
        self.write("project/docs/specs/SPEC.md", f"# Project\n\n## Summary\n\nTest repo.\n\n## Areas\n\n{links}\n")
        for area in areas:
            self.write(f"project/docs/specs/{area}.md", f"# {area}\n\n## Behavior\n\n- Works as specified.\n")
        for name, body in todos.items():
            self.write(f"project/docs/todo/{name}", body)
        self.commit_and_push(message)

    def test_clear_bug_todo_full_lifecycle(self) -> None:
        self.write("project/.github/workflows/ci.yml", "name: CI\non: push\n")
        self.add_specs_and_todos(["storage"], {"storage-ttl.md": bug_todo()})
        plan_path = "docs/plans/2026-12-26-storage-ttl.md"
        build_steps = [
            f"mkdir -p docs/plans src/storage && "
            f"printf -- '---\\ntitle: Fix TTL expiry\\nspecs: [docs/specs/storage.md]\\nchange: fix\\n---\\n\\n"
            f"## Open questions\\n\\nNone.\\n' > {plan_path} && "
            f"printf -- '- Expired entries are evicted on read.\\n' >> docs/specs/storage.md && "
            f"printf 'def is_expired(age, ttl): return age >= ttl\\n' > src/storage/ttl.py && "
            f"printf 'assert is_expired(5, 5)\\n' > src/storage/test_ttl.py && "
            f"rm docs/todo/storage-ttl.md && git add -A && git commit -qm 'Fix storage TTL expiry'",
            {
                "outcome": "built",
                "contract": f"Plan: `{plan_path}`\n1. Expired entries are evicted on read.",
                "summary": "Evict expired storage entries and delete resolved todo.",
                "review": "pass",
            },
        ]
        self.github({}, agents={"build-storage-ttl": build_steps}, ci={"storage-ttl": [[RUNNING], [GOOD], [GOOD]]})

        done = self.run_nightshift("--tracker", "todo", repo=self.repo)
        self.assertFalse((self.state_dir / "run.lock").exists())
        self.assertEqual(self.worktrees(), [])

        (pr_url, pr) = next(iter(self.now["opened"].items()))
        self.assertRegex(pr["head"], r"\Anightshift/\d{8}-storage-ttl\Z")
        self.assertEqual((pr["base"], pr["title"], pr["ready"]), ("main", "Nightshift: Fix TTL expiry", True))
        self.assertIn("Resolves docs/todo/storage-ttl.md", pr["body"])
        self.assertIn("- CI: passed", pr["body"])
        self.assertNotIn("## Why this is a draft", pr["body"])
        self.assertFalse(any(c[:2] in (["pr", "merge"], ["label", "create"], ["issue", "edit"]) for c in self.now["calls"]))

        diff = self.git("diff", "--name-status", f"main..{pr['head']}", cwd=self.origin)
        for change in ("D\tdocs/todo/storage-ttl.md", f"A\t{plan_path}", "M\tdocs/specs/storage.md", "A\tsrc/storage/ttl.py", "A\tsrc/storage/test_ttl.py"):
            self.assertIn(change, diff)
        self.assertTrue((self.repo / "docs/todo/storage-ttl.md").is_file())

        jobs = self.jobs()
        self.assertEqual([j["job"] for j in jobs], ["classify-storage-ttl", "build-storage-ttl"])
        self.assertEqual((jobs[0]["facts"]["area"], jobs[0]["facts"]["spec"]), ("storage", "docs/specs/storage.md"))
        self.assertTrue(Path(jobs[1]["cwd"]).is_relative_to(self.state_dir / "runs"))

        report = (self.state_dir / "report.md").read_text(encoding="utf-8")
        self.assertIn(pr_url, self.section(report, "Ready to merge"))
        self.assertIn("docs/todo/storage-ttl.md (Fix TTL expiry)", self.section(report, "Ready to merge"))
        self.assertEqual(done.stdout, report + "\n")

    def test_same_area_serialization_and_disjoint_parallel_batch(self) -> None:
        self.add_specs_and_todos(
            ["api", "storage"],
            {
                "api-rate.md": bug_todo("API rate limit", where="src/api/rate.py:8"),
                "storage-a.md": bug_todo("Storage A", where="src/storage/a.py:4"),
                "storage-b.md": bug_todo("Storage B", where="src/storage/b.py:4"),
            },
        )
        sync = self.tmp / "sync"
        sync.mkdir()
        api_go, sa_go, sa_done, sb_go, events = (
            sync / name for name in ("api.started", "sa.started", "sa.done", "sb.started", "events.log")
        )
        q = lambda p: shlex.quote(str(p))  # noqa: E731

        # --limit 3 permits 3 workers; api-rate + storage-a run together in batch 1,
        # while storage-b (same `storage` area) runs strictly in batch 2 after storage-a finishes.
        agents = {
            "build-api-rate": [
                f"touch {q(api_go)} && {wait_for(sa_go)} && echo api-rate >> {q(events)} && "
                "rm docs/todo/api-rate.md && echo 1 > src/a1/api.py && git add -A && git commit -qm 'Fix api'",
                BUILT,
            ],
            "build-storage-a": [
                f"touch {q(sa_go)} && {wait_for(api_go)} && test ! -f {q(sb_go)} && "
                f"echo storage-a >> {q(events)} && touch {q(sa_done)} && "
                "rm docs/todo/storage-a.md && echo 1 > src/a2/sa.py && git add -A && git commit -qm 'Fix sa'",
                BUILT,
            ],
            "build-storage-b": [
                f"test -f {q(sa_done)} && touch {q(sb_go)} && echo storage-b >> {q(events)} && "
                "rm docs/todo/storage-b.md && echo 1 > src/a3/sb.py && git add -A && git commit -qm 'Fix sb'",
                BUILT,
            ],
        }
        self.github({}, agents=agents)

        self.run_nightshift("--tracker", "todo", "--limit", "3", "--max", "3", repo=self.repo)
        self.assertFalse((self.state_dir / "run.lock").exists())
        self.assertEqual(self.worktrees(), [])
        self.assertEqual(len(self.now["opened"]), 3)
        self.assertTrue(all(pr["ready"] for pr in self.now["opened"].values()))

        logged = events.read_text(encoding="utf-8").splitlines()
        self.assertEqual(set(logged[:2]), {"api-rate", "storage-a"})
        self.assertEqual(logged[2], "storage-b")

    def test_untested_statements_skip_open_pr_and_delete_when_empty(self) -> None:
        # Sub-case A: open PR covers one statement -> unit skips it and trims only the uncovered item.
        self.add_specs_and_todos(
            ["api"],
            {"api-untested.md": '# Untested: API\n\n- "Returns 404 on unknown id."\n- "Returns 429 on limit."\n'},
        )
        open_pr = {
            "number": 12,
            "title": "Nightshift: Untested: API",
            "url": "https://github.com/octo/repo/pull/12",
            "headRefName": "nightshift/20261225-api-untested",
            "isDraft": False,
            "body": 'Updates docs/todo/api-untested.md\n\n- Covers: "Returns 404 on unknown id."\n',
            "closingIssuesReferences": [],
            "files": [],
        }
        partial_steps = [
            'printf \'# Untested: API\\n\\n- "Returns 404 on unknown id."\\n\' > docs/todo/api-untested.md && '
            "echo 'def test_429(): pass' > src/a1/test_rate.py && git add -A && git commit -qm 'Test 429'",
            BUILT,
        ]
        self.github({}, prs=[open_pr], agents={"build-api-untested": partial_steps})

        self.run_nightshift("--tracker", "todo", repo=self.repo)
        self.assertFalse((self.state_dir / "run.lock").exists())
        (pr1,) = self.now["opened"].values()
        self.assertTrue(pr1["ready"])
        self.assertIn("Updates docs/todo/api-untested.md", pr1["body"])
        self.assertIn('- Covers: "Returns 429 on limit."', pr1["body"])
        self.assertNotIn('- Covers: "Returns 404 on unknown id."', pr1["body"])
        diff1 = self.git("diff", "--name-status", f"main..{pr1['head']}", cwd=self.origin)
        self.assertIn("M\tdocs/todo/api-untested.md", diff1)
        self.assertNotIn("docs/plans/", diff1)
        self.assertIn("skipped 1 statement(s)", (self.state_dir / "report.md").read_text(encoding="utf-8"))
        (todo_json,) = (self.state_dir / "runs").rglob("todo-api-untested/todo.json")
        self.assertEqual(json.loads(todo_json.read_text(encoding="utf-8"))["statements"], ["Returns 429 on limit."])

        # Sub-case B: single untested item -> test-only unit deletes docs/todo/api-untested.md when empty.
        self.write("project/docs/todo/api-untested.md", '# Untested: API\n\n- "Returns 400 on negative limit."\n')
        self.commit_and_push("single untested item")
        delete_steps = [
            "rm docs/todo/api-untested.md && echo 'def test_400(): pass' > src/a1/test_400.py && "
            "git add -A && git commit -qm 'Test negative limit'",
            BUILT,
        ]
        self.github({}, agents={"build-api-untested": delete_steps})

        self.run_nightshift("--tracker", "todo", repo=self.repo)
        self.assertFalse((self.state_dir / "run.lock").exists())
        (pr2,) = self.now["opened"].values()
        self.assertTrue(pr2["ready"])
        self.assertIn("Resolves docs/todo/api-untested.md", pr2["body"])
        self.assertIn('- Covers: "Returns 400 on negative limit."', pr2["body"])
        diff2 = self.git("diff", "--name-status", f"main..{pr2['head']}", cwd=self.origin)
        self.assertIn("D\tdocs/todo/api-untested.md", diff2)
        self.assertNotIn("docs/plans/", diff2)

    def test_ambiguous_bug_todos_untouched_with_decisions_in_report(self) -> None:
        undecided_md = bug_todo("Undecided expiry", intended="Undecided")
        breaking_md = bug_todo("Breaking expiry", callers="Yes")
        choice_md = bug_todo("Negative TTL choice")
        self.add_specs_and_todos(
            ["storage"],
            {"storage-undecided.md": undecided_md, "storage-breaking.md": breaking_md, "storage-choice.md": choice_md},
        )
        question = "Should negative TTL delete immediately or raise ValueError?"
        self.github({}, agents={"classify-storage-choice": [{"outcome": "needs-decision", "reason": question}]})

        self.run_nightshift("--tracker", "todo", repo=self.repo)
        self.assertFalse((self.state_dir / "run.lock").exists())
        self.assertEqual(self.worktrees(), [])

        self.assertEqual(self.now["opened"], {})
        self.assertEqual(self.git("branch", "--list", "nightshift/*"), "")
        self.assertEqual(self.git("branch", "--list", "nightshift/*", cwd=self.origin), "")
        self.assertEqual(self.git("status", "--porcelain"), "")
        for name, expected in (("storage-undecided.md", undecided_md), ("storage-breaking.md", breaking_md), ("storage-choice.md", choice_md)):
            self.assertEqual((self.repo / "docs/todo" / name).read_text(encoding="utf-8"), expected)
        self.assertEqual([j["job"] for j in self.jobs()], ["classify-storage-choice"])

        decisions = self.section((self.state_dir / "report.md").read_text(encoding="utf-8"), "Needs your decision")
        for snippet in (
            "docs/todo/storage-undecided.md (Undecided expiry)",
            "`What was intended` is `Undecided`",
            "docs/todo/storage-breaking.md (Breaking expiry)",
            "`Callers could depend on the current behavior` is `Yes`",
            "docs/todo/storage-choice.md (Negative TTL choice)",
            question,
        ):
            self.assertIn(snippet, decisions)

    def test_tracker_auto_selection_and_dry_run_purity(self) -> None:
        self.add_specs_and_todos(["storage"], {"storage-ttl.md": bug_todo()})

        # 1) --dry-run writes zero files even on a read-only parent directory for both auto and todo.
        ro_parent = self.tmp / "ro-parent"
        ro_repo = ro_parent / "checkout"
        ro_parent.mkdir()
        self.git("init", "-q", "-b", "main", ro_repo, cwd=ro_parent)
        if os.geteuid() != 0:
            ro_parent.chmod(0o555)
            self.addCleanup(lambda: ro_parent.chmod(0o755))
        for flag, expected in (
            ("auto", "tracker:   auto (GitHub issues labeled `nightshift`, else docs/todo/*.md)"),
            ("todo", "tracker:   todo (docs/todo/*.md)"),
        ):
            dry = self.run_nightshift("--dry-run", "--tracker", flag, repo=ro_repo, fast_ci=False)
            self.assertIn(expected, dry.stdout)
            self.assertFalse((ro_parent / "checkout.nightshift").exists())

        # 2) --tracker auto with 0 open GitHub issues + docs/todo/*.md selects todo tracker.
        self.github({})
        self.run_nightshift("--tracker", "auto", repo=self.repo)
        self.assertFalse((self.state_dir / "run.lock").exists())
        self.assertIn("Tracker: todo (auto:", (self.state_dir / "report.md").read_text(encoding="utf-8"))
        self.assertEqual([j["job"] for j in self.jobs()], ["classify-storage-ttl", "build-storage-ttl"])

        # 3) --tracker auto with an open `nightshift` GitHub issue selects issues tracker and passes spec areas.
        self.agents_log.unlink()
        self.github({9: issue("Handle empty storage")})
        self.run_nightshift("--tracker", "auto", repo=self.repo)
        self.assertFalse((self.state_dir / "run.lock").exists())
        self.assertIn("Tracker: issues (auto: 1 open `nightshift` issue(s))", (self.state_dir / "report.md").read_text(encoding="utf-8"))
        jobs = self.jobs()
        self.assertEqual([j["job"] for j in jobs], ["classify-9", "build-9"])
        self.assertEqual(jobs[0]["facts"]["spec areas"], "storage")


if __name__ == "__main__":
    unittest.main()
