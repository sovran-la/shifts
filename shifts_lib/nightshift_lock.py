"""Per-checkout run lock with local PID + hostname liveness checks."""

from __future__ import annotations

import fcntl
import json
import os
import socket
import time
from pathlib import Path

from shifts_lib import ShiftsError

_MAX_ACQUIRE_ATTEMPTS = 3


class LockedError(ShiftsError):
    """Another run holds this checkout's lock."""


def parse_lock(text: str) -> dict | None:
    """Parse structured JSON lock metadata, or return None if missing/malformed."""
    try:
        data = json.loads(text)
    except ValueError:
        return None
    if not isinstance(data, dict):
        return None
    run_id = data.get("run")
    hostname = data.get("hostname")
    pid = data.get("pid")
    if (
        not isinstance(run_id, str)
        or not run_id.strip()
        or not isinstance(hostname, str)
        or not hostname.strip()
        or isinstance(pid, bool)
        or not isinstance(pid, int)
        or pid <= 0
    ):
        return None
    return data


def _pid_is_dead(pid: int) -> bool:
    """True only when the kernel confirms `pid` does not exist."""
    if isinstance(pid, bool) or not isinstance(pid, int) or pid <= 0:
        return False
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return True
    except OSError:
        return False
    return False


def _stale_reason(lock: Path, local_host: str) -> str | None:
    """Return a human-readable reclamation note when `lock` is provably stale, else None."""
    try:
        info = lock.lstat()
    except OSError:
        return None
    if lock.is_symlink() or not lock.is_file():
        return None
    try:
        text = lock.read_text(encoding="utf-8", errors="replace")
    except OSError:
        return None
    data = parse_lock(text)
    if data is None:
        return None
    if data["hostname"] != local_host:
        return None
    if not _pid_is_dead(data["pid"]):
        return None
    age = time.time() - info.st_mtime
    return (
        f"Reclaimed stale lock from dead run {data['run']} "
        f"(pid {data['pid']} on {data['hostname']}, {format_age(age)} old)."
    )


class RunLock:
    """One run per checkout. Creates the state directory; releases only its own lock."""

    def __init__(self, state_dir: Path, run_id: str):
        self.path = state_dir / "run.lock"
        self.run_id = run_id
        self.pid = os.getpid()
        self.hostname = socket.gethostname()
        self.reclaimed = ""

    def __enter__(self) -> RunLock:
        try:
            self.path.parent.mkdir(exist_ok=True)
        except FileExistsError as error:
            raise ShiftsError(
                f"cannot create state directory {self.path.parent}: it is not a directory"
            ) from error
        except OSError as error:
            raise ShiftsError(f"cannot create {self.path}: {error}") from error

        dir_fd = -1
        try:
            dir_fd = os.open(self.path.parent, os.O_RDONLY)
            fcntl.flock(dir_fd, fcntl.LOCK_EX)
            self._acquire_locked()
        except ShiftsError:
            raise
        except OSError as error:
            raise ShiftsError(f"cannot create {self.path}: {error}") from error
        finally:
            if dir_fd >= 0:
                try:
                    fcntl.flock(dir_fd, fcntl.LOCK_UN)
                except OSError:
                    pass
                os.close(dir_fd)
        return self

    def _acquire_locked(self) -> None:
        for _ in range(_MAX_ACQUIRE_ATTEMPTS):
            try:
                handle = os.open(self.path, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o644)
            except FileExistsError as error:
                note = _stale_reason(self.path, self.hostname)
                if note:
                    self.path.unlink(missing_ok=True)
                    self.reclaimed = note
                    continue
                message = describe_lock(self.path.parent)
                if message is None:
                    raise ShiftsError(
                        f"cannot create state directory {self.path.parent}: it is not a directory"
                    ) from error
                raise LockedError(message) from error
            except OSError as error:
                raise ShiftsError(f"cannot create {self.path}: {error}") from error

            self._write_handle(handle)
            return
        message = describe_lock(self.path.parent) or f"another run is active: {self.path}"
        raise LockedError(message)

    def _write_handle(self, handle: int) -> None:
        payload = {
            "run": self.run_id,
            "started": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
            "pid": self.pid,
            "hostname": self.hostname,
        }
        try:
            with os.fdopen(handle, "w", encoding="utf-8") as lock:
                handle = -1
                lock.write(json.dumps(payload, sort_keys=True) + "\n")
                lock.flush()
        except OSError as error:
            if handle >= 0:
                os.close(handle)
            self.path.unlink(missing_ok=True)
            raise ShiftsError(f"cannot write {self.path}: {error}") from error
        except BaseException:
            if handle >= 0:
                os.close(handle)
            self.path.unlink(missing_ok=True)
            raise

    def __exit__(self, *_) -> None:
        try:
            data = parse_lock(self.path.read_text(encoding="utf-8"))
            if data and (data["run"], data["pid"], data["hostname"]) == (self.run_id, self.pid, self.hostname):
                self.path.unlink()
        except OSError:
            pass


def describe_lock(state_dir: Path) -> str | None:
    """Who holds the lock and for how long, or None when nobody does."""
    lock = state_dir / "run.lock"
    try:
        age = time.time() - lock.lstat().st_mtime
    except (FileNotFoundError, NotADirectoryError):
        return None
    except OSError as error:
        raise ShiftsError(f"cannot inspect {lock}: {error}") from error
    try:
        raw = lock.read_text(encoding="utf-8", errors="replace")
    except OSError:
        raw = ""
    data = parse_lock(raw)
    if data:
        owner = f"run: {data['run']}, pid: {data['pid']}, host: {data['hostname']}"
    else:
        plain = " ".join(raw.split())[:200]
        owner = f"run: {plain or 'unknown'}"
    return (
        f"another run is active: {lock} is {format_age(age)} old ({owner}). "
        "If you are sure that run is dead, delete the lock and try again."
    )


def format_age(seconds: float) -> str:
    minutes = max(0, int(seconds)) // 60
    if minutes < 1:
        return "less than a minute"
    days, hours, minutes = minutes // 1440, minutes // 60 % 24, minutes % 60
    parts = [f"{value}{unit}" for value, unit in ((days, "d"), (hours, "h"), (minutes, "m")) if value]
    return " ".join(parts)
