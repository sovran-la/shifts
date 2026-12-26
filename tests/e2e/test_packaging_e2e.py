"""E2E tests for standalone plugin packaging, install.sh, and drift detection."""

from __future__ import annotations

import os
import re
import shutil
import unittest
from pathlib import Path

try:
    from e2e.harness import E2ECase, ROOT, clean_env, run_cmd, snapshot
except ImportError:
    from harness import E2ECase, ROOT, clean_env, run_cmd, snapshot

SKILLS = ("dayshift-build", "dayshift-init", "dayshift-plan", "dayshift-review", "nightshift")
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
CORE_AGENTS = (
    "core-default",
    "core-coding",
    "core-builder",
    "core-reviewer",
    "core-reviewer-deep",
    "core-reader",
)


class StandalonePluginsE2E(E2ECase):
    """Copy each plugin into an isolated directory and run it with repo bin/ stripped."""

    def _isolate_plugin(self, plugin_name: str) -> Path:
        dest = self.tmp / f"isolated-{plugin_name}"
        shutil.copytree(
            ROOT / "plugins" / plugin_name,
            dest,
            ignore=shutil.ignore_patterns("__pycache__", "*.pyc"),
        )
        return dest

    def test_isolated_plugins_render_all_skills_templates_and_agents(self) -> None:
        env = clean_env(strip_shifts_from_path=True)
        self.assertIsNone(shutil.which("shifts-fetch", path=env["PATH"]))

        dayshift = self._isolate_plugin("dayshift")
        day_fetch = dayshift / "bin" / "shifts-fetch"
        for skill in ("init", "plan", "build", "review"):
            with self.subTest(plugin="dayshift", skill=skill):
                done = run_cmd(day_fetch, "skill", skill, cwd=self.tmp, env=env)
                self.assertEqual(done.returncode, 0, done.stderr)
                self.assertIn(f"<!-- shifts ", done.stdout)
                self.assertIn(f"core/skills/{skill}.md", done.stdout)
                self.assertNotIn(str(ROOT), done.stdout)

        for template in TEMPLATES:
            with self.subTest(plugin="dayshift", template=template):
                done = run_cmd(day_fetch, "template", template, cwd=self.tmp, env=env)
                self.assertEqual(done.returncode, 0, done.stderr)
                expected = (ROOT / "core" / "templates" / template).read_text(encoding="utf-8")
                self.assertEqual(done.stdout, expected)

        for agent in (*CORE_AGENTS, "builder", "reviewer", "reviewer-deep", "reader"):
            with self.subTest(plugin="dayshift", agent=agent):
                done = run_cmd(day_fetch, "agent", agent, cwd=self.tmp, env=env)
                self.assertEqual(done.returncode, 0, done.stderr)
                self.assertTrue(done.stdout.strip())
                self.assertNotIn(str(ROOT), done.stdout)

        # Localized prompt commands must point at the isolated plugin's own shifts-fetch.
        build_prompt = run_cmd(day_fetch, "skill", "build", cwd=self.tmp, env=env).stdout
        self.assertIn(str(day_fetch), build_prompt)

        # --emit claude also works from the isolated plugin copy.
        emitted = self.tmp / "emitted-agents"
        done = run_cmd(day_fetch, "--emit", "claude", "--out", emitted, cwd=self.tmp, env=env)
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertEqual(
            sorted(p.name for p in emitted.iterdir()),
            ["builder.md", "reader.md", "reviewer-deep.md", "reviewer.md"],
        )

        # Nightshift plugin works in isolation too (skill + both trackers + templates + agents + CLI).
        nightshift = self._isolate_plugin("nightshift")
        night_fetch = nightshift / "bin" / "shifts-fetch"
        done = run_cmd(night_fetch, "skill", "nightshift", cwd=self.tmp, env=env)
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertIn("core/skills/nightshift.md", done.stdout)
        self.assertIn("# Tracker: GitHub Issues", done.stdout)
        self.assertIn("needs-decision", done.stdout)
        self.assertIn("nightshift-pr", done.stdout)
        self.assertIn("# Tracker: `docs/todo/`", done.stdout)
        self.assertIn('- Covers: "<statement>"', done.stdout)
        self.assertIn(str(night_fetch), done.stdout)
        self.assertNotIn(str(ROOT), done.stdout)

        for template in TEMPLATES:
            with self.subTest(plugin="nightshift", template=template):
                tpl = run_cmd(night_fetch, "template", template, cwd=self.tmp, env=env)
                self.assertEqual(tpl.returncode, 0, tpl.stderr)
                expected = (ROOT / "core" / "templates" / template).read_text(encoding="utf-8")
                self.assertEqual(tpl.stdout, expected)

        for agent in ("builder", "reviewer", "reviewer-deep", "reader"):
            done = run_cmd(night_fetch, "agent", agent, cwd=self.tmp, env=env)
            self.assertEqual(done.returncode, 0, done.stderr)
            self.assertTrue(done.stdout.strip())

        # Standalone plugin's bundled nightshift CLI runs --dry-run on a temp repo.
        repo = self.tmp / "sample-repo"
        self.assertEqual(run_cmd("git", "init", "-q", repo, env=env).returncode, 0)
        dry = run_cmd(nightshift / "bin" / "nightshift", "--dry-run", "--repo", repo, cwd=self.tmp, env=env)
        self.assertEqual(dry.returncode, 0, dry.stderr)
        self.assertIn(f"checkout:  {repo}", dry.stdout)
        self.assertIn("tracker:   auto", dry.stdout)
        dry_todo = run_cmd(
            nightshift / "bin" / "nightshift", "--dry-run", "--tracker", "todo", "--repo", repo, cwd=self.tmp, env=env
        )
        self.assertEqual(dry_todo.returncode, 0, dry_todo.stderr)
        self.assertIn("tracker:   todo (docs/todo/*.md)", dry_todo.stdout)

    def test_shifts_repo_override_from_isolated_plugin(self) -> None:
        dayshift = self._isolate_plugin("dayshift")
        dev_checkout = self.copy_kit("dev-checkout")
        skill_sentinel = "E2E_DEV_SKILL_OVERRIDE_MARKER"
        agent_sentinel = "E2E_DEV_AGENT_OVERRIDE_MARKER"

        plan_file = dev_checkout / "core" / "skills" / "plan.md"
        plan_file.write_text(plan_file.read_text(encoding="utf-8") + f"\n{skill_sentinel}\n", encoding="utf-8")
        builder_file = dev_checkout / "core" / "agents" / "core-builder.md"
        builder_file.write_text(builder_file.read_text(encoding="utf-8") + f"\n{agent_sentinel}\n", encoding="utf-8")

        env = clean_env(strip_shifts_from_path=True, SHIFTS_REPO=str(dev_checkout))
        plan_out = run_cmd(dayshift / "bin" / "shifts-fetch", "skill", "plan", cwd=self.tmp, env=env)
        self.assertEqual(plan_out.returncode, 0, plan_out.stderr)
        self.assertIn(skill_sentinel, plan_out.stdout)

        builder_out = run_cmd(dayshift / "bin" / "shifts-fetch", "agent", "builder", cwd=self.tmp, env=env)
        self.assertEqual(builder_out.returncode, 0, builder_out.stderr)
        self.assertIn(agent_sentinel, builder_out.stdout)


