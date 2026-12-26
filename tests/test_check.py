"""`install.sh --check` / `scripts/check.sh`, run against copies of the checkout."""

import os
import shutil
import unittest

from helpers import ROOT, TempCase, run


def snapshot(directory):
    """Every path under `directory` with what it holds."""
    result = {}
    for path in sorted(directory.rglob("*")):
        if path.is_symlink():
            result[path] = ("link", os.readlink(path))
        elif path.is_file():
            result[path] = ("file", path.read_bytes(), path.stat().st_mtime_ns)
        else:
            result[path] = ("dir",)
    return result


class Check(TempCase):
    def setUp(self):
        super().setUp()
        self.env = dict(os.environ)

    def copy_kit(self):
        kit = self.tmp / "kit"
        shutil.copytree(ROOT, kit, ignore=shutil.ignore_patterns(".git", "__pycache__"))
        return kit

    def check(self, kit):
        return run(kit / "install.sh", "--check", cwd=self.tmp, env=self.env)

    def test_passes_and_changes_nothing(self):
        kit = self.copy_kit()
        before = snapshot(kit)
        # A caller's own overrides must not decide whether the checkout is sound.
        self.env.update(SHIFTS_REPO="/nowhere", SHIFTS_OVERLAY_DIR="/nowhere")
        done = self.check(kit)
        self.assertEqual((done.returncode, done.stderr), (0, ""))
        self.assertIn("ok: this checkout is complete", done.stdout)
        self.assertEqual(snapshot(kit), before)

    def test_finds_damage(self):
        def drop(path):
            return lambda kit: (kit / path).unlink()

        def strip_description(kit):
            path = kit / "core/agents/core-reviewer.md"
            text = "\n".join(line for line in path.read_text().splitlines() if not line.startswith("description:"))
            path.write_text(text + "\n")

        def break_tool(kit):
            path = kit / "core/agents/core-reviewer.md"
            path.write_text(path.read_text().replace("glob]", "bogus_tool]"))

        cases = {
            "skill plan does not fetch": drop("core/skills/plan.md"),
            "skill nightshift does not fetch": drop("trackers/github-issues.md"),
            "agent core-builder does not resolve": drop("core/agents/core-coding.md"),
            "claude subagents do not emit": strip_description,
            "unknown builtin tool `bogus_tool`": break_tool,
            "template REVIEW.md does not fetch": drop("core/templates/REVIEW.md"),
            "bin/nightshift is missing or not executable": lambda kit: (kit / "bin/nightshift").chmod(0o644),
            "bin/nightshift does not run": drop("shifts_lib/nightshift_cli.py"),
            "plugins/dayshift/skills/init/SKILL.md is missing": drop("plugins/dayshift/skills/init/SKILL.md"),
            ".agents/skills/dayshift-build/SKILL.md is missing": drop(".agents/skills/dayshift-build/SKILL.md"),
            "copies are out of date": drop("plugins/dayshift/core/agents/core-reader.md"),
            "plugin nightshift does not fetch nightshift": drop("plugins/nightshift/shifts_lib/resolve.py"),
            "marketplace.json is missing or not valid JSON": lambda kit: (
                kit / ".claude-plugin/marketplace.json"
            ).write_text("{"),
        }
        for message, damage in cases.items():
            with self.subTest(message):
                kit = self.copy_kit()
                damage(kit)
                done = self.check(kit)
                self.assertEqual(done.returncode, 1, done.stdout)
                self.assertIn(message, done.stderr)
                shutil.rmtree(kit)


if __name__ == "__main__":
    unittest.main()
