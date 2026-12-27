"""Unit tests for `docs/todo/` parsing, spec-area matching, open-PR dedup, and CLI flags."""

import unittest

from helpers import TempCase, call
from nightshift_case import NightshiftCase
from shifts_lib import nightshift_cli as cli
from shifts_lib import nightshift_model as model
from shifts_lib import nightshift_todo as todo


def bug_md(
    title="Fix TTL expiry",
    intended="Expire keys after ttl seconds.",
    callers="No",
    where="src/storage.py:12",
):
    return (
        f"# {title}\n\n"
        f"- **Where:** `{where}`\n"
        f"- **What the code does:** Never expires keys.\n"
        f"- **What was intended:** {intended}\n"
        f"- **Evidence:** Test expects expiry.\n"
        f"- **Callers could depend on the current behavior:** {callers}\n"
        f"- **Spec statement left out:** Keys expire after ttl seconds.\n"
    )


class SpecAreasAndMatching(TempCase):
    def test_discover_areas_excludes_spec_index(self):
        self.assertEqual(todo.discover_areas(self.tmp), [])
        self.write("docs/specs/SPEC.md", "# Project\n")
        self.write("docs/specs/storage.md", "# Storage\n")
        self.write("docs/specs/api-v2.md", "# API v2\n")
        self.write("docs/specs/api.md", "# API\n")
        self.write("docs/specs/notes.txt", "ignore\n")
        self.assertEqual(todo.discover_areas(self.tmp), ["api", "api-v2", "storage"])

    def test_match_area_uses_longest_prefix_and_untested_stem(self):
        areas = ["api", "api-v2", "storage"]
        cases = {
            "api-v2-rate-limit.md": "api-v2",
            "api-rate-limit.md": "api",
            "storage-ttl.md": "storage",
            "api-v2-untested.md": "api-v2",
            "api-untested.md": "api",
            "unknown-untested.md": model.NO_AREA_SPEC,
            "api-.md": model.NO_AREA_SPEC,
            "other-bug.md": model.NO_AREA_SPEC,
            "readme.txt": model.NO_AREA_SPEC,
        }
        for filename, expected in cases.items():
            with self.subTest(filename):
                self.assertEqual(todo.match_area(filename, areas), expected)
        self.assertEqual(todo.match_area("storage-ttl.md", []), model.NO_AREA_SPEC)

    def test_normalize_area_and_batch_serialization_for_spec_areas(self):
        self.write("src/auth/login.py", "")
        areas = ("api", "api-v2", "storage")
        self.assertEqual(model.normalize_area("storage", self.tmp, areas), "storage")
        self.assertEqual(model.normalize_area("docs/specs/api-v2.md", self.tmp, areas), "api-v2")
        self.assertEqual(model.normalize_area("no-area-spec", self.tmp, areas), model.NO_AREA_SPEC)
        self.assertEqual(model.normalize_area("src/auth", self.tmp, areas), "src/auth")
        self.assertEqual(model.normalize_area("unknown", self.tmp, areas), ".")

        units = [
            model.Unit(1, "s1", area="storage"),
            model.Unit(2, "s2", area="storage"),
            model.Unit(3, "a1", area="api"),
            model.Unit(4, "a2", area="api-v2"),
            model.Unit(5, "u1", area=model.NO_AREA_SPEC),
            model.Unit(6, "u2", area=model.NO_AREA_SPEC),
        ]
        grouped = [[u.number for u in batch] for batch in model.batches(units, 3)]
        self.assertEqual(grouped, [[1, 3, 4], [2, 5], [6]])
        self.assertTrue(model.overlaps("storage", "storage"))
        self.assertFalse(model.overlaps("api", "api-v2"))
        self.assertTrue(model.overlaps(model.NO_AREA_SPEC, model.NO_AREA_SPEC))
        self.assertFalse(model.overlaps(model.NO_AREA_SPEC, "storage"))


