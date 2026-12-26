"""The morning report: written however the run went, never over an earlier one."""

from __future__ import annotations

import os
import re
import time
from pathlib import Path

from shifts_lib.nightshift_model import DECISION, DEFERRED, DRAFT, FAILED, QUEUED, READY, SKIPPED, Unit

HEADING = "# Nightshift "


def render(run_id: str, units: list[Unit], notes: list[str], problem: str | None) -> str:
    """The report's text. `problem` is why the run stopped early, if it did."""
    by = {status: [unit for unit in units if unit.status == status] for status in _LINES}
    counts = (
        f"{len(by[READY])} ready, {len(by[DRAFT]) + len(by[FAILED])} stuck, "
        f"{len(by[DECISION])} need a decision, "
        f"{len(by[DEFERRED]) + len(by[QUEUED]) + len(by[SKIPPED])} not run."
    )
    if not units and not problem:
        counts = "Nothing was queued."
    parts = [f"{HEADING}{run_id}", f"**Stopped early:** {problem}" if problem else "", counts]
    for title, statuses in (
        ("Ready to merge", (READY,)),
        ("Stuck", (DRAFT, FAILED)),
        ("Needs your decision", (DECISION,)),
        ("Deferred (area busy)", (DEFERRED,)),
        ("Not run", (SKIPPED, QUEUED)),
    ):
        lines = [_entry(unit) for status in statuses for unit in by[status]]
        if lines:
            parts.append(f"## {title}\n\n" + "\n".join(lines))
    if notes:
        parts.append("## Run notes\n\n" + "\n".join(f"- {note}" for note in notes))
    return "\n\n".join(filter(None, parts)) + "\n"


_LINES = {
    READY: "{unit.pr_url}. {detail} Review: {unit.review}. CI: {unit.ci}.",
    DRAFT: "{unit.pr_url}. {detail}",
    FAILED: "no PR, still queued. {detail}",
    DECISION: "{detail}",
    DEFERRED: "Deferred (area busy): {detail}",
    SKIPPED: "skipped: {detail}",
    QUEUED: "still queued: {detail}",
}


def _entry(unit: Unit) -> str:
    # An indented continuation keeps a long question inside its list item.
    detail = unit.detail.strip().replace("\n", "\n  ")
    label = f"{unit.todo_path} ({unit.title})" if unit.is_todo else f"#{unit.number} {unit.title}"
    if unit.status == FAILED and unit.stuck_labeled:
        body = f"no PR, labeled `nightshift-stuck` (re-add `nightshift` to retry). {detail}"
    elif unit.status == FAILED and unit.stuck_cached:
        body = f"no PR, cached as stuck (edit {unit.todo_path} to retry). {detail}"
    else:
        body = _LINES[unit.status].format(unit=unit, detail=detail)
    line = f"- {label} - {body}"
    return "\n".join([line, *(f"  - {note}" for note in unit.notes)])


def rotate(state_dir: Path) -> None:
    """File the last report under the id of the run that wrote it."""
    report = state_dir / "report.md"
    if not report.exists():
        return
    first = report.read_text(encoding="utf-8", errors="replace").split("\n", 1)[0]
    found = re.fullmatch(re.escape(HEADING) + r"([0-9A-Za-z-]+)\s*", first)
    written = time.strftime("%Y%m%d-%H%M%S", time.localtime(report.stat().st_mtime))
    name = f"report-{found[1] if found else f'unknown-{written}'}"
    folder = state_dir / "reports"
    folder.mkdir(exist_ok=True)
    target, copy = folder / f"{name}.md", 1
    while target.exists():
        copy += 1
        target = folder / f"{name}-{copy}.md"
    report.rename(target)


def write(state_dir: Path, text: str) -> Path:
    rotate(state_dir)
    report = state_dir / "report.md"
    draft = state_dir / "report.md.new"
    draft.write_text(text, encoding="utf-8")
    os.replace(draft, report)
    return report
