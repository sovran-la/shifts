"""Spec-area discovery and `docs/todo/` queue handling for Nightshift."""

from __future__ import annotations

import re
from pathlib import Path

from shifts_lib.nightshift_model import NO_AREA_SPEC, SKIPPED, Unit
from shifts_lib.nightshift_pr import apply_pr_file_dedup, extract_covered_statements, find_covering_pr
from shifts_lib.nightshift_state import TodoState, content_sha256

__all__ = [
    "TRACKERS",
    "UNTESTED_SUFFIX",
    "apply_pr_file_dedup",
    "check_bug_todo_unattended",
    "check_todo_cleanup",
    "discover_areas",
    "extract_covered_statements",
    "extract_title",
    "find_covering_pr",
    "list_todo_files",
    "load_queue",
    "match_area",
    "parse_bug_fields",
    "parse_untested_items",
    "todo_payload",
]

TRACKERS = ("auto", "issues", "todo")
UNTESTED_SUFFIX = "-untested.md"

_HTML_COMMENT = re.compile(r"<!--.*?-->", re.DOTALL)
_HEADING = re.compile(r"^\s*#\s+(.+?)\s*$")
_FIELD = re.compile(r"^\s*-\s*\*\*([^*]+?)\*\*:?\s*(.*)$")
_UNTESTED_ITEM = re.compile(r'^\s*-\s*"(.+)"\s*$')


def discover_areas(root: Path) -> list[str]:
    """Canonical spec area names from `docs/specs/<area>.md`, excluding `SPEC.md`."""
    specs_dir = root / "docs" / "specs"
    if not specs_dir.is_dir():
        return []
    return sorted(
        path.stem
        for path in specs_dir.glob("*.md")
        if path.is_file() and path.name.lower() != "spec.md" and path.stem
    )


def match_area(filename: str, areas: list[str] | tuple[str, ...]) -> str:
    """Match a `docs/todo/` filename to the longest canonical spec area, or `no-area-spec`."""
    if not filename.endswith(".md"):
        return NO_AREA_SPEC
    if filename.endswith(UNTESTED_SUFFIX):
        stem = filename[: -len(UNTESTED_SUFFIX)]
        return stem if stem in areas else NO_AREA_SPEC
    stem = filename[: -len(".md")]
    for area in sorted(areas, key=lambda name: (-len(name), name)):
        if stem.startswith(f"{area}-") and len(stem) > len(area) + 1:
            return area
    return NO_AREA_SPEC


def list_todo_files(root: Path) -> list[Path]:
    """Markdown todo files directly under `docs/todo/`, sorted deterministically."""
    todo_dir = root / "docs" / "todo"
    if not todo_dir.is_dir():
        return []
    return sorted(
        path
        for path in todo_dir.glob("*.md")
        if path.is_file() and not path.name.startswith(".")
    )


def _strip_comments(text: str) -> str:
    return _HTML_COMMENT.sub("", text)


def extract_title(text: str) -> str:
    for line in _strip_comments(text).splitlines():
        found = _HEADING.match(line)
        if found:
            return found.group(1).strip()
    return ""


def parse_bug_fields(text: str) -> dict[str, str]:
    """Parse `- **Field:** value` entries from a bug todo markdown file."""
    fields: dict[str, str] = {}
    for line in _strip_comments(text).splitlines():
        found = _FIELD.match(line)
        if not found:
            continue
        key = " ".join(found.group(1).strip().rstrip(":").lower().split())
        fields[key] = found.group(2).strip()
    return fields


def _unquote(value: str) -> str:
    text = value.strip()
    if len(text) >= 2 and text[0] == text[-1] and text[0] in ("`", '"', "'"):
        return text[1:-1].strip()
    return re.sub(r"^`([^`]+)`", r"\1", text).strip()


def check_bug_todo_unattended(fields: dict[str, str], rel_path: str) -> str | None:
    """Return a decision reason if deterministic unattended-fix checks fail, else None."""
    intended = _unquote(fields.get("what was intended", ""))
    if (
        not intended
        or re.match(r"^(?:undecided|tbd|unknown)(?:\b|$)", intended, re.IGNORECASE)
        or (intended.startswith("<") and intended.endswith(">"))
    ):
        shown = intended or "missing"
        return f"`What was intended` is `{shown}` in {rel_path}; state the intended behavior before unattended fixes."

    callers = _unquote(fields.get("callers could depend on the current behavior", ""))
    if not re.match(r"^no(?:\b|$)", callers, re.IGNORECASE):
        shown = callers or "missing"
        return (
            f"`Callers could depend on the current behavior` is `{shown}` in {rel_path}; "
            "unattended fixes require `No` so Nightshift never guesses breaking changes."
        )
    return None


