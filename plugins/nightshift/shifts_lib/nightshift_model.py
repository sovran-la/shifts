"""What a nightshift run works on: its settings, its issues, and how they batch."""

from __future__ import annotations

import posixpath
from dataclasses import dataclass, field
from pathlib import Path

# Where an issue ended up. The report has one section for each.
QUEUED = "queued"
SKIPPED = "skipped"
DECISION = "needs-decision"
FAILED = "failed"
DRAFT = "draft"
READY = "ready"


@dataclass(frozen=True)
class Settings:
    checkout: Path
    state_dir: Path
    limit: int = 3
    max: int = 5
    base: str | None = None
    model: str | None = None
    runtime: str = "claude"


@dataclass
class Unit:
    """One issue and everything the report says about it."""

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

    def finish(self, status: str, detail: str) -> None:
        self.status, self.detail = status, detail


def normalize_area(area: str, root: Path) -> str:
    """The deepest part of `area` that exists in the repo, or `.` for all of it.

    Two workers name areas separately, so only real paths can be compared.
    Falling back to a parent makes an area larger, which is the safe direction.
    """
    path = posixpath.normpath(area.strip().replace("\\", "/"))
    if path.startswith(("/", "..")):
        return "."
    while path != "." and not (root / path).exists():
        path = posixpath.dirname(path) or "."
    return path


def overlaps(one: str, other: str) -> bool:
    return "." in (one, other) or f"{one}/".startswith(f"{other}/") or f"{other}/".startswith(f"{one}/")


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
