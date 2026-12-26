"""One issue's way through a run: classify it, then build, check, and publish it."""

from __future__ import annotations

import json
from dataclasses import dataclass
from pathlib import Path

from shifts_lib import ShiftsError, nightshift_agent, nightshift_ci, nightshift_git, nightshift_trust
from shifts_lib.nightshift_agent import Job, JobError
from shifts_lib.nightshift_gh import PR_LABEL, GitHub
from shifts_lib.nightshift_model import DECISION, DRAFT, FAILED, READY, SKIPPED, Settings, Unit, normalize_area
from shifts_lib.nightshift_verify import run_verifier


@dataclass(frozen=True)
class Context:
    """What every unit in a run shares, settled during preflight."""

    settings: Settings
    github: GitHub
    run_dir: Path
    run_id: str
    base: str
    base_sha: str
    base_tree: Path
    verifier: str
    expect_ci: bool

    def folder(self, unit: Unit) -> Path:
        return self.run_dir / f"issue-{unit.number}"


def guarded(step, context: Context, unit: Unit) -> None:
    """Run one step. Whatever goes wrong ends this unit and no other."""
    try:
        step(context, unit)
    except Exception as error:  # noqa: BLE001 - the report is where it surfaces
        reason = str(error) if isinstance(error, ShiftsError) else f"internal error: {error!r}"
        unit.finish(DRAFT if unit.pr_url else FAILED, reason)


# --- classify -------------------------------------------------------------


def classify(context: Context, unit: Unit) -> None:
    """Settle the unit's area, or hand it back. A fixable unit stays queued."""
    folder = context.folder(unit)
    folder.mkdir(parents=True)
    verdict = nightshift_trust.inspect(context.github, unit.number)
    if verdict.gone:
        unit.finish(SKIPPED, verdict.gone)
        return
    if verdict.problem:
        _hand_back(context, unit, verdict.problem)
        return
    unit.title = verdict.issue["title"]
    (folder / "issue.json").write_text(json.dumps(verdict.issue, indent=2, ensure_ascii=False), encoding="utf-8")
    facts = {"issue": str(folder / "issue.json"), "base": f"{context.base} at {context.base_sha}"}
    result = nightshift_agent.run(context.settings, Job("classify", context.base_tree, folder, facts))
    if result["outcome"] == "needs-decision":
        _hand_back(context, unit, result["reason"])
    else:
        unit.area = normalize_area(result["area"], context.base_tree)


def _hand_back(context: Context, unit: Unit, question: str) -> None:
    try:
        context.github.hand_back(unit.number, question, context.folder(unit) / "question.md")
    except ShiftsError as error:
        unit.notes.append(f"could not hand the issue back on GitHub: {error}")
    unit.finish(DECISION, question)


# --- build ----------------------------------------------------------------


def build(context: Context, unit: Unit) -> None:
    folder = context.folder(unit)
    slug = f"{unit.number}-{nightshift_git.slugify(unit.title)}"
    path = context.run_dir / slug
    wanted = f"nightshift/{context.run_id[:8]}-{slug}"
    unit.branch = nightshift_git.add_worktree(context.settings.checkout, path, wanted, context.base_sha)
    unit.worktree = path

    facts = {
        "issue": str(folder / "issue.json"),
        "branch": unit.branch,
        "base": context.base_sha,
        "verifier": f"`{context.verifier}`",
    }
    try:
        result = nightshift_agent.run(context.settings, Job("build", path, folder, facts))
    except JobError as error:
        result = {"outcome": "failed", "reason": str(error)}
    if result["outcome"] == "needs-decision":
        _hand_back(context, unit, result["reason"])
        return
    unit.review = result.get("review", unit.review)

    problem = nightshift_git.tree_problem(path, unit.branch, context.base_sha)
    if problem:
        raise ShiftsError(problem)
    if nightshift_git.head(path) == context.base_sha:
        raise ShiftsError(result.get("reason") or "the worker reported success but committed nothing")

    blockers = [result["reason"]] if result["outcome"] == "failed" else []
    if unit.review != "pass":
        blockers.append(f"review: {unit.review}")
    blockers += _check(context, unit)
    _publish(context, unit, result, blockers)
    if not blockers:
        blockers += _wait_for_ci(context, unit, facts)
    _conclude(context, unit, result, blockers)