class ParsingAndUnattendedTest(TempCase):
    def test_bug_todo_unattended_checks(self):
        clear = todo.parse_bug_fields(bug_md())
        self.assertIsNone(todo.check_bug_todo_unattended(clear, "docs/todo/storage-ttl.md"))

        for label, kwargs, needle in (
            ("undecided", {"intended": "Undecided"}, "What was intended"),
            ("backticked undecided", {"intended": "`Undecided`"}, "What was intended"),
            ("empty intended", {"intended": ""}, "missing"),
            ("placeholder intended", {"intended": "<Intended behavior>"}, "What was intended"),
            ("callers yes", {"callers": "Yes"}, "Callers could depend"),
            ("callers unknown", {"callers": "Unknown"}, "Callers could depend"),
            ("callers empty", {"callers": ""}, "missing"),
        ):
            with self.subTest(label):
                fields = todo.parse_bug_fields(bug_md(**kwargs))
                reason = todo.check_bug_todo_unattended(fields, "docs/todo/storage-ttl.md")
                self.assertIsNotNone(reason)
                self.assertIn(needle, reason)

        # HTML comments are ignored and backticked `No` / `No (internal)` are accepted.
        text = "<!--\n- **What was intended:** Undecided\n-->\n" + bug_md(callers="`No` (internal only)")
        self.assertIsNone(todo.check_bug_todo_unattended(todo.parse_bug_fields(text), "docs/todo/storage-ttl.md"))

    def test_parse_untested_items_ignores_comments_and_other_bullets(self):
        text = (
            "# Untested: API\n\n"
            '<!-- - "commented out" -->\n\n'
            '- "Returns 404 when the item is missing."\n'
            '- "Retries idempotent reads up to 3 times."\n'
            "- Not a quoted statement\n"
        )
        self.assertEqual(
            todo.parse_untested_items(text),
            ["Returns 404 when the item is missing.", "Retries idempotent reads up to 3 times."],
        )