def parse_untested_items(text: str) -> list[str]:
    """Extract verbatim `- \"<statement>\"` items from an `-untested.md` file."""
    items: list[str] = []
    for line in _strip_comments(text).splitlines():
        found = _UNTESTED_ITEM.match(line)
        if found:
            statement = found.group(1).strip()
            if statement:
                items.append(statement)
    return items


def _cached_skip_detail(cached: dict, rel_path: str) -> str:
    reason = cached.get("reason") or cached["outcome"]
    return f"unchanged since previous {cached['outcome']} ({reason}); edit {rel_path} to retry"


def load_queue(
    base_tree: Path,
    spec_areas: list[str] | tuple[str, ...],
    prs: list[dict],
    todo_state: TodoState | None = None,
) -> list[Unit]:
    """Read `docs/todo/*.md` on `base_tree` into Units, skipping covered or cached-unchanged work."""
    covered_map = extract_covered_statements(prs)
    units: list[Unit] = []
    for index, path in enumerate(list_todo_files(base_tree), start=1):
        rel_path = f"docs/todo/{path.name}"
        area = match_area(path.name, spec_areas)
        spec_path = f"docs/specs/{area}.md" if area != NO_AREA_SPEC else ""
        raw = path.read_text(encoding="utf-8")
        sha = content_sha256(raw)
        is_untested = path.name.endswith(UNTESTED_SUFFIX)
        covering = find_covering_pr(prs, rel_path, allow_partial=is_untested)
        cached = todo_state.lookup(rel_path, sha) if todo_state else None

        if is_untested:
            title = extract_title(raw) or f"Untested: {area}"
            statements = parse_untested_items(raw)
            unit = Unit(
                number=index,
                title=title,
                area=area,
                kind="todo-untested",
                todo_path=rel_path,
                todo_slug=path.stem,
                spec_path=spec_path,
                raw_body=raw,
                todo_sha256=sha,
            )
            if covering:
                unit.finish(SKIPPED, f"an open PR already covers it: {covering['url']}")
            elif not statements:
                unit.finish(SKIPPED, "no untested statements found")
            elif cached:
                unit.finish(SKIPPED, _cached_skip_detail(cached, rel_path))
            else:
                uncovered = [stmt for stmt in statements if stmt not in covered_map]
                already = [(stmt, covered_map[stmt]) for stmt in statements if stmt in covered_map]
                if not uncovered:
                    urls = ", ".join(sorted({url for _, url in already if url}))
                    unit.finish(SKIPPED, f"all statements are already covered by open PRs: {urls}")
                else:
                    unit.statements = uncovered
                    if already:
                        unit.notes.append(f"skipped {len(already)} statement(s) already covered by open PR(s)")
            units.append(unit)
            continue

        title = extract_title(raw) or path.stem
        fields = parse_bug_fields(raw)
        blocker = check_bug_todo_unattended(fields, rel_path)
        unit = Unit(
            number=index,
            title=title,
            area=area,
            kind="todo-bug",
            todo_path=rel_path,
            todo_slug=path.stem,
            spec_path=spec_path,
            raw_body=raw,
            decision_reason=blocker or "",
            todo_sha256=sha,
        )
        if covering:
            unit.finish(SKIPPED, f"an open PR already covers it: {covering['url']}")
        elif cached:
            unit.finish(SKIPPED, _cached_skip_detail(cached, rel_path))
        units.append(unit)
    return units


def todo_payload(unit: Unit, all_units: list[Unit]) -> dict:
    """Structured JSON passed to workers for a `docs/todo/` unit."""
    siblings = [
        other.todo_path
        for other in all_units
        if other.is_todo and other.todo_path != unit.todo_path and other.area == unit.area
    ]
    return {
        "kind": unit.kind,
        "path": unit.todo_path,
        "title": unit.title,
        "area": unit.area,
        "spec_path": unit.spec_path,
        "body": unit.raw_body,
        "statements": list(unit.statements),
        "sibling_todos": siblings,
    }


def check_todo_cleanup(unit: Unit) -> tuple[list[str], list[str], bool]:
    """Verify todo cleanup on `unit.worktree`. Returns `(blockers, covered_statements, deleted)`."""
    target = unit.worktree / unit.todo_path
    deleted = not target.exists()
    if unit.kind == "todo-bug":
        blockers = [] if deleted else [f"the fix commit did not delete {unit.todo_path}"]
        return blockers, [], deleted
    if deleted:
        return [], list(unit.statements), True
    remaining = parse_untested_items(target.read_text(encoding="utf-8"))
    remaining_set = set(remaining)
    covered = [stmt for stmt in unit.statements if stmt not in remaining_set]
    blockers: list[str] = []
    if not covered:
        blockers.append(f"the fix commit did not remove any covered statement from {unit.todo_path}")
    if not remaining:
        blockers.append(f"{unit.todo_path} has no statements left and should be deleted")
    return blockers, covered, False
