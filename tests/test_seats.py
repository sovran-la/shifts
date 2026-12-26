"""Contracts the shipped agent seats have to keep."""

import unittest

import helpers  # noqa: F401  (puts the repo on sys.path)
from helpers import ROOT
from shifts_lib.resolve import SeatStore

AGENTS = ROOT / "core/agents"
READ_ONLY = ["read", "bash", "grep", "glob"]


class Seats(unittest.TestCase):
    def setUp(self):
        self.store = SeatStore(AGENTS)

    def test_expected_seats_and_chains(self):
        chains = {
            "core-default": ["core-default"],
            "core-coding": ["core-default", "core-coding"],
            "core-builder": ["core-default", "core-coding", "core-builder"],
            "core-reviewer": ["core-reviewer"],
            "core-reviewer-deep": ["core-reviewer", "core-reviewer-deep"],
            "core-reader": ["core-default", "core-reader"],
        }
        self.assertEqual(self.store.names(), sorted(chains))
        for name, chain in chains.items():
            self.assertEqual(self.store.resolve(name).chain, chain)

    def test_tools(self):
        for name in ("core-reviewer", "core-reviewer-deep", "core-reader"):
            self.assertEqual(self.store.resolve(name).keys["tools"]["builtin"], READ_ONLY)
        self.assertIn("agent", self.store.resolve("core-builder").keys["tools"]["builtin"])
        self.assertNotIn("agent", self.store.resolve("core-coding").keys["tools"]["builtin"])

    def test_fast_reviewer_stays_lean(self):
        text = (AGENTS / "core-reviewer.md").read_text(encoding="utf-8")
        self.assertLessEqual(len(text.splitlines()), 80)
        self.assertEqual(self.store.resolve("core-reviewer").keys["model"], "opus")
        self.assertNotIn("docs/reviews", text)
        for needed in ("Verdict: pass | needs-fixes", "**Trigger:**", "**Path:**", "**Consequence:**"):
            self.assertIn(needed, text)

    def test_deep_reviewer_does_not_contradict_parent(self):
        fast = (AGENTS / "core-reviewer.md").read_text(encoding="utf-8")
        self.assertNotIn("You never edit files,", fast)
        self.assertNotIn("Do not write a report file.", fast)
        deep = self.store.resolve("core-reviewer-deep").body
        self.assertIn("Never edit the reviewed tree", deep)
        self.assertIn("Where this pass extends the fast pass", deep)
        self.assertIn("`$probe` worktree", deep)

    def test_builder_and_reviewer_reference_living_specs_and_todos(self):
        builder = self.store.resolve("core-builder").body
        reviewer = self.store.resolve("core-reviewer").body
        for text in (builder, reviewer):
            for marker in ("docs/plans/", "docs/specs/", "docs/todo/"):
                self.assertIn(marker, text)


if __name__ == "__main__":
    unittest.main()
