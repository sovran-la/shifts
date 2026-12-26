"""PR title, body rendering, open-PR dedup, publishing, and finalization for a Nightshift unit."""

from __future__ import annotations

import re
from collections.abc import Iterable
from pathlib import Path

from shifts_lib import ShiftsError, nightshift_git
from shifts_lib.nightshift_gh import PR_LABEL
from shifts_lib.nightshift_model import DRAFT, QUEUED, READY, SKIPPED, Unit, normalize_area

_COVERS_LINE = re.compile(r'^\s*-\s*Covers:\s*"(.+)"\s*$', re.MULTILINE)
_AREA_LINE = re.compile(r"^\s*(?:-\s*)?Area:\s*`?([^`\r\n]+?)`?\s*$", re.MULTILINE | re.IGNORECASE)


def extract_open_pr_areas(
    prs: list[dict],
    root: Path,
    spec_areas: Iterable[str] = (),
) -> list[tuple[str, str]]:
    """Extract `(normalized_area, pr_owner)` pairs from open `nightshift/*` PR bodies."""
    busy: list[tuple[str, str]] = []
    for pr in prs:
        head = pr.get("headRefName") or ""
        if not head.startswith("nightshift/"):
            continue
        match = _AREA_LINE.search(pr.get("body") or "")
        if not match:
            continue
        area = normalize_area(match.group(1), root, spec_areas)
        ref = pr.get("url") or f"PR #{pr.get('number', '?')}"
        busy.append((area, f"open PR {ref}"))
    return busy


def extract_covered_statements(prs: list[dict]) -> dict[str, str]:
    """Map exact statement text -> open PR URL for `- Covers: \"<statement>\"` lines."""
    covered: dict[str, str] = {}
    for pr in prs:
        body = pr.get("body") or ""
        url = pr.get("url") or ""
        for statement in _COVERS_LINE.findall(body):
            text = statement.strip()
            if text and text not in covered:
                covered[text] = url
    return covered


def _pr_deletes_path(pr: dict, rel_path: str, *, allow_partial: bool = False) -> bool:
    for entry in pr.get("files") or []:
        if isinstance(entry, str):
            if not allow_partial and entry == rel_path:
                return True
            continue
        if not isinstance(entry, dict) or entry.get("path") != rel_path:
            continue
        status = str(entry.get("status") or entry.get("changeType") or "").lower()
        if status in ("deleted", "removed"):
            return True
        if not status and not allow_partial:
            adds, dels = entry.get("additions"), entry.get("deletions")
            if (adds is None and dels is None) or (adds == 0 and (dels is None or dels > 0)):
                return True
    return False


def find_covering_pr(prs: list[dict], rel_path: str, *, allow_partial: bool = False) -> dict | None:
    """Return an open PR that already deletes or fully resolves `rel_path`, if any."""
    escaped = re.escape(rel_path)
    explicit = re.compile(rf"(?:\b(?:resolves|closes|fixes)\s+|todo:\s*)`?{escaped}`?(?![\w./-])", re.IGNORECASE)
    token = re.compile(rf"(?<![\w./-]){escaped}(?![\w./-])")
    for pr in prs:
        if _pr_deletes_path(pr, rel_path, allow_partial=allow_partial):
            return pr
        body = pr.get("body") or ""
        title = pr.get("title") or ""
        head = pr.get("headRefName") or ""
        if explicit.search(body):
            return pr
        if not allow_partial and (
            (title.startswith("Nightshift:") or head.startswith("nightshift/")) and token.search(f"{title}\n{body}")
        ):
            return pr
    return None


def apply_pr_file_dedup(units: list[Unit], prs: list[dict], files_by_number: dict[int, list]) -> None:
    """Skip still-queued todo units whose file is deleted by an open PR in `files_by_number`."""
    enriched = [
        {**pr, "files": files_by_number[pr["number"]]}
        for pr in prs
        if pr.get("number") in files_by_number
    ]
    if not enriched:
        return
    for unit in units:
        if unit.status != QUEUED or not unit.is_todo:
            continue
        allow_partial = unit.kind == "todo-untested"
        covering = next(
            (pr for pr in enriched if _pr_deletes_path(pr, unit.todo_path, allow_partial=allow_partial)),
            None,
        )
        if covering:
            unit.finish(SKIPPED, f"an open PR already covers it: {covering['url']}")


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
    if unit.area:
        sections.append(f"Area: {unit.area}")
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
