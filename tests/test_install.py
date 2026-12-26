"""`install.sh`, run for real against temp homes and repos."""

import os
import shutil
import unittest

from helpers import ROOT, TempCase, run

SKILLS = ["dayshift-build", "dayshift-init", "dayshift-plan", "dayshift-review", "nightshift"]
COMMANDS = ["nightshift", "shifts-fetch"]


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


class InstallCase(TempCase):
    def setUp(self):
        super().setUp()
        self.home = self.tmp / "home dir"
        self.home.mkdir()
        self.env = {**os.environ, "HOME": str(self.home)}

    def install(self, *args, root=ROOT):
        return run(root / "install.sh", *args, cwd=self.tmp, env=self.env)

    def succeeds(self, *args, root=ROOT):
        done = self.install(*args, root=root)
        self.assertEqual((done.returncode, done.stderr), (0, ""))
        return done.stdout

    def refuses(self, message, *args, code=1, root=ROOT):
        done = self.install(*args, root=root)
        self.assertEqual(done.returncode, code, done.stdout)
        self.assertIn(message, done.stderr)

    def assert_skills_in(self, directory):
        self.assertEqual(sorted(p.name for p in directory.iterdir()), SKILLS)
        for name in SKILLS:
            source = ROOT / ".agents/skills" / name / "SKILL.md"
            self.assertEqual((directory / name / "SKILL.md").read_bytes(), source.read_bytes())

    def copy_kit(self):
        kit = self.tmp / "kit"
        ignore = shutil.ignore_patterns(".git", "__pycache__")
        shutil.copytree(ROOT, kit, ignore=ignore)
        return kit


class Global(InstallCase):
    def test_installs_skills_and_working_commands(self):
        out = self.succeeds("--global")
        self.assert_skills_in(self.home / ".agents/skills")
        self.assertIn("to your PATH", out)
        for name in COMMANDS:
            link = self.home / ".local/bin" / name
            self.assertEqual(os.readlink(link), str(ROOT / "bin" / name))
            self.assertEqual(run(link, "--version", cwd=self.tmp).returncode, 0)

    def test_rerun_changes_nothing(self):
        self.succeeds("--global")
        before = snapshot(self.home)
        self.env["PATH"] = f"{self.home}/.local/bin:{self.env['PATH']}"
        out = self.succeeds("--global")
        self.assertEqual(snapshot(self.home), before)
        self.assertEqual({line.split()[0] for line in out.splitlines()}, {"unchanged"})

    def test_updates_an_older_install(self):
        self.succeeds("--global", root=self.copy_kit())
        skill = self.home / ".agents/skills/dayshift-plan/SKILL.md"
        skill.write_text("old\n\nshifts-fetch skill plan\n")
        (self.home / ".local/bin/nightshift").unlink()
        (self.home / ".local/bin/nightshift").symlink_to(self.tmp / "deleted/bin/nightshift")
        self.succeeds("--global")
        self.assert_skills_in(self.home / ".agents/skills")
        for name in COMMANDS:
            self.assertEqual(os.readlink(self.home / ".local/bin" / name), str(ROOT / "bin" / name))

    def test_refuses_files_it_did_not_install(self):
        other = self.write("elsewhere/nightshift", "#!/bin/sh\n")
        cases = {
            ".agents/skills/nightshift/SKILL.md": "file",
            ".agents/skills/dayshift-init/SKILL.md": "link",
            ".local/bin/nightshift": "file",
            ".local/bin/shifts-fetch": "link",
        }
        for name, kind in cases.items():
            with self.subTest(name):
                path = self.home / name
                path.parent.mkdir(parents=True)
                path.write_text("mine") if kind == "file" else path.symlink_to(other)
                before = snapshot(self.home)
                self.refuses(f"refusing to replace {path}", "--global")
                self.assertEqual(snapshot(self.home), before)
                shutil.rmtree(self.home)
                self.home.mkdir()

    def test_needs_a_home(self):
        self.env["HOME"] = ""
        self.refuses("HOME is not set", "--global")


