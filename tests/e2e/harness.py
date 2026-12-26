"""Shared E2E test harness: isolated environments, real git repos, fake CLIs."""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent.parent
FAKES = ROOT / "tests" / "fakes"
FAST_CI_DIR = Path(__file__).resolve().parent / "fast_ci"

GOOD = {"__typename": "CheckRun", "name": "test", "status": "COMPLETED", "conclusion": "SUCCESS"}
BAD = {**GOOD, "conclusion": "FAILURE"}
RUNNING = {**GOOD, "status": "IN_PROGRESS", "conclusion": ""}
MAINTAINER = {"__typename": "User", "login": "maintainer"}
STRANGER = {"__typename": "User", "login": "stranger"}


def issue(title: str = "Fix it", **changes) -> dict:
    """An open issue labeled `nightshift` by a maintainer at 10:00Z."""
    return {
        "title": title,
        "url": "https://github.com/octo/repo/issues/0",
        "state": "OPEN",
        "body": "Please fix it cleanly.",
        "labels": ["nightshift"],
        "userContentEdits": {"totalCount": 0, "nodes": []},
        "labeled": {
            "nodes": [
                {
                    "createdAt": "2026-01-01T10:00:00Z",
                    "label": {"name": "nightshift"},
                    "actor": MAINTAINER,
                }
            ]
        },
        "renamed": {"totalCount": 0, "nodes": []},
        "comments": {"totalCount": 0, "nodes": []},
        **changes,
    }


def run_cmd(*command, cwd=None, env=None, timeout: int = 60) -> subprocess.CompletedProcess:
    """Execute a real child process with closed stdin and captured output."""
    return subprocess.run(
        [str(part) for part in command],
        cwd=str(cwd) if cwd is not None else None,
        env=env,
        stdin=subprocess.DEVNULL,
        capture_output=True,
        text=True,
        timeout=timeout,
    )


def strip_path_dirs(path_value: str, *exclude: Path) -> str:
    """Remove any PATH entry resolving to one of `exclude` or containing shifts-fetch."""
    excluded = {p.resolve() for p in exclude}
    kept = []
    for entry in path_value.split(os.pathsep):
        if not entry:
            continue
        candidate = Path(entry)
        try:
            resolved = candidate.resolve()
        except OSError:
            continue
        if resolved in excluded:
            continue
        if (candidate / "shifts-fetch").exists() or (candidate / "nightshift").exists():
            continue
        kept.append(entry)
    return os.pathsep.join(kept)


def clean_env(*, strip_shifts_from_path: bool = False, **overrides: str | None) -> dict[str, str]:
    """Return a clean subprocess environment without leaked shifts or git vars."""
    env = {
        k: v
        for k, v in os.environ.items()
        if not k.startswith("GIT_") and k not in ("SHIFTS_REPO", "SHIFTS_OVERLAY_DIR", "PYTHONPATH")
    }
    env["PYTHONDONTWRITEBYTECODE"] = "1"
    if strip_shifts_from_path:
        env["PATH"] = strip_path_dirs(env.get("PATH", ""), ROOT / "bin")
    for key, value in overrides.items():
        if value is None:
            env.pop(key, None)
        else:
            env[key] = value
    return env


def snapshot(directory: Path) -> dict[Path, tuple]:
    """Capture every path under `directory` (type, content, mtime) for invariance checks."""
    result: dict[Path, tuple] = {}
    if not directory.exists():
        return result
    for path in sorted(directory.rglob("*")):
        if path.is_symlink():
            result[path] = ("link", os.readlink(path))
        elif path.is_file():
            result[path] = ("file", path.read_bytes(), path.stat().st_mtime_ns)
        else:
            result[path] = ("dir",)
    return result


class E2ECase(unittest.TestCase):
    """Base case providing an isolated temp directory and helper utilities."""

    def setUp(self) -> None:
        holder = tempfile.TemporaryDirectory()
        self.addCleanup(holder.cleanup)
        self.tmp = Path(holder.name).resolve()

    def write(self, relpath: str, text: str) -> Path:
        target = self.tmp / relpath
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(text, encoding="utf-8")
        return target

    def copy_kit(self, name: str = "kit") -> Path:
        dest = self.tmp / name
        shutil.copytree(ROOT, dest, ignore=shutil.ignore_patterns(".git", "__pycache__", "*.pyc"))
        return dest