def _check(context: Context, unit: Unit) -> list[str]:
    """Verify exactly what is committed, with the command recorded on the base branch."""
    if not nightshift_git.is_clean(unit.worktree):
        return ["the worker left uncommitted changes, so the verifier could not judge the commit"]
    problem = run_verifier(context.verifier, unit.worktree, context.folder(unit) / "verifier.log")
    return [problem] if problem else []


def _publish(context: Context, unit: Unit, result: dict, blockers: list[str]) -> None:
    unit.pushed = nightshift_git.push(unit.worktree, unit.branch)
    body = _write_body(context, unit, result, blockers or ["waiting for CI"])
    try:
        unit.pr_url = context.github.create_draft(context.base, unit.branch, unit.title, body)
    except ShiftsError as error:
        raise ShiftsError(f"{unit.branch} was pushed, but its PR could not be opened: {error}") from error
    try:
        context.github.swap_label(unit.number, PR_LABEL)
    except ShiftsError as error:
        unit.notes.append(f"could not swap the label, so closing the PR would queue the issue again: {error}")


def _wait_for_ci(context: Context, unit: Unit, facts: dict[str, str]) -> list[str]:
    """Wait for CI, with one attempt to fix a failure. Returns what still blocks."""
    ci = nightshift_ci.wait(context.github, unit.pr_url, unit.pushed, context.expect_ci)
    unit.ci = ci.state
    if ci.state == nightshift_ci.FAILED:
        facts = {**facts, "pr": unit.pr_url, "failed checks": ci.detail}
        try:
            job = Job("fix-ci", unit.worktree, context.folder(unit), facts)
            fix = nightshift_agent.run(context.settings, job)
        except JobError as error:
            fix = {"outcome": "failed", "reason": str(error)}
        if fix["outcome"] == "failed":
            return [f"CI failed ({ci.detail}) and was not fixed: {fix['reason']}"]
        problem = nightshift_git.tree_problem(unit.worktree, unit.branch, unit.pushed)
        if problem or nightshift_git.head(unit.worktree) == unit.pushed:
            return [f"CI failed ({ci.detail}): {problem or 'the fix committed nothing'}"]
        blockers = _check(context, unit)
        unit.pushed = nightshift_git.push(unit.worktree, unit.branch)
        unit.notes.append("the CI fix was made after the review and has not been reviewed")
        if blockers:
            unit.ci = "not run on the fix"
            return blockers
        ci = nightshift_ci.wait(context.github, unit.pr_url, unit.pushed, context.expect_ci)
        unit.ci = f"{ci.state} after one fix"
    if ci.state in (nightshift_ci.PASSED, nightshift_ci.NONE):
        return []
    return [f"CI {ci.state}: {ci.detail}"]


def _conclude(context: Context, unit: Unit, result: dict, blockers: list[str]) -> None:
    try:
        context.github.edit_body(unit.pr_url, _write_body(context, unit, result, blockers))
    except ShiftsError as error:
        unit.notes.append(f"the PR body is out of date: {error}")
    if blockers:
        unit.finish(DRAFT, "; ".join(blockers))
        return
    context.github.mark_ready(unit.pr_url)
    unit.finish(READY, result["summary"])


def _write_body(context: Context, unit: Unit, result: dict, blockers: list[str]) -> Path:
    """The PR body. `## Contract` is where `/dayshift:review` looks for the contract."""
    sections = [f"Closes #{unit.number}"]
    if result.get("summary"):
        sections.append(result["summary"].strip())
    contract = result.get("contract") or "The issue, as it was when nightshift started."
    sections.append(f"## Contract\n\n{contract.strip()}")
    checks = [f"- Verifier: `{context.verifier}`", f"- Review: {unit.review}", f"- CI: {unit.ci}"]
    checks += [f"- Note: {note}" for note in unit.notes]
    sections.append("## Checks\n\n" + "\n".join(checks))
    if result.get("review_notes"):
        sections.append(f"## Review notes\n\n{result['review_notes']}")
    if blockers:
        sections.append("## Why this is a draft\n\n" + "\n".join(f"- {blocker}" for blocker in blockers))
    path = context.folder(unit) / "pr-body.md"
    path.write_text("\n\n".join(sections) + "\n", encoding="utf-8")
    return path
