"""Skills, templates, and both packagings, through the real `shifts-fetch`."""

import json
import re
import unittest

from helpers import ROOT, TempCase, run
from shifts_lib import __version__

FETCH = ROOT / "bin/shifts-fetch"
# Canonical skill name -> the plugin that ships it and its portable skill name.
SKILLS = {
    "init": ("dayshift", "dayshift-init"),
    "plan": ("dayshift", "dayshift-plan"),
    "build": ("dayshift", "dayshift-build"),
    "review": ("dayshift", "dayshift-review"),
    "nightshift": ("nightshift", "nightshift"),
}
PLUGINS = sorted({plugin for plugin, _ in SKILLS.values()})
TEMPLATES = (
    "AGENTS.md",
    "CLAUDE.md",
    "REVIEW.md",
    "SPEC.md",
    "area-spec.md",
    "plan.md",
    "todo.md",
    "untested.md",
)


def split_skill(path):
    """A SKILL.md as `(frontmatter dict, body)`. Values stay raw text."""
    _, header, body = path.read_text(encoding="utf-8").split("---\n", 2)
    return dict(line.split(": ", 1) for line in header.splitlines()), body


def load(path):
    return json.loads((ROOT / path).read_text(encoding="utf-8"))


class Canonical(TempCase):
    def fetch(self, *argv):
        done = run(FETCH, *argv, cwd=self.tmp)
        self.assertEqual((done.returncode, done.stderr), (0, ""))
        return done.stdout

    def test_every_skill_fetches(self):
        self.assertEqual(sorted(p.stem for p in (ROOT / "core/skills").glob("*.md")), sorted(SKILLS))
        for name in SKILLS:
            with self.subTest(name):
                first, rest = self.fetch("skill", name).split("\n", 1)
                self.assertEqual(first, f"<!-- shifts {__version__} core/skills/{name}.md -->")
                self.assertTrue(rest.startswith("# "))

    def test_nightshift_carries_its_tracker_rules(self):
        out = self.fetch("skill", "nightshift")
        self.assertLess(out.index("\n# Nightshift\n"), out.index("\n# Tracker: GitHub Issues\n"))
        for rule in ("Never guess", "Never merge", "`nightshift-pr`", "`comments_left_out`"):
            self.assertIn(rule, out)

    def test_every_template_fetches_verbatim(self):
        self.assertEqual(sorted(p.name for p in (ROOT / "core/templates").iterdir()), sorted(TEMPLATES))
        for name in TEMPLATES:
            source = (ROOT / "core/templates" / name).read_text(encoding="utf-8")
            self.assertEqual(self.fetch("template", name), source)
        self.assertEqual(self.fetch("template", "CLAUDE.md"), "@AGENTS.md\n")

    def test_the_verifier_is_one_command(self):
        agents = self.fetch("template", "AGENTS.md")
        section = agents.split("## Verifier\n")[1].split("\n## ")[0]
        blocks = re.findall(r"```sh\n(.*?)```", section, re.S)
        self.assertEqual([block.count("\n") for block in blocks], [1])
        self.assertNotIn("|", section)
        for path in ("docs/specs/", "docs/plans/", "docs/todo/"):
            self.assertIn(path, agents)

    def test_spec_plan_and_todo_templates_have_required_structure(self):
        spec = self.fetch("template", "SPEC.md")
        for heading in ("## Summary", "## Out of scope", "## Areas"):
            self.assertIn(heading, spec)
        self.assertIn("No spec yet.", spec)

        area = self.fetch("template", "area-spec.md")
        self.assertFalse(area.startswith("---"))
        for heading in ("## Summary", "## Behavior", "## Errors and edge cases", "## Constraints", "## Out of scope"):
            self.assertIn(heading, area)

        plan = self.fetch("template", "plan.md")
        for token in ("title:", "specs: []", "change:", "## Why", "## Spec changes", "## Approach", "## Test plan", "## Open questions"):
            self.assertIn(token, plan)

        todo = self.fetch("template", "todo.md")
        for field in (
            "Where",
            "What the code does",
            "What was intended",
            "Evidence",
            "Callers could depend on the current behavior",
            "Spec statement left out",
        ):
            self.assertIn(field, todo)

        untested = self.fetch("template", "untested.md")
        self.assertRegex(untested, r'(?m)^- ".*"$')

    def test_init_cuts_adoption_branch_lists_specs_and_supports_pr(self):
        init = self.fetch("skill", "init")
        for token in (
            "dayshift/adopt-shifts",
            "specs: [SPEC,",
            "--pr",
            "Adopt shifts",
            "Co-Authored-By",
            "fresh git worktrees",
        ):
            self.assertIn(token, init)
        for skill in ("build", "nightshift"):
            self.assertIn("Co-Authored-By", self.fetch("skill", skill))

    def test_dayshift_skills_cover_specs_plans_and_todos(self):
        init = self.fetch("skill", "init")
        for token in ("Checkpoint 1", "Checkpoint 2", "Checkpoint 3", "docs/specs/SPEC.md", "adopt-shifts.md", "reader"):
            self.assertIn(token, init)
        plan = self.fetch("skill", "plan")
        for token in ("docs/specs/SPEC.md", "docs/plans/", "docs/todo/", "spec-first: true", "Scope owns its own bugs"):
            self.assertIn(token, plan)
        build = self.fetch("skill", "build")
        for token in ("--fast", "docs/plans/", "docs/specs/", "docs/todo/", "Plan commit", "Spec diff commit"):
            self.assertIn(token, build)
        review = self.fetch("skill", "review")
        for token in ("docs/plans/", "docs/specs/", "docs/todo/", "REVIEW.md"):
            self.assertIn(token, review)
        for name in ("init", "plan", "build", "review"):
            lines = (ROOT / "core/skills" / f"{name}.md").read_text(encoding="utf-8").splitlines()
            self.assertLessEqual(len(lines), 250, f"{name}.md has {len(lines)} lines")

    def test_the_contract_a_build_records_is_where_a_review_looks(self):
        build, review = self.fetch("skill", "build"), self.fetch("skill", "review")
        for place in ("`Contract:`", "`## Contract`"):
            self.assertIn(place, build)
            self.assertIn(place, review)
        self.assertIn("`Contract:`", self.fetch("agent", "builder"))

    def test_every_fetch_command_in_a_prompt_works(self):
        """A prompt that names a seat or template we do not ship is broken."""
        found = set()
        for path in (ROOT / "core").rglob("*.md"):
            text = path.read_text(encoding="utf-8")
            found.update(re.findall(r"shifts-fetch (agent|template|skill) ([\w.-]+)", text))
        self.assertIn(("agent", "reviewer"), found)
        for kind, name in sorted(found):
            with self.subTest(kind=kind, name=name):
                self.fetch(kind, name)


