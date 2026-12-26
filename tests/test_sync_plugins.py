"""Vendored plugin copies: syncing, drift detection, and running alone."""

import importlib.util
import os
import re
import shutil
import unittest

from helpers import ROOT, TempCase, call, run

spec = importlib.util.spec_from_file_location("sync_plugins", ROOT / "scripts/sync_plugins.py")
sync = importlib.util.module_from_spec(spec)
spec.loader.exec_module(sync)

NO_CACHE = shutil.ignore_patterns(".git", "__pycache__")


class Sync(TempCase):
    def setUp(self):
        super().setUp()
        self.kit = self.tmp / "kit"
        shutil.copytree(ROOT, self.kit, ignore=NO_CACHE)

    def sync(self, *argv):
        return call(lambda args: sync.main(args, self.kit), *argv)

    def test_the_checkout_is_in_sync(self):
        self.assertEqual(call(sync.main, "--check"), (0, "", ""))

    def test_drift_is_reported_and_then_repaired(self):
        plugin = self.kit / "plugins/dayshift"

        def link():
            (plugin / "LICENSE").unlink()
            (plugin / "LICENSE").symlink_to(self.kit / "LICENSE")

        original = self.kit / "core/skills/plan.md"
        cases = {
            "differs  plugins/dayshift/core/skills/plan.md": lambda: original.write_text("new"),
            "missing  plugins/dayshift/shifts_lib/fetch.py": (plugin / "shifts_lib/fetch.py").unlink,
            "stale    plugins/dayshift/core/agents/gone.md": lambda: (plugin / "core/agents/gone.md").write_text("x"),
            "differs  plugins/dayshift/bin/shifts-fetch": lambda: (plugin / "bin/shifts-fetch").chmod(0o644),
            "differs  plugins/dayshift/LICENSE": link,
        }
        for line, damage in cases.items():
            with self.subTest(line):
                damage()
                before = {p: p.lstat().st_mtime_ns for p in self.kit.rglob("*")}
                code, out, err = self.sync("--check")
                self.assertEqual((code, out, err.splitlines()[:-1]), (1, "", [line]))
                self.assertIn("run scripts/sync_plugins.py", err)
                self.assertEqual({p: p.lstat().st_mtime_ns for p in self.kit.rglob("*")}, before)
                code, out, _ = self.sync()
                self.assertEqual((code, len(out.splitlines())), (0, 1))
                self.assertEqual(self.sync("--check"), (0, "", ""))
        self.assertFalse((plugin / "LICENSE").is_symlink())

    def test_leaves_the_plugins_own_files_and_bytecode_alone(self):
        cache = self.kit / "plugins/dayshift/shifts_lib/__pycache__/x.pyc"
        cache.parent.mkdir()
        cache.write_text("x")
        self.assertEqual(self.sync("--check")[0], 0)
        self.assertEqual(self.sync(), (0, "", ""))
        self.assertTrue(cache.exists())
        self.assertTrue((self.kit / "plugins/dayshift/.claude-plugin/plugin.json").exists())

    def test_a_missing_source_is_an_error_not_a_removal(self):
        (self.kit / "core/skills/plan.md").unlink()
        for argv in ([], ["--check"]):
            code, _, err = self.sync(*argv)
            self.assertEqual(code, 1)
            self.assertIn("nothing matches core/skills/plan.md, which the dayshift plugin needs", err)
        self.assertTrue((self.kit / "plugins/dayshift/core/skills/plan.md").exists())


class Standalone(TempCase):
    """A plugin copied somewhere else, as an install does, with nothing on PATH."""

    def test_every_command_in_every_prompt_works(self):
        tools = self.tmp / "tools"
        tools.mkdir()
        (tools / "python3").symlink_to(shutil.which("python3"))
        env = {**os.environ, "PATH": f"{tools}:/usr/bin:/bin"}
        self.assertIsNone(shutil.which("shifts-fetch", path=env["PATH"]))
        for plugin in sync.PLUGINS:
            home = self.tmp / "plugin cache" / plugin
            shutil.copytree(ROOT / "plugins" / plugin, home, ignore=NO_CACHE)
            fetch = home / "bin/shifts-fetch"
            queue = [("skill", path.parent.name) for path in home.glob("skills/*/SKILL.md")]
            queue += [("agent", path.stem) for path in home.glob("core/agents/*.md")]
            seen = set()
            while queue:
                kind, name = command = queue.pop()
                if command in seen:
                    continue
                seen.add(command)
                with self.subTest(plugin=plugin, kind=kind, name=name):
                    done = run(fetch, kind, name, cwd=self.tmp, env=env)
                    self.assertEqual((done.returncode, done.stderr), (0, ""))
                    if kind != "template":
                        self.assertIsNone(re.search(r"(?<!/)shifts-fetch (skill|agent|template) ", done.stdout))
                    queue += re.findall(r"shifts-fetch'? (skill|agent|template) ([\w.-]+)", done.stdout)
            self.assertIn(("agent", "reviewer"), seen)

    def test_shifts_repo_still_selects_a_live_checkout(self):
        kit = self.make_repo(skills={"plan": "Uncommitted edit."})
        env = {**os.environ, "SHIFTS_REPO": str(kit)}
        done = run(ROOT / "plugins/dayshift/bin/shifts-fetch", "skill", "plan", env=env)
        self.assertIn("Uncommitted edit.", done.stdout)


if __name__ == "__main__":
    unittest.main()
