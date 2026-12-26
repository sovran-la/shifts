"""PR title, body rendering, publishing, and finalization for a Nightshift unit."""

from __future__ import annotations

from pathlib import Path

from shifts_lib import ShiftsError, nightshift_git
from shifts_lib.nightshift_gh import PR_LABEL
from shifts_lib.nightshift_model import DRAFT, READY, Unit


def write_body(
    folder: Path,
    verifier: str,
    unit: Unit,
    result: dict,
    blockers: list[str],
    covered: list[str],
    todo_deleted: bool,
) -> Path:
    """The PR body. `## Contract` is where `/dayshift:review` looks for the contract."""
    if unit.is_todo:
        verb = "Resolves" if (unit.kind == "todo-bug" or todo_deleted) else "Updates"
        sections = [f"{verb} {unit.todo_path}"]
    else:
        sections = [f"Closes #{unit.number}"]
    if result.get("summary"):
        sections.append(result["summary"].strip())
    if covered:
        sections.append("## Covered statements\n\n" + "\n".join(f'- Covers: "{stmt}"' for stmt in covered))
    fallback = (
        f"The todo at `{unit.todo_path}`, as it was when nightshift started."
        if unit.is_todo
        else "The issue, as it was when nightshift started."
    )
    contract = result.get("contract") or fallback
    sections.append(f"## Contract\n\n{contract.strip()}")
    checks = [f"- Verifier: `{verifier}`", f"- Review: {unit.review}", f"- CI: {unit.ci}"]
    checks += [f"- Note: {note}" for note in unit.notes]
    sections.append("## Checks\n\n" + "\n".join(checks))
    if result.get("review_notes"):
        sections.append(f"## Review notes\n\n{result['review_notes']}")
    if blockers:
        sections.append("## Why this is a draft\n\n" + "\n".join(f"- {blocker}" for blocker in blockers))
    path = folder / "pr-body.md"
    path.write_text("\n\n".join(sections) + "\n", encoding="utf-8")
    return path


def publish(context, unit: Unit, result: dict, blockers: list[str], covered: list[str], todo_deleted: bool) -> None:
    unit.pushed = nightshift_git.push(unit.worktree, unit.branch)
    body = write_body(
        context.folder(unit), context.verifier, unit, result, blockers or ["waiting for CI"], covered, todo_deleted
    )
    title = unit.title
    if unit.is_todo and not title.startswith("Nightshift:"):
        title = f"Nightshift: {title}"
    try:
        unit.pr_url = context.github.create_draft(context.base, unit.branch, title, body)
    except ShiftsError as error:
        raise ShiftsError(f"{unit.branch} was pushed, but its PR could not be opened: {error}") from error
    if not unit.is_todo:
        try:
            context.github.swap_label(unit.number, PR_LABEL)
        except ShiftsError as error:
            unit.notes.append(f"could not swap the label, so closing the PR would queue the issue again: {error}")


def conclude(context, unit: Unit, result: dict, blockers: list[str], covered: list[str], todo_deleted: bool) -> None:
    try:
        body = write_body(context.folder(unit), context.verifier, unit, result, blockers, covered, todo_deleted)
        context.github.edit_body(unit.pr_url, body)
    except ShiftsError as error:
        unit.notes.append(f"the PR body is out of date: {error}")
    if blockers:
        unit.finish(DRAFT, "; ".join(blockers))
        return
    context.github.mark_ready(unit.pr_url)
    unit.finish(READY, result["summary"])
