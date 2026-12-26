"""Waiting for CI on one exact commit, without mistaking slow CI for none."""

from __future__ import annotations

import time
from dataclasses import dataclass
from pathlib import Path

from shifts_lib import ShiftsError, proc
from shifts_lib.nightshift_gh import GitHub

LIMIT = 30 * 60
POLL = 30
SETTLE = 120  # how long a repo with no sign of CI gets to prove otherwise

PASSED = "passed"
NONE = "none"
FAILED = "failed"
TIMEOUT = "timed out"

CONFIGS = (
    ".github/workflows/*.y*ml",
    ".circleci/config.yml",
    ".gitlab-ci.yml",
    ".travis.yml",
    "azure-pipelines.yml",
    "bitbucket-pipelines.yml",
    "Jenkinsfile",
)
_GOOD = ("SUCCESS", "NEUTRAL", "SKIPPED")
_WAITING = ("PENDING", "EXPECTED")


@dataclass(frozen=True)
class Result:
    state: str
    detail: str = ""


def expected(github: GitHub, root: Path, sha: str) -> bool:
    """Whether this repo has CI, judged by its config and by its base commit."""
    if any(next(root.glob(pattern), None) for pattern in CONFIGS):
        return True
    try:
        counts = [
            github.json("api", f"repos/{{owner}}/{{repo}}/commits/{sha}/{kind}", "--jq", ".total_count")
            for kind in ("check-runs", "status")
        ]
    except proc.Stopped:
        raise
    except ShiftsError:
        return True  # Cannot tell, so wait for it rather than skip it.
    return any(counts)


def wait(github: GitHub, pr: str, sha: str, expect: bool) -> Result:
    """Poll until CI on `sha` settles. No checks yet counts as pending, up to the limit."""
    start = time.monotonic()
    settled: set[str] | None = None
    waiting_for = "no check had started"
    while True:
        elapsed = time.monotonic() - start
        try:
            checks = _checks(github, pr, sha)
        except proc.Stopped:
            raise
        except ShiftsError as error:
            checks, settled, waiting_for = None, None, str(error)
        if checks:
            pending = sorted(name for name, state in checks.items() if state == "pending")
            waiting_for = f"still running: {', '.join(pending)}"
            if not pending:
                # One check can finish before the next is registered. Believe a full
                # set only when a second look finds the same one.
                if settled == set(checks):
                    failed = sorted(name for name, state in checks.items() if state == "failed")
                    return Result(FAILED, ", ".join(failed)) if failed else Result(PASSED)
                waiting_for = "checks were still being added"
            settled = None if pending else set(checks)
        elif checks is not None:
            settled, waiting_for = None, "no check had started"
            if not expect and elapsed >= SETTLE:
                return Result(NONE)
        if elapsed >= LIMIT:
            return Result(TIMEOUT, f"after {LIMIT // 60} minutes, {waiting_for}")
        proc.pause(POLL)


def _checks(github: GitHub, pr: str, sha: str) -> dict[str, str]:
    """Each check on `sha` as passed, failed, or pending. The latest run of a name wins."""
    view = github.json("pr", "view", pr, "--json", "headRefOid,statusCheckRollup")
    if view["headRefOid"] != sha:
        raise ShiftsError(f"the PR is at {view['headRefOid'][:12]}, not the commit that was pushed ({sha[:12]})")
    latest: dict[str, dict] = {}
    for check in view["statusCheckRollup"] or []:
        name = " / ".join(filter(None, (check.get("workflowName"), check.get("name") or check.get("context"))))
        if name not in latest or (check.get("startedAt") or "") >= (latest[name].get("startedAt") or ""):
            latest[name] = check
    return {name: _state(check) for name, check in latest.items()}


def _state(check: dict) -> str:
    if check.get("__typename") == "CheckRun" and check["status"] != "COMPLETED":
        return "pending"
    verdict = check.get("conclusion") or check.get("state") or ""
    if verdict in _WAITING:
        return "pending"
    return "passed" if verdict in _GOOD else "failed"
