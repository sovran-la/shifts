"""Spec-area discovery and `docs/todo/` queue handling for Nightshift."""

from __future__ import annotations

import re
from pathlib import Path

from shifts_lib.nightshift_model import NO_AREA_SPEC, SKIPPED, Unit

TRACKERS = ("auto", "issues", "todo")
UNTESTED_SUFFIX = "-untested.md"

_HTML_COMMENT = re.compile(r"<!--.*?-->", re.DOTALL)
_HEADING = re.compile(r"^\s*#\s+(.+?)\s*$")
_FIELD = re.compile(r"^\s*-\s*\*\*([^*]+?)\*\*:?\s*(.*)$")
_UNTESTED_ITEM = re.compile(r'^\s*-\s*"(.+)"\s*$')
_COVERS_LINE = re.compile(r'^\s*-\s*Covers:\s*"(.+)"\s*$', re.MULTILINE)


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


def load_queue(base_tree: Path, spec_areas: list[str] | tuple[str, ...], prs: list[dict]) -> list[Unit]:
    """Read `docs/todo/*.md` on `base_tree` into Units, skipping work covered by open PRs."""
    covered_map = extract_covered_statements(prs)
    units: list[Unit] = []
    for index, path in enumerate(list_todo_files(base_tree), start=1):
        rel_path = f"docs/todo/{path.name}"
        area = match_area(path.name, spec_areas)
        spec_path = f"docs/specs/{area}.md" if area != NO_AREA_SPEC else ""
        raw = path.read_text(encoding="utf-8")
        is_untested = path.name.endswith(UNTESTED_SUFFIX)
        covering = find_covering_pr(prs, rel_path, allow_partial=is_untested)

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
            )
            if covering:
                unit.finish(SKIPPED, f"an open PR already covers it: {covering['url']}")
            elif not statements:
                unit.finish(SKIPPED, "no untested statements found")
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
        )
        if covering:
            unit.finish(SKIPPED, f"an open PR already covers it: {covering['url']}")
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