class Repo(InstallCase):
    def setUp(self):
        super().setUp()
        self.repo = self.tmp / "a repo"
        self.assertEqual(run("git", "init", "-q", self.repo).returncode, 0)

    def test_installs_skills_only_and_reruns_cleanly(self):
        self.write("a repo/.agents/skills/mine/SKILL.md", "mine")
        self.succeeds("--repo", self.repo)
        skills = self.repo / ".agents/skills"
        self.assertEqual((skills / "mine/SKILL.md").read_text(), "mine")
        shutil.rmtree(skills / "mine")
        self.assert_skills_in(skills)
        self.assertEqual(list(self.home.iterdir()), [])
        before = snapshot(skills)
        self.assertNotIn("installed", self.succeeds("--repo", "a repo"))
        self.assertEqual(snapshot(skills), before)

    def test_says_when_shifts_fetch_is_not_on_path(self):
        note = "need shifts-fetch on PATH"
        tools = self.tmp / "tools"
        tools.mkdir()
        for name in ("dirname", "basename", "git", "cmp", "mkdir", "cp", "grep", "sh"):
            (tools / name).symlink_to(shutil.which(name))
        self.env["PATH"] = str(tools)
        self.assertIn(note, self.succeeds("--repo", self.repo))
        (tools / "shifts-fetch").symlink_to(ROOT / "bin/shifts-fetch")
        self.assertNotIn(note, self.succeeds("--repo", self.repo))

    def test_refusals(self):
        self.refuses("not a directory", "--repo", self.tmp / "gone")
        self.refuses("not a git repo", "--repo", self.home)
        self.write("a repo/.agents/skills/nightshift/SKILL.md", "mine")
        self.refuses("refusing to replace", "--repo", self.repo)
        self.assertFalse((self.repo / ".agents/skills/dayshift-init").exists())


class Check(InstallCase):
    def test_passes_and_changes_nothing(self):
        kit = self.copy_kit()
        before = snapshot(kit)
        # A caller's own overrides must not decide whether the checkout is sound.
        self.env.update(SHIFTS_REPO="/nowhere", SHIFTS_OVERLAY_DIR="/nowhere")
        self.assertIn("ok: this checkout is complete", self.succeeds("--check", root=kit))
        self.assertEqual(snapshot(kit), before)

    def test_finds_damage(self):
        def drop(path):
            return lambda kit: (kit / path).unlink()

        cases = {
            "skill plan does not fetch": drop("core/skills/plan.md"),
            "skill nightshift does not fetch": drop("trackers/github-issues.md"),
            "agent core-builder does not resolve": drop("core/agents/core-coding.md"),
            "template REVIEW.md does not fetch": drop("core/templates/REVIEW.md"),
            "bin/nightshift is missing or not executable": lambda kit: (kit / "bin/nightshift").chmod(0o644),
            "bin/nightshift does not run": drop("shifts_lib/nightshift_cli.py"),
            "plugins/dayshift/skills/init/SKILL.md is missing": drop("plugins/dayshift/skills/init/SKILL.md"),
            ".agents/skills/dayshift-build/SKILL.md is missing": drop(".agents/skills/dayshift-build/SKILL.md"),
            "marketplace.json is missing or not valid JSON": lambda kit: (
                kit / ".claude-plugin/marketplace.json"
            ).write_text("{"),
        }
        for message, damage in cases.items():
            with self.subTest(message):
                kit = self.copy_kit()
                damage(kit)
                self.refuses(message, "--check", root=kit)
                shutil.rmtree(kit)


class Usage(InstallCase):
    def test_usage_errors(self):
        for args in ([], ["--bogus"], ["--repo"], ["--repo", ""], ["--global", "x"], ["--check", "--global"]):
            with self.subTest(args):
                self.refuses("Usage:", *args, code=2)
        self.assertEqual(list(self.home.iterdir()), [])
        self.assertIn("Usage:", self.succeeds("--help"))


if __name__ == "__main__":
    unittest.main()