class OpenPRDedup(TempCase):
    def test_bug_todo_covering_pr_detection(self):
        rel = "docs/todo/storage-ttl.md"
        # An open PR that only added the todo file does NOT cover fixing it.
        added = {"url": "u0", "title": "Add todo", "headRefName": "feat", "body": "",
                 "files": [{"path": rel, "additions": 10, "deletions": 0}]}
        # Prefix collision and incidental prose mentions must NOT match.
        other = {"url": "u1", "title": "Nightshift: Fix", "headRefName": "nightshift/x",
                 "body": "Resolves docs/todo/storage-ttl-2.md", "files": []}
        prose = {"url": "u1b", "title": "Nightshift: Untested", "headRefName": "nightshift/y",
                 "body": f"Resolves docs/todo/storage-untested.md\n\nLeft `{rel}` untouched.", "files": []}
        self.assertIsNone(todo.find_covering_pr([added, other, prose], rel))

        for name, pr in (
            ("gh files deleted (0 adds, >0 dels)", {"url": "u2", "title": "Fix", "headRefName": "fix", "body": "",
             "files": [{"path": rel, "additions": 0, "deletions": 8}]}),
            ("files status removed", {"url": "u3", "title": "Fix", "headRefName": "fix", "body": "",
             "files": [{"path": rel, "status": "removed"}]}),
            ("files changeType DELETED", {"url": "u4", "title": "Fix", "headRefName": "fix", "body": "",
             "files": [{"path": rel, "changeType": "DELETED"}]}),
            ("explicit Resolves in body", {"url": "u5", "title": "Fix", "headRefName": "fix",
             "body": f"Resolves {rel}\n", "files": []}),
            ("Nightshift PR naming todo in title", {"url": "u6", "title": f"Nightshift: {rel}", "headRefName": "b",
             "body": "", "files": []}),
        ):
            with self.subTest(name):
                self.assertEqual(todo.find_covering_pr([added, other, prose, pr], rel), pr)

    def test_load_queue_skips_covered_untested_items_and_files(self):
        self.write("docs/specs/api.md", "# API\n")
        self.write("docs/specs/storage.md", "# Storage\n")
        self.write("docs/todo/storage-ttl.md", bug_md())
        self.write(
            "docs/todo/api-untested.md",
            '# Untested: API\n\n- "Stmt A."\n- "Stmt B."\n',
        )
        prs = [
            {"url": "https://github.com/octo/repo/pull/10", "title": "Nightshift: TTL", "headRefName": "nightshift/1",
             "body": "Resolves docs/todo/storage-ttl.md\n", "files": []},
            {"url": "https://github.com/octo/repo/pull/11", "title": "Nightshift: API", "headRefName": "nightshift/2",
             "body": 'Updates docs/todo/api-untested.md\n\n- Covers: "Stmt A."\n', "files": []},
        ]
        units = todo.load_queue(self.tmp, ["api", "storage"], prs)
        by_path = {unit.todo_path: unit for unit in units}
        self.assertEqual(by_path["docs/todo/storage-ttl.md"].status, model.SKIPPED)
        self.assertIn("pull/10", by_path["docs/todo/storage-ttl.md"].detail)
        api_unit = by_path["docs/todo/api-untested.md"]
        self.assertEqual(api_unit.status, model.QUEUED)
        self.assertEqual(api_unit.statements, ["Stmt B."])
        self.assertTrue(any("skipped 1 statement(s)" in note for note in api_unit.notes))

        # When both statements are covered, the entire untested file is skipped.
        prs.append({"url": "https://github.com/octo/repo/pull/12", "title": "Tests", "headRefName": "t",
                    "body": '- Covers: "Stmt B."\n', "files": []})
        units2 = todo.load_queue(self.tmp, ["api", "storage"], prs)
        api_unit2 = next(u for u in units2 if u.todo_path == "docs/todo/api-untested.md")
        self.assertEqual(api_unit2.status, model.SKIPPED)
        self.assertIn("pull/11", api_unit2.detail)
        self.assertIn("pull/12", api_unit2.detail)

    def test_partial_untested_pr_file_edits_do_not_skip_whole_file(self):
        self.write("docs/specs/api.md", "# API\n")
        self.write("docs/todo/api-untested.md", '# Untested: API\n\n- "Stmt A."\n- "Stmt B."\n')
        for label, files in (
            ("gh deletions-only without changeType", [{"path": "docs/todo/api-untested.md", "additions": 0, "deletions": 1}]),
            ("explicit MODIFIED changeType", [{"path": "docs/todo/api-untested.md", "additions": 0, "deletions": 1, "changeType": "MODIFIED"}]),
            ("bare path string", ["docs/todo/api-untested.md"]),
        ):
            with self.subTest(label):
                prs = [{"url": "https://github.com/octo/repo/pull/20", "title": "Nightshift: API",
                        "headRefName": "nightshift/api", "body": 'Updates docs/todo/api-untested.md\n\n- Covers: "Stmt A."\n',
                        "files": files}]
                (unit,) = todo.load_queue(self.tmp, ["api"], prs)
                self.assertEqual(unit.status, model.QUEUED)
                self.assertEqual(unit.statements, ["Stmt B."])

        # Explicit DELETED changeType DOES skip the whole -untested.md unit.
        deleted_pr = [{"url": "https://github.com/octo/repo/pull/21", "title": "Done", "headRefName": "done",
                       "body": "", "files": [{"path": "docs/todo/api-untested.md", "changeType": "DELETED"}]}]
        (unit,) = todo.load_queue(self.tmp, ["api"], deleted_pr)
        self.assertEqual(unit.status, model.SKIPPED)
        self.assertIn("pull/21", unit.detail)


class TrackerCLI(NightshiftCase):
    def test_dry_run_shows_tracker_and_writes_nothing(self):
        self.github({})
        before = {path: path.lstat().st_mtime_ns for path in self.tmp.rglob("*")}
        for flag, expected in (
            ([], "tracker:   auto (GitHub issues labeled `nightshift`, else docs/todo/*.md)"),
            (["--tracker", "issues"], "tracker:   issues (GitHub issues labeled `nightshift`)"),
            (["--tracker", "todo"], "tracker:   todo (docs/todo/*.md)"),
        ):
            with self.subTest(flag):
                code, out, err = call(cli.main, "--dry-run", "--repo", self.repo, *flag)
                self.assertEqual((code, err), (0, ""))
                self.assertIn(expected, out)
        self.assertEqual({path: path.lstat().st_mtime_ns for path in self.tmp.rglob("*")}, before)
        self.assertFalse(self.state_dir.exists())
        self.assertEqual((self.now["calls"], self.jobs()), ([], []))

    def test_invalid_tracker_rejected(self):
        code, out, err = call(cli.main, "--repo", self.repo, "--tracker", "jira")
        self.assertEqual((code, out), (2, ""))
        self.assertIn("invalid choice: 'jira'", err)


if __name__ == "__main__":
    unittest.main()
