"""Child processes with a time limit, in groups that can all be stopped at once.

An agent or a test suite starts processes of its own. Each command here leads a
new process group, so a timeout or a stopped run ends the whole tree.
"""

from __future__ import annotations

import os
import signal
import subprocess
import threading
import time
from dataclasses import dataclass
from pathlib import Path

from shifts_lib import ShiftsError

GRACE = 5.0  # seconds between asking a group to stop and killing it

# Nothing may wait for an answer. CLAUDECODE marks a nested session, and a worker
# started from inside one is not nested.
QUIET = {"GIT_TERMINAL_PROMPT": "0", "GH_PROMPT_DISABLED": "1", "GIT_EDITOR": "true", "GH_PAGER": "cat"}
DROPPED = ("CLAUDECODE",)

_stopping = threading.Event()
_live: set[subprocess.Popen] = set()
_guard = threading.Lock()


class Stopped(ShiftsError):
    """The run is being stopped, so nothing new starts."""

    def __init__(self):
        super().__init__("the run was stopped")


@dataclass(frozen=True)
class Done:
    code: int
    out: str = ""
    err: str = ""
    timed_out: bool = False


def run(
    command: list[str],
    cwd: Path,
    timeout: float,
    log: Path | None = None,
    extra_env: dict[str, str] | None = None,
) -> Done:
    """Run `command` to its end. With `log`, all output goes to that file instead."""
    env = {**{key: value for key, value in os.environ.items() if key not in DROPPED}, **QUIET}
    if extra_env:
        env.update(extra_env)
    if log:
        with open(log, "ab") as sink:
            process = _start(command, cwd, env, sink, subprocess.STDOUT)
    else:
        process = _start(command, cwd, env, subprocess.PIPE, subprocess.PIPE)
    timed_out = False
    out = err = b""
    try:
        if log:
            process.wait(timeout)
        else:
            out, err = process.communicate(timeout=timeout)
    except subprocess.TimeoutExpired:
        timed_out = True
    finally:
        # Also after a normal exit: a server the command left behind goes with it.
        if timed_out or log or process.poll() is None:
            _end([process])
        with _guard:
            _live.discard(process)
        for pipe in (process.stdout, process.stderr):
            if pipe:
                pipe.close()
    if _stopping.is_set():
        raise Stopped()
    return Done(process.returncode, _text(out), _text(err), timed_out)


def pause(seconds: float) -> None:
    """Sleep, unless the run is stopped first."""
    if _stopping.wait(seconds):
        raise Stopped()


def stop_all() -> None:
    """End every running command and refuse new ones until `resume`."""
    with _guard:
        _stopping.set()
        running = list(_live)
    _end(running)


def resume() -> None:
    _stopping.clear()


def _start(command, cwd, env, stdout, stderr) -> subprocess.Popen:
    if not Path(cwd).is_dir():
        raise ShiftsError(f"not a directory: {cwd}")
    # Held across the start, so `stop_all` either prevents a command or sees it.
    with _guard:
        if _stopping.is_set():
            raise Stopped()
        try:
            process = subprocess.Popen(
                command,
                cwd=cwd,
                env=env,
                stdin=subprocess.DEVNULL,
                stdout=stdout,
                stderr=stderr,
                start_new_session=True,
            )
        except FileNotFoundError as error:
            raise ShiftsError(f"{command[0]} is not installed or not on PATH") from error
        except OSError as error:
            raise ShiftsError(f"cannot start {command[0]}: {error}") from error
        _live.add(process)
    return process


def _end(processes: list[subprocess.Popen]) -> None:
    groups = [process for process in processes if _signal(process, signal.SIGTERM)]
    deadline = time.monotonic() + GRACE
    while groups and time.monotonic() < deadline:
        for process in groups:
            process.poll()
        groups = [process for process in groups if _signal(process, 0)]
        if groups:
            time.sleep(0.02)
    for process in groups:
        _signal(process, signal.SIGKILL)
    for process in processes:
        process.wait()


def _signal(process: subprocess.Popen, number: int) -> bool:
    """Signal the process's group. False when nothing is left in it."""
    try:
        os.killpg(process.pid, number)
        return True
    except OSError:
        return False


def _text(data: bytes) -> str:
    return data.decode("utf-8", errors="replace")