class NightshiftE2ECase(E2ECase):
    """Real bare origin.git + main checkout + fake gh/claude subprocess harness."""

    VERIFIER = "test ! -e broken"

    def setUp(self) -> None:
        super().setUp()
        self.gitconfig = self.write("gitconfig", "[user]\nname = tester\nemail = tester@example.com\n")
        self.state_file = self.tmp / "github.json"
        self.agents_log = self.tmp / "agents.log"
        self.origin = self.tmp / "origin.git"
        self.repo = self.tmp / "project"
        self.state_dir = self.tmp / "project.nightshift"

        self.git("init", "-q", "--bare", "-b", "main", self.origin, cwd=self.tmp)
        self.git("init", "-q", "-b", "main", self.repo, cwd=self.tmp)
        self.git("remote", "add", "origin", self.origin)
        self.write("project/AGENTS.md", f"# Repo\n\n## Verifier\n\n```sh\n{self.VERIFIER}\n```\n")
        for idx in range(1, 6):
            self.write(f"project/src/a{idx}/mod.py", f"VALUE = {idx}\n")
        self.commit_and_push("initial")

    def git_env(self) -> dict[str, str]:
        return clean_env(GIT_CONFIG_GLOBAL=str(self.gitconfig), GIT_CONFIG_SYSTEM=os.devnull)

    def git(self, *args, cwd: Path | None = None) -> str:
        done = run_cmd("git", *args, cwd=cwd or self.repo, env=self.git_env())
        self.assertEqual(done.returncode, 0, f"git {args} failed:\n{done.stderr}")
        return done.stdout.strip()

    def commit_and_push(self, message: str = "update") -> None:
        self.git("add", "-A")
        self.git("commit", "-qm", message)
        self.git("push", "-q", "origin", "main")

    def github(self, issues: dict[int, dict], **changes) -> None:
        state = {
            "issues": {str(num): data for num, data in issues.items()},
            "labels": ["nightshift", "bug"],
            "permissions": {"maintainer": "admin", "writer": "write", "stranger": "read"},
            "prs": [],
            "opened": {},
            "ci": {},
            "base_checks": 0,
            "agents": {},
            "comments": [],
            "calls": [],
            "fail": [],
            **changes,
        }
        self.state_file.write_text(json.dumps(state), encoding="utf-8")

    def update_github(self, mutator) -> None:
        state = self.now
        mutator(state)
        self.state_file.write_text(json.dumps(state), encoding="utf-8")

    @property
    def now(self) -> dict:
        return json.loads(self.state_file.read_text(encoding="utf-8"))

    def labels(self, number: int) -> list[str]:
        return self.now["issues"][str(number)]["labels"]

    def jobs(self) -> list[dict]:
        if not self.agents_log.exists():
            return []
        return [json.loads(line) for line in self.agents_log.read_text(encoding="utf-8").splitlines()]

    def run_nightshift(
        self,
        *flags,
        binary: Path | None = None,
        repo: Path | None = None,
        cwd: Path | None = None,
        fast_ci: bool = True,
        expected_code: int = 0,
    ) -> subprocess.CompletedProcess:
        base_path = strip_path_dirs(os.environ.get("PATH", ""), ROOT / "bin")
        env = clean_env(
            PATH=f"{FAKES}{os.pathsep}{base_path}",
            GIT_CONFIG_GLOBAL=str(self.gitconfig),
            GIT_CONFIG_SYSTEM=os.devnull,
            FAKE_STATE=str(self.state_file),
        )
        if fast_ci:
            env["SHIFTS_E2E_FAST_CI"] = "1"
            env["PYTHONPATH"] = str(FAST_CI_DIR)
        cmd = [binary or (ROOT / "bin" / "nightshift")]
        if repo is not None:
            cmd += ["--repo", repo]
        cmd += list(flags)
        done = run_cmd(*cmd, cwd=cwd or self.tmp, env=env)
        self.assertEqual(done.returncode, expected_code, f"stdout:\n{done.stdout}\nstderr:\n{done.stderr}")
        return done

    def worktrees(self) -> list[str]:
        lines = self.git("worktree", "list", "--porcelain").splitlines()
        return [line.split(" ", 1)[1] for line in lines if line.startswith("worktree ")][1:]

    def section(self, report: str, title: str) -> str:
        parts = report.split(f"\n## {title}\n")
        return parts[1].split("\n## ")[0].strip() if len(parts) > 1 else ""
