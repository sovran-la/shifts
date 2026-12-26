"""What a nightshift run works on: its settings, its units, and how they batch."""

from __future__ import annotations

import posixpath
from collections.abc import Iterable
from dataclasses import dataclass, field
from pathlib import Path

# Where a unit ended up. The report has one section for each.
QUEUED = "queued"
SKIPPED = "skipped"
DEFERRED = "deferred"
DECISION = "needs-decision"
FAILED = "failed"
DRAFT = "draft"
READY = "ready"

TRACKERS = ("auto", "issues", "todo")
NO_AREA_SPEC = "no-area-spec"


@dataclass(frozen=True)
class Settings:
    checkout: Path
    state_dir: Path
    limit: int = 3
    max: int = 5
    base: str | None = None
    model: str | None = None
    runtime: str = "claude"
    tracker: str = "auto"


@dataclass
class Unit:
    """One issue or todo item and everything the report says about it."""

    number: int
    title: str
    url: str = ""
    status: str = QUEUED
    detail: str = "not reached in this run"
    area: str = "."
    branch: str = ""
    worktree: Path | None = None
    pushed: str = ""
    pr_url: str = ""
    review: str = "not run"
    ci: str = "not run"
    notes: list[str] = field(default_factory=list)
    kind: str = "issue"
    todo_path: str = ""
    todo_slug: str = ""
    spec_path: str = ""
    statements: list[str] = field(default_factory=list)
    raw_body: str = ""
    decision_reason: str = ""
    todo_sha256: str = ""
    stuck_labeled: bool = False

    @property
    def is_todo(self) -> bool:
        return self.kind != "issue"

    @property
    def display_id(self) -> str:
        return self.todo_path if self.is_todo else f"#{self.number}"

    def finish(self, status: str, detail: str) -> None:
        self.status, self.detail = status, detail


def normalize_area(area: str, root: Path, spec_areas: Iterable[str] = ()) -> str:
    """Canonical spec area if known, else the deepest existing path in `root`, else `.`.

    Two workers name areas separately, so only real spec areas or real paths can
    be compared. Falling back to a parent or `.` makes an area larger, which is
    the safe direction.
    """
    raw = area.strip()
    if raw == NO_AREA_SPEC:
        return NO_AREA_SPEC
    known = set(spec_areas)
    if known:
        if raw in known:
            return raw
        cleaned = raw.replace("\\", "/").removeprefix("./")
        if cleaned.startswith("docs/specs/"):
            stem = cleaned[len("docs/specs/") :].removesuffix(".md")
            if stem in known:
                return stem

    path = posixpath.normpath(raw.replace("\\", "/"))
    if path.startswith(("/", "..")):
        return "."
    while path != "." and not (root / path).exists():
        path = posixpath.dirname(path) or "."
    return path


def overlaps(one: str, other: str) -> bool:
    if one == "." or other == ".":
        return True
    if one == NO_AREA_SPEC or other == NO_AREA_SPEC:
        return one == other
    return f"{one}/".startswith(f"{other}/") or f"{other}/".startswith(f"{one}/")


def select_disjoint(units: list[Unit]) -> tuple[list[Unit], list[tuple[Unit, Unit]]]:
    """Select at most one unit per area for a single run.

    Returns `(selected, deferred)` where each deferred item is `(unit, blocker)`.
    """
    selected: list[Unit] = []
    deferred: list[tuple[Unit, Unit]] = []
    for unit in units:
        blocker = next((chosen for chosen in selected if overlaps(unit.area, chosen.area)), None)
        if blocker is not None:
            deferred.append((unit, blocker))
        else:
            selected.append(unit)
    return selected, deferred


def batches(units: list[Unit], limit: int) -> list[list[Unit]]:
    """Split `units` into batches of at most `limit`, with one writer to an area."""
    result: list[list[Unit]] = []
    for unit in units:
        for batch in result:
            if len(batch) < limit and not any(overlaps(unit.area, other.area) for other in batch):
                batch.append(unit)
                break
        else:
            result.append([unit])
    return result
