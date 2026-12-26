"""`shifts-fetch --emit claude`: rendered subagents and refusals to write."""

import os
import unittest

from helpers import TempCase, call
from shifts_lib.fetch import main


def seat(extra="", tools="[read]", body="body"):
    return f"---\ndescription: d\ntools:\n  builtin: {tools}\n{extra}---\n{body}\n"


class Emit(TempCase):
    def setUp(self):
        super().setUp()
        self.out = self.tmp / "out/agents"

    def overlay(self, **files):
        for name, text in files.items():
            self.write(f"overlay/{name.replace('_', '-')}.md", text)
        os.environ["SHIFTS_OVERLAY_DIR"] = str(self.tmp / "overlay")

    def emit(self):
        code, out, err = call(main, "--emit", "claude", "--out", self.out)
        self.assertEqual(code, 0, err)
        names = sorted(path.name for path in self.out.iterdir())
        self.assertEqual(sorted(out.split()), [str(self.out / name) for name in names])
        return names

    def refuses(self, message):
        """The emit fails, and leaves no new file behind."""
        before = sorted(self.out.glob("*")) if self.out.exists() else []
        code, out, err = call(main, "--emit", "claude", "--out", self.out)
        self.assertEqual((code, out), (1, ""))
        self.assertIn(message, err)
        self.assertEqual(sorted(self.out.glob("*")) if self.out.exists() else [], before)

    def header(self, name):
        text = (self.out / f"{name}.md").read_text(encoding="utf-8")
        _, header, body = text.split("---\n", 2)
        return dict(line.split(": ", 1) for line in header.splitlines()), body

    def test_core_seats(self):
        self.assertEqual(self.emit(), ["builder.md", "reader.md", "reviewer-deep.md", "reviewer.md"])
        builder, body = self.header("builder")
        self.assertEqual(builder["name"], "builder")
        self.assertEqual(builder["tools"], "Read, Write, Edit, Bash, Grep, Glob, Agent, SendMessage")
        self.assertNotIn("model", builder)
        self.assertLess(body.index("# Working Unattended"), body.index("# Writing Code"))
        self.assertLess(body.index("# Writing Code"), body.index("# Builder"))
        for name in ("reviewer", "reviewer-deep"):
            header, _ = self.header(name)
            self.assertEqual((header["model"], header["tools"]), ('"opus"', "Read, Bash, Grep, Glob"))

    def test_rendered_file_exactly(self):
        self.make_repo(
            {
                "core-default": seat(body="base"),
                "core-x": '---\nextends: core-default\ndescription: say "hi": now\nmodel: opus\n'
                "tools:\n  builtin: [agent]\n  mcp: [mem.find, fs.*]\n"
                "disallowed:\n  mcp: [fs.rm]\n---\nleaf\n",
            }
        )
        self.assertEqual(self.emit(), ["x.md"])
        text = (self.out / "x.md").read_text(encoding="utf-8")
        self.assertRegex(text, r"\n<!-- shifts \S+ core-default \+ core-x -->\n")
        self.assertEqual(
            [line for line in text.splitlines() if "<!--" not in line],
            [
                "---",
                "name: x",
                'description: "say \\"hi\\": now"',
                "tools: Agent, SendMessage, mcp__mem__find, mcp__fs__*",
                "disallowedTools: mcp__fs__rm",
                'model: "opus"',
                "---",
                "",
                "base",
                "",
                "leaf",
            ],
        )

    def test_overlay_leaves_replace_and_add(self):
        self.overlay(
            builder="---\nextends: core-builder\nmodel: sonnet\n---\nMy rules.\n",
            default="---\nextends: core-default\n---\nMine.\n",
            docs=seat(),
        )
        names = self.emit()
        self.assertEqual(
            names, ["builder.md", "default.md", "docs.md", "reader.md", "reviewer-deep.md", "reviewer.md"]
        )
        header, body = self.header("builder")
        self.assertEqual((header["name"], header["model"]), ("builder", '"sonnet"'))
        self.assertTrue(body.endswith("My rules.\n"))

    def test_overriding_a_base_seat_does_not_emit_it(self):
        self.overlay(core_default=seat(body="Replaced base."))
        self.assertNotIn("default.md", self.emit())
        self.assertIn("Replaced base.", self.header("builder")[1])

    def test_declared_name_is_used(self):
        self.overlay(docs=seat("name: scribe\n"))
        self.emit()
        self.assertEqual(self.header("docs")[0]["name"], "scribe")

    def test_other_runtimes_are_skipped_out_loud(self):
        self.overlay(docs=seat("runtime: codex\n"))
        code, out, err = call(main, "--emit", "claude", "--out", self.out)
        self.assertEqual(code, 0)
        self.assertNotIn("docs", out)
        self.assertIn("skipped docs: runtime is codex", err)

    def test_reruns_update_generated_files_only(self):
        self.emit()
        (self.out / "reader.md").write_text("<!-- shifts old -->", encoding="utf-8")
        self.emit()
        self.assertIn("# Reader", (self.out / "reader.md").read_text(encoding="utf-8"))
        (self.out / "reviewer.md").write_text("hand written", encoding="utf-8")
        (self.out / "builder.md").unlink()
        self.refuses("refusing to overwrite")
        self.assertEqual((self.out / "reviewer.md").read_text(encoding="utf-8"), "hand written")

    def test_never_writes_through_a_symlink(self):
        self.out.mkdir(parents=True)
        generated = self.write("elsewhere/live.md", "<!-- shifts old -->")
        for target in (self.tmp / "elsewhere/dangling.md", generated):
            with self.subTest(target.name):
                link = self.out / "reviewer.md"
                link.symlink_to(target)
                self.refuses("symbolic link")
                self.assertEqual(sorted(p.name for p in generated.parent.iterdir()), ["live.md"])
                self.assertEqual(generated.read_text(encoding="utf-8"), "<!-- shifts old -->")
                link.unlink()

    def test_reviewer_overlay_with_a_name_still_emits(self):
        self.overlay(reviewer="---\nextends: core-reviewer\nname: house\n---\nHouse rule.\n")
        self.emit()
        self.assertEqual(self.header("reviewer")[0]["name"], "house")
        deep, body = self.header("reviewer-deep")
        self.assertEqual(deep["name"], "reviewer-deep")
        self.assertIn("House rule.", body)

    def test_unrenderable_seats_write_nothing(self):
        cases = {
            "declares no `description`": "---\ntools:\n  builtin: [read]\n---\n",
            "declares no `tools`": "---\ndescription: d\n---\n",
            "agent `docs` declares no `tools`": "---\ndescription: d\ntools:\n---\n",
            "docs.md: line 4: unknown builtin tool `reed`": seat(tools="[reed]"),
            "needs a lowercase-hyphen name": seat("name: Ada L\n"),
            "both declare the name `builder`": seat("name: builder\n"),
            "unknown key `modle`": seat("modle: x\n"),
        }
        for message, text in cases.items():
            with self.subTest(message):
                self.overlay(docs=text)
                self.refuses(message)

    def test_unwritable_target(self):
        self.write("out/agents", "a file")
        code, _, err = call(main, "--emit", "claude", "--out", self.out)
        self.assertEqual(code, 1)
        self.assertIn("cannot write to", err)


if __name__ == "__main__":
    unittest.main()
