"""A real checkout with a real origin, a fake GitHub, and fake agents."""

import json
import os
import shutil
from pathlib import Path
from unittest import mock

from helpers import TempCase, call, run
from shifts_lib import nightshift_ci, proc
from shifts_lib import nightshift_cli as cli

FAKES = Path(__file__).resolve().parent / "fakes"
GOOD = {"__typename": "CheckRun", "name": "test", "status": "COMPLETED", "conclusion": "SUCCESS"}
BAD = {**GOOD, "conclusion": "FAILURE"}
RUNNING = {**GOOD, "status": "IN_PROGRESS", "conclusion": ""}
MAINTAINER = {"__typename": "User", "login": "maintainer"}
STRANGER = {"__typename": "User", "login": "stranger"}


def issue(title="Fix it", **changes):
    """An issue a maintainer labeled at 10:00, shaped like the GraphQL answer."""
    return {
        "title": title,
        "url": "https://github.com/octo/repo/issues/0",
        "state": "OPEN",
        "body": "Please fix it.",
        "labels": ["nightshift"],
        "userContentEdits": {"totalCount": 0, "nodes": []},
        "labeled": {
            "nodes": [{"createdAt": "2026-01-01T10:00:00Z", "label": {"name": "nightshift"}, "actor": MAINTAINER}]
        },
        "renamed": {"totalCount": 0, "nodes": []},
        "comments": {"totalCount": 0, "nodes": []},
        **changes,
    }


class NightshiftCase(TempCase):
    VERIFIER = "test ! -e broken"

    def setUp(self):
        super().setUp()
        for name in [name for name in os.environ if name.startswith("GIT_")]:
            del os.environ[name]
        config = self.write("gitconfig", "[user]\nname = t\nemail = t@example.com\n")
        os.environ.update(GIT_CONFIG_GLOBAL=str(config), GIT_CONFIG_SYSTEM=os.devnull)
        os.environ["PATH"] = f"{FAKES}:{os.environ['PATH']}"
        self.state_file = self.tmp / "github.json"
        os.environ["FAKE_STATE"] = str(self.state_file)
        self.addCleanup(proc.resume)
        for name, value in (("POLL", 0.01), ("SETTLE", 0.0), ("LIMIT", 5)):
            patch = mock.patch.object(nightshift_ci, name, value)
            patch.start()
            self.addCleanup(patch.stop)

        self.repo = self.tmp / "my repo"
        self.state_dir = self.tmp / "my repo.nightshift"
        self.origin = self.tmp / "origin.git"
        self.git("init", "-q", "--bare", "-b", "main", self.origin, cwd=self.tmp)
        self.git("init", "-q", "-b", "main", self.repo, cwd=self.tmp)
        self.git("remote", "add", "origin", self.origin)
        self.write("my repo/AGENTS.md", f"# A\n\n## Verifier\n\n```sh\n{self.VERIFIER}\n```\n")
        for number in range(1, 10):
            self.write(f"my repo/src/a{number}/x", "")
        self.commit_and_push()

    def git(self, *args, cwd=None):
        done = run("git", *args, cwd=cwd or self.repo)
        self.assertEqual(done.returncode, 0, done.stderr)
        return done.stdout.strip()

    def commit_and_push(self):
        self.git("add", "-A")
        self.git("commit", "-qm", "work")
        self.git("push", "-q", "origin", "main")

    def github(self, issues, **changes):
        """Set up GitHub. `issues` maps numbers to `issue()` values."""
        state = {
            "issues": {str(number): value for number, value in issues.items()},
            "labels": ["nightshift", "bug"],
            "permissions": {"maintainer": "admin", "stranger": "read", "writer": "write"},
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

    @property
    def now(self):
        """What GitHub looks like at this point."""
        return json.loads(self.state_file.read_text(encoding="utf-8"))

    def labels(self, number):
        return self.now["issues"][str(number)]["labels"]

    def jobs(self):
        """Every agent job that ran, in order."""
        log = self.tmp / "agents.log"
        return [json.loads(line) for line in log.read_text().splitlines()] if log.exists() else []

    def job_names(self):
        return sorted(job["job"] for job in self.jobs())

    def nightshift(self, *flags, code=0):
        got, out, err = call(cli.main, "--repo", self.repo, *flags)
        self.assertEqual(got, code, out + err)
        self.assertFalse((self.state_dir / "run.lock").exists(), "the lock was left behind")
        return out

    def section(self, report, title):
        parts = report.split(f"\n## {title}\n")
        return parts[1].split("\n## ")[0].strip() if len(parts) > 1 else ""

    def worktrees(self):
        lines = self.git("worktree", "list", "--porcelain").splitlines()
        return [line.split(" ", 1)[1] for line in lines if line.startswith("worktree ")][1:]

    def only_run(self):
        (path,) = (self.state_dir / "runs").iterdir()
        return path

    def forget(self):
        shutil.rmtree(self.state_dir, ignore_errors=True)
