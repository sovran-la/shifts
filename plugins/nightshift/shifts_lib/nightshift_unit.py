"""One issue or todo item's way through a run: classify, build, check, and publish."""

from __future__ import annotations

import json
from dataclasses import dataclass, field
from pathlib import Path

from shifts_lib import (
    ShiftsError,
    nightshift_agent,
    nightshift_ci,
    nightshift_git,
    nightshift_pr,
    nightshift_todo,
    nightshift_trust,
)
from shifts_lib.nightshift_agent import Job, JobError
from shifts_lib.nightshift_gh import GitHub
from shifts_lib.nightshift_model import (
    DECISION,
    DRAFT,
    FAILED,
    NO_AREA_SPEC,
    SKIPPED,
    Settings,
    Unit,
    normalize_area,
)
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
    spec_areas: tuple[str, ...] = ()
    tracker: str = "issues"
    units: list[Unit] = field(default_factory=list)

    def folder(self, unit: Unit) -> Path:
        if unit.is_todo:
            return self.run_dir / f"todo-{unit.todo_slug}"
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
    if unit.is_todo:
        _classify_todo(context, unit, folder)
        return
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
    if context.spec_areas:
        facts["spec areas"] = ", ".join(context.spec_areas)
    result = nightshift_agent.run(context.settings, Job("classify", context.base_tree, folder, facts))
    if result["outcome"] == "needs-decision":
        _hand_back(context, unit, result["reason"])
    else:
        unit.area = normalize_area(result["area"], context.base_tree, context.spec_areas)


def _classify_todo(context: Context, unit: Unit, folder: Path) -> None:
    if unit.decision_reason:
        unit.finish(DECISION, unit.decision_reason)
        return
    payload = nightshift_todo.todo_payload(unit, context.units)
    (folder / "todo.json").write_text(json.dumps(payload, indent=2, ensure_ascii=False), encoding="utf-8")
    facts = {
        "tracker": "todo",
        "todo": str(folder / "todo.json"),
        "todo path": unit.todo_path,
        "area": unit.area,
        "base": f"{context.base} at {context.base_sha}",
    }
    if unit.spec_path:
        facts["spec"] = unit.spec_path
    if context.spec_areas:
        facts["spec areas"] = ", ".join(context.spec_areas)
    result = nightshift_agent.run(context.settings, Job("classify", context.base_tree, folder, facts))
    if result["outcome"] == "needs-decision":
        unit.finish(DECISION, result["reason"])
        return
    reported = normalize_area(result["area"], context.base_tree, context.spec_areas)
    if unit.area != NO_AREA_SPEC and reported in (".", NO_AREA_SPEC):
        unit.area = reported


def _hand_back(context: Context, unit: Unit, question: str) -> None:
    try:
        context.github.hand_back(unit.number, question, context.folder(unit) / "question.md")
    except ShiftsError as error:
        unit.notes.append(f"could not hand the issue back on GitHub: {error}")
    unit.finish(DECISION, question)


# --- build ----------------------------------------------------------------


def build(context: Context, unit: Unit) -> None:
    folder = context.folder(unit)
    if unit.is_todo:
        slug = nightshift_git.slugify(unit.todo_slug)
        path = context.run_dir / f"work-{unit.number}-{slug}"
    else:
        slug = f"{unit.number}-{nightshift_git.slugify(unit.title)}"
        path = context.run_dir / slug
    wanted = f"nightshift/{context.run_id[:8]}-{slug}"
    unit.branch = nightshift_git.add_worktree(context.settings.checkout, path, wanted, context.base_sha)
    unit.worktree = path

    facts = _build_facts(context, unit, folder)
    try:
        result = nightshift_agent.run(context.settings, Job("build", path, folder, facts))
    except JobError as error:
        result = {"outcome": "failed", "reason": str(error)}
    if result["outcome"] == "needs-decision":
        if unit.is_todo:
            unit.finish(DECISION, result["reason"])
        else:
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
    covered: list[str] = []
    todo_deleted = False
    if unit.is_todo:
        cleanup, covered, todo_deleted = nightshift_todo.check_todo_cleanup(unit)
        blockers += cleanup
    blockers += _check(context, unit)
    nightshift_pr.publish(context, unit, result, blockers, covered, todo_deleted)
    if not blockers:
        blockers += _wait_for_ci(context, unit, facts)
        if unit.is_todo:
            cleanup, covered, todo_deleted = nightshift_todo.check_todo_cleanup(unit)
            blockers += cleanup
    nightshift_pr.conclude(context, unit, result, blockers, covered, todo_deleted)


def _build_facts(context: Context, unit: Unit, folder: Path) -> dict[str, str]:
    if not unit.is_todo:
        return {
            "issue": str(folder / "issue.json"),
            "branch": unit.branch,
            "base": context.base_sha,
            "verifier": f"`{context.verifier}`",
        }
    facts = {
        "tracker": "todo",
        "todo": str(folder / "todo.json"),
        "todo path": unit.todo_path,
        "area": unit.area,
        "branch": unit.branch,
        "base": context.base_sha,
        "verifier": f"`{context.verifier}`",
    }
    if unit.spec_path:
        facts["spec"] = unit.spec_path
    return facts


def _check(context: Context, unit: Unit) -> list[str]:
    """Verify exactly what is committed, with the command recorded on the base branch."""
    if not nightshift_git.is_clean(unit.worktree):
        return ["the worker left uncommitted changes, so the verifier could not judge the commit"]
    problem = run_verifier(context.verifier, unit.worktree, context.folder(unit) / "verifier.log")
    return [problem] if problem else []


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
