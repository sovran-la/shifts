"""The `shifts-fetch` CLI: subcommands, environment, and refusals."""

import os
import unittest

from helpers import ROOT, TempCase, call, run
from shifts_lib import __version__
from shifts_lib.fetch import FETCH, main

SEAT = "---\ndescription: d\ntools:\n  builtin: [read]\n---\n"


class Fetch(TempCase):
    def fails(self, *argv, code=1):
        got, out, err = call(main, *argv)
        self.assertEqual((got, out), (code, ""), err)
        return err

    def test_agent_prints_the_assembled_body_only(self):
        self.make_repo({"core-a": SEAT + "A\n", "core-b": "---\nextends: core-a\n---\nB\n"})
        self.assertEqual(call(main, "agent", "core-b"), (0, "A\n\nB\n", ""))

    def test_agent_respects_the_overlay(self):
        self.make_repo({"core-a": SEAT + "A\n"})
        self.write("overlay/a.md", "---\nextends: core-a\n---\nmine\n")
        self.assertEqual(call(main, "agent", "a")[1], "A\n")
        os.environ["SHIFTS_OVERLAY_DIR"] = str(self.tmp / "overlay")
        self.assertEqual(call(main, "agent", "a")[1], "A\n\nmine\n")
        self.assertEqual(call(main, "agent", "core-a")[1], "A\n")

    def test_an_overlay_saved_with_a_bom_keeps_its_parent(self):
        self.make_repo({"core-a": SEAT + "A\n"})
        os.environ["SHIFTS_OVERLAY_DIR"] = str(self.tmp / "overlay")
        for prefix in ("\ufeff", "\n"):
            self.write("overlay/a.md", f"{prefix}---\nextends: core-a\n---\nmine\n")
            self.assertEqual(call(main, "agent", "a")[1], "A\n\nmine\n")

    def test_skill_carries_provenance(self):
        self.make_repo(skills={"plan": "# Plan\n\n"})
        header = f"<!-- shifts {__version__} core/skills/plan.md -->\n"
        self.assertEqual(call(main, "skill", "plan"), (0, header + "# Plan\n", ""))

    def test_nightshift_includes_the_tracker(self):
        self.make_repo(skills={"nightshift": "# Night\n"})
        self.assertIn("github-issues.md", self.fails("skill", "nightshift"))
        self.write("kit/trackers/github-issues.md", "# Tracker\n")
        self.assertIn("todo-dir.md", self.fails("skill", "nightshift"))
        self.write("kit/trackers/todo-dir.md", "# Todo Tracker\n")
        out = call(main, "skill", "nightshift")[1]
        self.assertTrue(out.endswith("-->\n# Night\n\n# Tracker\n\n# Todo Tracker\n"), out)

    def test_template_is_printed_verbatim(self):
        self.make_repo()
        for name in ("AGENTS.md", "SPEC.md", "area-spec.md", "plan.md", "todo.md", "untested.md"):
            with self.subTest(name=name):
                self.write(f"kit/core/templates/{name}", f"\n# {name}\n\n")
                self.assertEqual(call(main, "template", name), (0, f"\n# {name}\n\n", ""))

    def test_unlisted_template_in_directory_is_refused(self):
        self.make_repo()
        self.write("kit/core/templates/AGENTS.md", "# A\n")
        self.write("kit/core/templates/extra.md", "secret\n")
        err = self.fails("template", "extra.md")
        self.assertIn("unknown template `extra.md` - available: AGENTS.md", err)
        self.assertNotIn("extra.md\n", err)

    def test_unsafe_names_are_refused(self):
        self.make_repo({"core-a": SEAT}, {"plan": "p"})
        self.write("kit/core/secret.md", "secret")
        for kind in ("skill", "agent", "template"):
            for name in ("..", "../secret", "../secret.md", "/etc/passwd", "a/b", ".env", ""):
                with self.subTest(kind=kind, name=name):
                    self.assertIn("invalid name", self.fails(kind, name))

    def test_unknown_names_list_what_exists(self):
        self.make_repo({"core-a": SEAT}, {"plan": "p", "build": "b"})
        self.assertIn("unknown skill `nope` - available: build, plan", self.fails("skill", "nope"))
        self.assertIn("unknown agent `nope` - available: core-a", self.fails("agent", "nope"))
        self.assertIn("unknown template `nope` - available: none", self.fails("template", "nope"))

    def test_bad_environment_fails_closed(self):
        os.environ["SHIFTS_REPO"] = str(self.tmp)
        self.assertIn("not a shifts repo", self.fails("skill", "plan"))
        self.make_repo({"core-a": SEAT})
        os.environ["SHIFTS_OVERLAY_DIR"] = str(self.tmp / "gone")
        self.assertIn("agent directory not found", self.fails("agent", "core-a"))

    def test_agent_rejects_bad_tool_names_with_line_numbers(self):
        self.make_repo(
            {
                "core-a": "---\ndescription: d\ntools:\n  builtin: [read, reed]\n---\nA\n",
                "core-b": "---\ndescription: d\ntools:\n  mcp: [bad]\n---\nB\n",
            }
        )
        self.assertIn("core-a.md: line 4: unknown builtin tool `reed`", self.fails("agent", "core-a"))
        self.assertIn("core-b.md: line 4: malformed mcp tool `bad`", self.fails("agent", "core-b"))

    def test_empty_environment_means_unset(self):
        os.environ["SHIFTS_REPO"] = os.environ["SHIFTS_OVERLAY_DIR"] = ""
        self.assertEqual(call(main, "agent", "core-default")[0], 0)

    def test_usage_errors(self):
        for argv in (
            [],
            ["agent"],
            ["bogus", "x"],
            ["--emit", "claude"],
            ["--out", "x"],
            ["--emit", "other", "--out", "x"],
            ["--out", "x", "agent", "core-default"],
            ["--emit", "claude", "--out", "x", "agent", "core-default"],
        ):
            with self.subTest(argv):
                self.assertIn("usage:", self.fails(*argv, code=2))


