"""Opt-in isolation (`--isolated` / `SHIFTS_ISOLATED=1`) for dayshift and nightshift."""

import json
import os
import subprocess
import unittest
from pathlib import Path

from helpers import ROOT, TempCase, run
from shifts_lib import ShiftsError, claude_iso, dayshift_cli, nightshift_agent
from shifts_lib.nightshift_model import Settings


class ClaudeIsoTests(unittest.TestCase):
    def test_is_isolated_flag_and_env(self):
        self.assertFalse(claude_iso.is_isolated(False, {}))
        self.assertFalse(claude_iso.is_isolated(False, {"SHIFTS_ISOLATED": "0"}))
        self.assertFalse(claude_iso.is_isolated(False, {"SHIFTS_ISOLATED": "false"}))
        self.assertTrue(claude_iso.is_isolated(True, {}))
        for val in ("1", "true", "TRUE", "yes", " on "):
            self.assertTrue(claude_iso.is_isolated(False, {"SHIFTS_ISOLATED": val}))

    def test_claude_isolation_args_respects_config_dir_and_persistence(self):
        env = {"CLAUDE_CONFIG_DIR": "/tmp/custom-claude"}
        no_persist = claude_iso.claude_isolation_args(persist_session=False, env=env)
        self.assertIn("--setting-sources", no_persist)
        self.assertEqual(no_persist[no_persist.index("--setting-sources") + 1], "project,local")
        self.assertIn("--strict-mcp-config", no_persist)
        self.assertIn("--no-session-persistence", no_persist)
        settings = json.loads(no_persist[no_persist.index("--settings") + 1])
        self.assertEqual(
            settings,
            {
                "attribution": {"commit": "", "pr": "", "sessionUrl": False},
                "includeCoAuthoredBy": False,
                "autoMemoryEnabled": False,
                "claudeMdExcludes": ["/tmp/custom-claude/CLAUDE.md"],
            },
        )

        persist = claude_iso.claude_isolation_args(persist_session=True, env=env)
        self.assertNotIn("--no-session-persistence", persist)
        self.assertIn("--strict-mcp-config", persist)


class DayshiftCliTests(TempCase):
    def test_plugin_dir_resolves_from_repo_and_vendored_plugin(self):
        self.assertEqual(dayshift_cli.plugin_dir_for(ROOT), ROOT / "plugins" / "dayshift")
        vendored = ROOT / "plugins" / "dayshift"
        self.assertEqual(dayshift_cli.plugin_dir_for(vendored), vendored)
        with self.assertRaises(ShiftsError):
            dayshift_cli.plugin_dir_for(self.tmp)

    def test_dayshift_dry_run_default_and_isolated(self):
        env = {k: v for k, v in os.environ.items() if k != "SHIFTS_ISOLATED"}
        default = run(ROOT / "bin/dayshift", "--dry-run", "-p", "/dayshift:init", cwd=ROOT, env=env)
        self.assertEqual(default.returncode, 0, default.stderr)
        self.assertIn(f"--plugin-dir {ROOT / 'plugins' / 'dayshift'}", default.stdout)
        self.assertNotIn("--strict-mcp-config", default.stdout)
        self.assertIn("/dayshift:init", default.stdout)

        isolated = run(
            ROOT / "bin/dayshift",
            "--isolated",
            "--dry-run",
            "--",
            "-p",
            "/dayshift:init --pr",
            cwd=ROOT,
            env=env,
        )
        self.assertEqual(isolated.returncode, 0, isolated.stderr)
        self.assertIn("--setting-sources project,local", isolated.stdout)
        self.assertIn("--strict-mcp-config", isolated.stdout)
        self.assertNotIn("--no-session-persistence", isolated.stdout)
        self.assertIn("autoMemoryEnabled", isolated.stdout)
        self.assertIn("/dayshift:init --pr", isolated.stdout)

        env_iso = {**env, "SHIFTS_ISOLATED": "1"}
        from_env = run(ROOT / "bin/dayshift", "--dry-run", cwd=ROOT, env=env_iso)
        self.assertEqual(from_env.returncode, 0, from_env.stderr)
        self.assertIn("--strict-mcp-config", from_env.stdout)

        vendored = run(ROOT / "plugins/dayshift/bin/dayshift", "--isolated", "--dry-run", cwd=ROOT, env=env)
        self.assertEqual(vendored.returncode, 0, vendored.stderr)
        self.assertIn(f"--plugin-dir {ROOT / 'plugins' / 'dayshift'}", vendored.stdout)
        self.assertIn("--strict-mcp-config", vendored.stdout)


class NightshiftIsolationTests(TempCase):
    def setUp(self):
        super().setUp()
        self.repo = self.tmp / "repo"
        self.repo.mkdir()
        subprocess.run(["git", "init", "-q", "-b", "main"], cwd=self.repo, check=True)

    def test_nightshift_agent_command_isolated_and_codex_refusal(self):
        job = nightshift_agent.Job("review", self.repo, self.tmp / "unit", {})
        plain = nightshift_agent.command(Settings(self.repo, self.tmp, isolated=False), job, "hi")
        self.assertNotIn("--strict-mcp-config", plain)

        isolated = nightshift_agent.command(Settings(self.repo, self.tmp, isolated=True), job, "hi")
        self.assertIn("--setting-sources", isolated)
        self.assertIn("--strict-mcp-config", isolated)
        self.assertIn("--no-session-persistence", isolated)
        self.assertIn("--settings", isolated)

        with self.assertRaises(ShiftsError):
            nightshift_agent.command(Settings(self.repo, self.tmp, runtime="codex", isolated=True), job, "hi")

    def test_nightshift_cli_isolated_flag_env_and_codex_error(self):
        env = {k: v for k, v in os.environ.items() if k != "SHIFTS_ISOLATED"}
        plain = run(ROOT / "bin/nightshift", "--dry-run", "--repo", self.repo, cwd=ROOT, env=env)
        self.assertEqual(plain.returncode, 0, plain.stderr)
        self.assertNotIn("--strict-mcp-config", plain.stdout)
        self.assertNotIn("isolated:", plain.stdout)

        flagged = run(ROOT / "bin/nightshift", "--isolated", "--dry-run", "--repo", self.repo, cwd=ROOT, env=env)
        self.assertEqual(flagged.returncode, 0, flagged.stderr)
        self.assertIn("isolated:  yes", flagged.stdout)
        self.assertIn("--strict-mcp-config", flagged.stdout)
        self.assertIn("--no-session-persistence", flagged.stdout)

        from_env = run(
            ROOT / "bin/nightshift",
            "--dry-run",
            "--repo",
            self.repo,
            cwd=ROOT,
            env={**env, "SHIFTS_ISOLATED": "1"},
        )
        self.assertEqual(from_env.returncode, 0, from_env.stderr)
        self.assertIn("--strict-mcp-config", from_env.stdout)

        codex_err = run(
            ROOT / "bin/nightshift",
            "--runtime",
            "codex",
            "--isolated",
            "--dry-run",
            "--repo",
            self.repo,
            cwd=ROOT,
            env=env,
        )
        self.assertEqual(codex_err.returncode, 1)
        self.assertIn("--runtime claude only", codex_err.stderr)
