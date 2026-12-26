"""Persistent per-checkout state for `docs/todo/` poison-retry suppression."""

from __future__ import annotations

import hashlib
import json
import os
import threading
import time
from pathlib import Path

STATE_FILE = "todo_state.json"
TRANSIENT_FILE = "transient_failures.json"
CACHEABLE_OUTCOMES = ("needs-decision", "stuck")
TRANSIENT_STUCK_AFTER = 2


def content_sha256(text: str) -> str:
    """Hex SHA-256 of UTF-8 todo file contents."""
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


class TodoState:
    """Thread-safe cache of `needs-decision` and `stuck` todo outcomes keyed by path + SHA-256."""

    def __init__(self, path: Path, entries: dict[str, dict] | None = None):
        self.path = path
        self._entries: dict[str, dict] = dict(entries or {})
        self._lock = threading.Lock()

    @classmethod
    def load(cls, state_dir: Path) -> TodoState:
        path = state_dir / STATE_FILE
        if not path.is_file():
            return cls(path)
        try:
            raw = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return cls(path)
        entries = raw.get("entries") if isinstance(raw, dict) else None
        if not isinstance(entries, dict):
            return cls(path)
        cleaned = {
            rel: entry
            for rel, entry in entries.items()
            if isinstance(rel, str)
            and isinstance(entry, dict)
            and isinstance(entry.get("sha256"), str)
            and entry.get("outcome") in CACHEABLE_OUTCOMES
        }
        return cls(path, cleaned)

    def lookup(self, rel_path: str, sha256: str) -> dict | None:
        """Return cached entry when `rel_path` matches `sha256`, else None."""
        with self._lock:
            entry = self._entries.get(rel_path)
            if not entry or entry.get("sha256") != sha256:
                return None
            return dict(entry)

    def record(self, rel_path: str, sha256: str, outcome: str, reason: str, run_id: str) -> None:
        if outcome not in CACHEABLE_OUTCOMES or not rel_path or not sha256:
            return
        with self._lock:
            self._entries[rel_path] = {
                "sha256": sha256,
                "outcome": outcome,
                "reason": reason.strip(),
                "run_id": run_id,
                "updated": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
            }
            self._save_locked()

    def clear(self, rel_path: str) -> None:
        with self._lock:
            if rel_path in self._entries:
                del self._entries[rel_path]
                self._save_locked()

    def _save_locked(self) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        payload = {"version": 1, "entries": self._entries}
        tmp = self.path.with_name(f"{self.path.name}.{os.getpid()}.tmp")
        tmp.write_text(json.dumps(payload, indent=2, sort_keys=True) + "\n", encoding="utf-8")
        os.replace(tmp, self.path)


class TransientState:
    """Thread-safe counter of transient `JobError` failures across runs."""

    def __init__(self, path: Path, entries: dict[str, dict] | None = None):
        self.path = path
        self._entries: dict[str, dict] = dict(entries or {})
        self._lock = threading.Lock()

    @classmethod
    def load(cls, state_dir: Path) -> TransientState:
        path = state_dir / TRANSIENT_FILE
        if not path.is_file():
            return cls(path)
        try:
            raw = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return cls(path)
        entries = raw.get("entries") if isinstance(raw, dict) else None
        if not isinstance(entries, dict):
            return cls(path)
        cleaned = {
            key: entry
            for key, entry in entries.items()
            if isinstance(key, str)
            and isinstance(entry, dict)
            and isinstance(entry.get("count"), int)
            and not isinstance(entry.get("count"), bool)
            and entry["count"] > 0
            and isinstance(entry.get("fingerprint", ""), str)
        }
        return cls(path, cleaned)

    def count(self, key: str, fingerprint: str = "") -> int:
        with self._lock:
            entry = self._entries.get(key)
            if not entry or entry.get("fingerprint", "") != fingerprint:
                return 0
            return int(entry["count"])

    def record(self, key: str, fingerprint: str, reason: str, run_id: str) -> int:
        if not key:
            return 0
        with self._lock:
            existing = self._entries.get(key)
            prior = int(existing["count"]) if existing and existing.get("fingerprint", "") == fingerprint else 0
            count = prior + 1
            self._entries[key] = {
                "fingerprint": fingerprint,
                "count": count,
                "reason": reason.strip(),
                "run_id": run_id,
                "updated": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
            }
            self._save_locked()
            return count

    def clear(self, key: str) -> None:
        with self._lock:
            if key in self._entries:
                del self._entries[key]
                self._save_locked()

    def _save_locked(self) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        payload = {"version": 1, "entries": self._entries}
        tmp = self.path.with_name(f"{self.path.name}.{os.getpid()}.tmp")
        tmp.write_text(json.dumps(payload, indent=2, sort_keys=True) + "\n", encoding="utf-8")
        os.replace(tmp, self.path)
