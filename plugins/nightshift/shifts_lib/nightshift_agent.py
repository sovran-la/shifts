"""Handing one job to one agent process, and reading back its result file."""

from __future__ import annotations

import json
import os
from collections.abc import Mapping
from dataclasses import dataclass
from pathlib import Path

from shifts_lib import ShiftsError, proc
from shifts_lib.claude_iso import claude_isolation_args
from shifts_lib.fetch import FETCH, fetch_agent, fetch_skill
from shifts_lib.nightshift_git import common_dir
from shifts_lib.nightshift_model import Settings

RUNTIMES = ("claude", "codex")
REVIEW_JOBS = ("review", "review-fix", "review-ci")
READ_ONLY_JOBS = ("classify", *REVIEW_JOBS)
MINUTES = {
    "classify": 20,
    "build": 180,
    "review": 30,
    "fix-review": 60,
    "review-fix": 30,
    "fix-ci": 60,
    "review-ci": 30,
}

# Job -> outcome -> the text fields that outcome has to come with.
RESULTS = {
    "classify": {"fixable": ("area",), "needs-decision": ("reason",)},
    "build": {
        "built": ("contract", "summary"),
        "needs-decision": ("reason",),
        "failed": ("reason",),
    },
    "fix-review": {"built": ("summary",), "failed": ("reason",)},
    "fix-ci": {"built": ("summary",), "failed": ("reason",)},
}
REVIEW_VERDICTS = ("pass", "needs-fixes")
NO_PUSH_KEY = "remote.origin.pushurl"
NO_PUSH_URL = "disabled://nightshift-no-push"


class JobError(ShiftsError):
    """The agent did not finish the job or did not report it properly."""


@dataclass(frozen=True)
class Job:
    name: str
    cwd: Path
    folder: Path  # the unit's own directory: the only place outside `cwd` to write
    facts: dict[str, str]

    @property
    def result(self) -> Path:
        return self.folder / f"{self.name}.json"

    @property
    def log(self) -> Path:
        return self.folder / f"{self.name}.log"


def no_push_env(base_env: Mapping[str, str] | None = None) -> dict[str, str]:
    """Git env vars blocking `git push` to origin without clobbering existing entries."""
    source = os.environ if base_env is None else base_env
    raw = source.get("GIT_CONFIG_COUNT", "")
    try:
        count = int(raw) if raw.strip() else 0
    except ValueError:
        count = 0
    if count < 0:
        count = 0
    return {
        "GIT_CONFIG_COUNT": str(count + 1),
        f"GIT_CONFIG_KEY_{count}": NO_PUSH_KEY,
        f"GIT_CONFIG_VALUE_{count}": NO_PUSH_URL,
    }


def command(settings: Settings, job: Job, prompt: str) -> list[str]:
    model = ["--model", settings.model] if settings.model else []
    if settings.runtime == "claude":
        iso = claude_isolation_args(persist_session=False) if settings.isolated else []
        # --add-dir takes several values, so a flag has to follow it.
        return ["claude", "--permission-mode", "auto", *iso, "--add-dir", str(job.folder), *model, "-p", prompt]
    if settings.isolated:
        raise ShiftsError("--isolated is currently supported for --runtime claude only")
    # Codex's sandbox has no network by default, and a commit in a worktree writes
    # to the main checkout's git directory. Read-only jobs commit nothing.
    sandbox = [
        "--sandbox",
        "workspace-write",
        "-c",
        "sandbox_workspace_write.network_access=true",
        "-c",
        'approval_policy="never"',
    ]
    git_dir = [] if job.name in READ_ONLY_JOBS else ["--add-dir", str(common_dir(settings.checkout))]
    return ["codex", "exec", *sandbox, "--add-dir", str(job.folder), *git_dir, *model, "--", prompt]


def prompt_for(job: Job) -> str:
    facts = "\n".join(f"- {key}: {value}" for key, value in {**job.facts, "result": job.result}.items())
    if job.name in REVIEW_JOBS:
        seat = job.facts.get("seat", "reviewer")
        return f"{fetch_agent(seat)}\n---\n\n{fetch_skill('nightshift')}\n---\n\nYour job is **{job.name}**.\n\n{facts}\n"
    return f"{fetch_skill('nightshift')}\n---\n\nYour job is **{job.name}**.\n\n{facts}\n"


def run(settings: Settings, job: Job) -> dict:
    """Run the job to its end and return its validated result."""
    job.result.unlink(missing_ok=True)
    minutes = MINUTES[job.name]
    done = proc.run(
        command(settings, job, prompt_for(job)),
        job.cwd,
        minutes * 60,
        log=job.log,
        extra_env=no_push_env(),
    )
    if done.timed_out:
        raise JobError(f"the {job.name} worker ran longer than {minutes} minutes")
    if done.code:
        raise JobError(f"the {job.name} worker exited {done.code}")
    return read_result(job)


def _read_review_result(job: Job, result: object) -> dict:
    if not isinstance(result, dict):
        raise JobError(f"the {job.name} worker reported an unknown verdict: None")
    verdict = result.get("verdict")
    if verdict not in REVIEW_VERDICTS:
        raise JobError(f"the {job.name} worker reported an unknown verdict: {verdict!r}")
    for key in ("blocking", "minors"):
        items = result.get(key)
        if not isinstance(items, list) or not all(isinstance(item, str) and item.strip() for item in items):
            raise JobError(f"the {job.name} worker reported invalid `{key}` list")
    if verdict == "pass" and result["blocking"]:
        raise JobError(f"the {job.name} worker reported `pass` with blocking findings")
    if verdict == "needs-fixes" and not result["blocking"]:
        raise JobError(f"the {job.name} worker reported `needs-fixes` without blocking findings")
    return result


def read_result(job: Job) -> dict:
    try:
        result = json.loads(job.result.read_text(encoding="utf-8"))
    except (OSError, ValueError) as error:
        raise JobError(f"the {job.name} worker left no readable result") from error
    if job.name in REVIEW_JOBS:
        return _read_review_result(job, result)
    outcome = result.get("outcome") if isinstance(result, dict) else None
    fields = RESULTS[job.name].get(outcome) if isinstance(outcome, str) else None
    if fields is None:
        raise JobError(f"the {job.name} worker reported an unknown outcome: {outcome!r}")
    for key in fields:
        if not isinstance(result.get(key), str) or not result[key].strip():
            raise JobError(f"the {job.name} worker reported `{outcome}` without `{key}`")
    return result