class Localize(TempCase):
    def test_commands_name_this_copy_unless_path_finds_it(self):
        self.make_repo(
            {"core-a": SEAT + "Run `shifts-fetch agent a`.\n"}, {"plan": "shifts-fetch template T, or shifts-fetch.\n"}
        )
        ours, other = self.tmp / "ours", self.write("other/shifts-fetch", "#!/bin/sh\n").parent
        ours.mkdir()
        (ours / "shifts-fetch").symlink_to(ROOT / "bin/shifts-fetch")
        (other / "shifts-fetch").chmod(0o755)
        for path, command in ((ours, "shifts-fetch"), (other, FETCH), (self.tmp, FETCH)):
            with self.subTest(path.name):
                os.environ["PATH"] = str(path)
                self.assertEqual(call(main, "agent", "a")[1], f"Run `{command} agent a`.\n")
                body = call(main, "skill", "plan")[1].split("\n", 1)[1]
                self.assertEqual(body, f"{command} template T, or shifts-fetch.\n")


class EntryPoint(TempCase):
    def test_runs_from_anywhere_through_a_symlink(self):
        link = self.tmp / "shifts-fetch"
        link.symlink_to(ROOT / "bin/shifts-fetch")
        done = run(link, "agent", "core-reader", cwd=self.tmp)
        self.assertEqual((done.returncode, done.stderr), (0, ""))
        self.assertIn("# Reader", done.stdout)

    def test_failure_is_one_clear_line(self):
        done = run(ROOT / "bin/shifts-fetch", "skill", "../../etc/passwd", cwd=self.tmp)
        self.assertEqual((done.returncode, done.stdout), (1, ""))
        self.assertRegex(done.stderr, r"\Ashifts-fetch: invalid name .*\n\Z")


if __name__ == "__main__":
    unittest.main()