class InstallAndDriftE2E(E2ECase):
    """End-to-end verification of install.sh (--global, --repo, --check) and sync_plugins.py."""

    def setUp(self) -> None:
        super().setUp()
        self.home = self.tmp / "home"
        self.home.mkdir()

    def _env(self, **extra: str) -> dict[str, str]:
        return clean_env(strip_shifts_from_path=True, HOME=str(self.home), **extra)

    def test_global_install_idempotency_portable_skills_and_guards(self) -> None:
        env = self._env()
        first = run_cmd(ROOT / "install.sh", "--global", cwd=self.tmp, env=env)
        self.assertEqual((first.returncode, first.stderr), (0, ""))

        skills_dir = self.home / ".agents" / "skills"
        bin_dir = self.home / ".local" / "bin"
        self.assertEqual(sorted(p.name for p in skills_dir.iterdir()), list(SKILLS))
        self.assertEqual(os.readlink(bin_dir / "shifts-fetch"), str(ROOT / "bin" / "shifts-fetch"))
        self.assertEqual(os.readlink(bin_dir / "nightshift"), str(ROOT / "bin" / "nightshift"))

        # Idempotent re-run leaves filesystem identical and reports unchanged.
        before = snapshot(self.home)
        env_with_installed = self._env(PATH=f"{bin_dir}{os.pathsep}{env['PATH']}")
        second = run_cmd(ROOT / "install.sh", "--global", cwd=self.tmp, env=env_with_installed)
        self.assertEqual((second.returncode, second.stderr), (0, ""))
        self.assertEqual(snapshot(self.home), before)
        self.assertTrue(second.stdout.strip())
        self.assertEqual({line.split()[0] for line in second.stdout.splitlines()}, {"unchanged"})

        # Portable .agents/skills/*/SKILL.md invocation works via installed shifts-fetch on PATH.
        for skill_dir in SKILLS:
            skill_md = (skills_dir / skill_dir / "SKILL.md").read_text(encoding="utf-8")
            match = re.search(r"^(shifts-fetch skill [a-z-]+)$", skill_md, re.M)
            self.assertIsNotNone(match, f"no shifts-fetch command in {skill_dir}/SKILL.md")
            invoked = run_cmd("sh", "-c", match.group(1), cwd=self.tmp, env=env_with_installed)
            self.assertEqual(invoked.returncode, 0, invoked.stderr)
            self.assertIn("<!-- shifts ", invoked.stdout)

        # Refuses to overwrite locally modified skill without --force.
        edited = skills_dir / "dayshift-plan" / "SKILL.md"
        edited.write_text(edited.read_text(encoding="utf-8") + "\nLocal customization.\n", encoding="utf-8")
        edited_snap = snapshot(self.home)
        refused = run_cmd(ROOT / "install.sh", "--global", cwd=self.tmp, env=env)
        self.assertEqual(refused.returncode, 1)
        self.assertIn("refusing to replace", refused.stderr)
        self.assertEqual(snapshot(self.home), edited_snap)

        forced = run_cmd(ROOT / "install.sh", "--global", "--force", cwd=self.tmp, env=env)
        self.assertEqual((forced.returncode, forced.stderr), (0, ""))
        self.assertNotIn("Local customization.", edited.read_text(encoding="utf-8"))

        # Refuses unrelated relative symlink even when invoked from ROOT checkout.
        other_target = self.write("home/.local/bin/bin/nightshift", "#!/bin/sh\necho foreign\n")
        other_target.chmod(0o755)
        link = bin_dir / "nightshift"
        link.unlink()
        link.symlink_to("bin/nightshift")
        rel_snap = snapshot(self.home)
        refused_rel = run_cmd(ROOT / "install.sh", "--global", cwd=ROOT, env=env)
        self.assertEqual(refused_rel.returncode, 1)
        self.assertIn("refusing to replace", refused_rel.stderr)
        self.assertEqual(snapshot(self.home), rel_snap)

        forced_rel = run_cmd(ROOT / "install.sh", "--global", "--force", cwd=ROOT, env=env)
        self.assertEqual((forced_rel.returncode, forced_rel.stderr), (0, ""))
        self.assertEqual(os.readlink(link), str(ROOT / "bin" / "nightshift"))
        self.assertEqual(other_target.read_text(encoding="utf-8"), "#!/bin/sh\necho foreign\n")

    def test_global_install_clean_rollback_on_midway_failure(self) -> None:
        real_mv = shutil.which("mv")
        self.assertIsNotNone(real_mv)
        shim = self.write(
            "shim/mv",
            f'#!/bin/sh\necho x >>"$MV_LOG"\n'
            f'[ "$(wc -l <"$MV_LOG")" -eq 3 ] && exit 1\nexec "{real_mv}" "$@"\n',
        )
        shim.chmod(0o755)
        env = self._env()
        # Start from an existing modified install so rollback must restore replaced files too.
        self.assertEqual(run_cmd(ROOT / "install.sh", "--global", cwd=self.tmp, env=env).returncode, 0)
        (self.home / ".agents/skills/dayshift-build/SKILL.md").write_text("custom", encoding="utf-8")
        (self.home / ".local/bin/nightshift").unlink()
        (self.home / ".local/bin/nightshift").write_text("foreign", encoding="utf-8")

        before = snapshot(self.home)
        mv_log = self.write("mv.log", "")
        fail_env = self._env(PATH=f"{shim.parent}{os.pathsep}{env['PATH']}", MV_LOG=str(mv_log))
        failed = run_cmd(ROOT / "install.sh", "--global", "--force", cwd=self.tmp, env=fail_env)
        self.assertEqual(failed.returncode, 1)
        self.assertIn("everything was put back", failed.stderr)
        self.assertEqual(snapshot(self.home), before)
        self.assertEqual([p for p in self.home.rglob("*") if ".shifts-" in p.name], [])

    def test_repo_install_and_idempotency(self) -> None:
        target_repo = self.tmp / "app-repo"
        env = self._env()
        self.assertEqual(run_cmd("git", "init", "-q", target_repo, env=env).returncode, 0)

        first = run_cmd(ROOT / "install.sh", "--repo", target_repo, cwd=self.tmp, env=env)
        self.assertEqual((first.returncode, first.stderr), (0, ""))
        self.assertEqual(list(self.home.iterdir()), [])
        self.assertEqual(sorted(p.name for p in (target_repo / ".agents/skills").iterdir()), list(SKILLS))

        before = snapshot(target_repo / ".agents/skills")
        second = run_cmd(ROOT / "install.sh", "--repo", target_repo, cwd=self.tmp, env=env)
        self.assertEqual((second.returncode, second.stderr), (0, ""))
        self.assertEqual(snapshot(target_repo / ".agents/skills"), before)
        self.assertNotIn("installed", second.stdout)

        # Refuses locally edited repo skill without --force.
        skill = target_repo / ".agents/skills/nightshift/SKILL.md"
        skill.write_text("modified locally\n", encoding="utf-8")
        refused = run_cmd(ROOT / "install.sh", "--repo", target_repo, cwd=self.tmp, env=env)
        self.assertEqual(refused.returncode, 1)
        self.assertIn("refusing to replace", refused.stderr)

    def test_sync_plugins_and_install_check_catch_vendored_drift(self) -> None:
        kit = self.copy_kit("drift-kit")
        env = self._env()

        self.assertEqual(run_cmd(kit / "scripts/sync_plugins.py", "--check", cwd=kit, env=env).returncode, 0)
        self.assertEqual(run_cmd(kit / "install.sh", "--check", cwd=kit, env=env).returncode, 0)

        vendored = kit / "plugins/dayshift/core/skills/build.md"
        vendored.write_text(vendored.read_text(encoding="utf-8") + "\n# drift\n", encoding="utf-8")

        sync_check = run_cmd(kit / "scripts/sync_plugins.py", "--check", cwd=kit, env=env)
        self.assertNotEqual(sync_check.returncode, 0)
        self.assertIn("differs", sync_check.stderr)

        install_check = run_cmd(kit / "install.sh", "--check", cwd=kit, env=env)
        self.assertNotEqual(install_check.returncode, 0)
        self.assertIn("out of date", install_check.stderr)

        # Repair via sync_plugins.py and verify both checks pass again.
        self.assertEqual(run_cmd(kit / "scripts/sync_plugins.py", cwd=kit, env=env).returncode, 0)
        self.assertEqual(run_cmd(kit / "scripts/sync_plugins.py", "--check", cwd=kit, env=env).returncode, 0)
        self.assertEqual(run_cmd(kit / "install.sh", "--check", cwd=kit, env=env).returncode, 0)


if __name__ == "__main__":
    unittest.main()