class ClaudePlugins(unittest.TestCase):
    def test_manifests(self):
        self.assertEqual(sorted(p.name for p in (ROOT / "plugins").iterdir()), PLUGINS)
        for plugin in PLUGINS:
            manifest = load(f"plugins/{plugin}/.claude-plugin/plugin.json")
            self.assertEqual((manifest["name"], manifest["version"]), (plugin, __version__))
            self.assertEqual(manifest["license"], "MIT")
            self.assertTrue(manifest["description"])

    def test_marketplace_lists_every_plugin(self):
        market = load(".claude-plugin/marketplace.json")
        # README's install commands address plugins as `<plugin>@shifts`.
        self.assertEqual(market["name"], "shifts")
        listed = {entry["name"]: entry["source"] for entry in market["plugins"]}
        self.assertEqual(listed, {plugin: f"./plugins/{plugin}" for plugin in PLUGINS})

    def test_skills_inject_the_canonical_prompt(self):
        shipped = sorted(p.parent.name for p in (ROOT / "plugins").glob("*/skills/*/SKILL.md"))
        self.assertEqual(shipped, sorted(SKILLS))
        for name, (plugin, _) in SKILLS.items():
            with self.subTest(name):
                header, body = split_skill(ROOT / f"plugins/{plugin}/skills/{name}/SKILL.md")
                self.assertEqual(header["name"], name)
                self.assertTrue(header["description"])
                fetch = "${CLAUDE_PLUGIN_ROOT}/bin/shifts-fetch"
                tools = f'Bash("{fetch}" *), Bash({fetch} *), Bash(shifts-fetch *)'
                if name == "nightshift":
                    tools += ", " + tools.replace("shifts-fetch", "nightshift")
                self.assertEqual(header["allowed-tools"], tools)
                self.assertEqual(body.splitlines()[0], f'!`"{fetch}" skill {name}`')
                self.assertIn("$ARGUMENTS", body)


class PortableSkills(unittest.TestCase):
    STANDARD_KEYS = {"name", "description", "license", "compatibility", "metadata"}

    def test_portable_skills(self):
        shipped = sorted(p.parent.name for p in (ROOT / ".agents/skills").glob("*/SKILL.md"))
        self.assertEqual(shipped, sorted(portable for _, portable in SKILLS.values()))
        for name, (_, portable) in SKILLS.items():
            with self.subTest(portable):
                header, body = split_skill(ROOT / f".agents/skills/{portable}/SKILL.md")
                self.assertEqual(header["name"], portable)
                self.assertRegex(portable, r"\A[a-z0-9]+(-[a-z0-9]+)*\Z")
                self.assertTrue(0 < len(header["description"]) <= 1024)
                self.assertLessEqual(set(header), self.STANDARD_KEYS)
                self.assertIn(f"\nshifts-fetch skill {name}\n", body)
                self.assertNotIn("!`", body)
                self.assertNotIn("$ARGUMENTS", body)
                self.assertNotIn("Claude", body)

    def test_both_packagings_describe_a_skill_the_same_way(self):
        for name, (plugin, portable) in SKILLS.items():
            ours, _ = split_skill(ROOT / f"plugins/{plugin}/skills/{name}/SKILL.md")
            theirs, _ = split_skill(ROOT / f".agents/skills/{portable}/SKILL.md")
            self.assertEqual(ours["description"], theirs["description"])


if __name__ == "__main__":
    unittest.main()
