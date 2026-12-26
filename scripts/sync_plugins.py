#!/usr/bin/env python3
"""Copy what each Claude Code plugin needs into it, so it installs on its own.

`claude plugin install` copies only the plugin's own directory. The canonical
files stay at the repo root; edit those, then run this. With `--check`, report
any copy that has drifted and change nothing.
"""

from __future__ import annotations

import argparse
import shutil
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
COMPOSER = (
    "LICENSE",
    "bin/shifts-fetch",
    "shifts_lib/__init__.py",
    "shifts_lib/fetch.py",
    "shifts_lib/frontmatter.py",
    "shifts_lib/resolve.py",
    "core/agents/*.md",
    "core/templates/*.md",
)
# Plugin -> glob patterns of the files it carries, relative to the repo root.
PLUGINS = {
    "dayshift": (
        *COMPOSER,
        "bin/dayshift",
        "shifts_lib/claude_iso.py",
        "shifts_lib/dayshift_cli.py",
        "core/skills/init.md",
        "core/skills/plan.md",
        "core/skills/build.md",
        "core/skills/review.md",
    ),
    "nightshift": (
        *COMPOSER,
        "bin/nightshift",
        "shifts_lib/claude_iso.py",
        "shifts_lib/proc.py",
        "shifts_lib/nightshift_*.py",
        "core/skills/nightshift.md",
        "trackers/*.md",
    ),
}
# Everything under these belongs to this script. A file it did not put there is drift.
OWNED = ("LICENSE", "bin", "shifts_lib", "core", "trackers")


class SyncError(Exception):
    """A source file is missing."""


def wanted(root: Path, plugin: str) -> dict[Path, Path]:
    """Each vendored path in `plugin` and the canonical file it copies."""
    files = {}
    for pattern in PLUGINS[plugin]:
        sources = [path for path in root.glob(pattern) if path.is_file()]
        if not sources:
            raise SyncError(f"nothing matches {pattern}, which the {plugin} plugin needs")
        for source in sources:
            files[root / "plugins" / plugin / source.relative_to(root)] = source
    return files


def present(root: Path, plugin: str) -> set[Path]:
    """Every file or link now in the directories this script owns."""
    found = set()
    for name in OWNED:
        path = root / "plugins" / plugin / name
        entries = [path] if path.is_symlink() or path.is_file() else path.rglob("*")
        found.update(p for p in entries if (p.is_symlink() or p.is_file()) and "__pycache__" not in p.parts)
    return found


def same(copy: Path, source: Path) -> bool:
    return (
        copy.is_file()
        and not copy.is_symlink()
        and copy.read_bytes() == source.read_bytes()
        and bool(copy.stat().st_mode & 0o100) == bool(source.stat().st_mode & 0o100)
    )


def drift(root: Path) -> list[tuple[str, Path, Path | None]]:
    """What a sync would change: `(why, copy, source)`, with no source for a stale file."""
    changes: list[tuple[str, Path, Path | None]] = []
    for plugin in PLUGINS:
        files, found = wanted(root, plugin), present(root, plugin)
        changes += [("stale", path, None) for path in sorted(found - set(files))]
        for copy, source in sorted(files.items()):
            if not same(copy, source):
                changes.append(("differs" if copy in found else "missing", copy, source))
    return changes


def apply(changes: list[tuple[str, Path, Path | None]]) -> None:
    for _, copy, source in changes:
        copy.unlink(missing_ok=True)
        if source:
            copy.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(source, copy)


def main(argv: list[str] | None = None, root: Path = ROOT) -> int:
    parser = argparse.ArgumentParser(prog="sync_plugins.py", description=__doc__.split("\n\n")[0])
    parser.add_argument("--check", action="store_true", help="report drift and exit 1; change nothing")
    args = parser.parse_args(argv)
    try:
        changes = drift(root)
        if not args.check:
            apply(changes)
    except (SyncError, OSError) as error:
        print(f"sync_plugins.py: {error}", file=sys.stderr)
        return 1
    for why, copy, source in changes:
        verb = why if args.check else ("updated" if source else "removed")
        print(f"{verb:8} {copy.relative_to(root)}", file=sys.stderr if args.check else sys.stdout)
    if args.check and changes:
        print("sync_plugins.py: run scripts/sync_plugins.py and commit the result", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
