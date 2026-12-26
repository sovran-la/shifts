"""Handing one job to one agent process, and reading back its result file."""

from __future__ import annotations

import json
from dataclasses import dataclass
from pathlib import Path

from shifts_lib import ShiftsError, proc
from shifts_lib.fetch import FETCH, fetch_skill
from shifts_lib.nightshift_git import common_dir
from shifts_lib.nightshift_model import Settings

RUNTIMES = ("claude", "codex")
MINUTES = {"classify": 20, "build": 180, "fix-ci": 60}

# Job -> outcome -> the text fields that outcome has to come with.
RESULTS = {
    "classify": {"fixable": ("area",), "needs-decision": ("reason",)},
    "build": {
        "built": ("contract", "summary", "review"),
        "needs-decision": ("reason",),
        "failed": ("reason",),
    },
    "fix-ci": {"built": ("summary",), "failed": ("reason",)},
}
REVIEWS = ("pass", "blocked", "not run")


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


def command(settings: Settings, job: Job, prompt: str) -> list[str]:
    model = ["--model", settings.model] if settings.model else []
    if settings.runtime == "claude":
        # --add-dir takes several values, so a flag has to follow it.
        return ["claude", "--permission-mode", "auto", "--add-dir", str(job.folder), *model, "-p", prompt]
    # Codex's sandbox has no network by default, and a commit in a worktree writes
    # to the main checkout's git directory. Classifying commits nothing.
    sandbox = [
        "--sandbox",
        "workspace-write",
        "-c",
        "sandbox_workspace_write.network_access=true",
        "-c",
        'approval_policy="never"',
    ]
    git_dir = [] if job.name == "classify" else ["--add-dir", str(common_dir(settings.checkout))]
    return ["codex", "exec", *sandbox, "--add-dir", str(job.folder), *git_dir, *model, "--", prompt]


def prompt_for(job: Job) -> str:
    facts = "\n".join(f"- {key}: {value}" for key, value in {**job.facts, "result": job.result}.items())
    return f"{fetch_skill('nightshift')}\n---\n\nYour job is **{job.name}**.\n\n{facts}\n"


def run(settings: Settings, job: Job) -> dict:
    """Run the job to its end and return its validated result."""
    job.result.unlink(missing_ok=True)
    minutes = MINUTES[job.name]
    done = proc.run(command(settings, job, prompt_for(job)), job.cwd, minutes * 60, log=job.log)
    if done.timed_out:
        raise JobError(f"the {job.name} worker ran longer than {minutes} minutes")
    if done.code:
        raise JobError(f"the {job.name} worker exited {done.code}")
    return read_result(job)


def read_result(job: Job) -> dict:
    try:
        result = json.loads(job.result.read_text(encoding="utf-8"))
    except (OSError, ValueError) as error:
        raise JobError(f"the {job.name} worker left no readable result") from error
    outcome = result.get("outcome") if isinstance(result, dict) else None
    fields = RESULTS[job.name].get(outcome) if isinstance(outcome, str) else None
    if fields is None:
        raise JobError(f"the {job.name} worker reported an unknown outcome: {outcome!r}")
    for key in fields:
        if not isinstance(result.get(key), str) or not result[key].strip():
            raise JobError(f"the {job.name} worker reported `{outcome}` without `{key}`")
    if "review" in fields and result["review"] not in REVIEWS:
        raise JobError(f"the {job.name} worker reported an unknown review: {result['review']!r}")
    return result
