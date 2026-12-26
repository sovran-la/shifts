"""Shared test plumbing: temp directories, environment, and captured CLIs."""

import contextlib
import io
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

SHIFTS_VARS = ("SHIFTS_REPO", "SHIFTS_OVERLAY_DIR")


class TempCase(unittest.TestCase):
    """A test with its own temp directory and no inherited shifts settings."""

    def setUp(self):
        holder = tempfile.TemporaryDirectory()
        self.addCleanup(holder.cleanup)
        self.tmp = Path(holder.name).resolve()
        env = mock.patch.dict(os.environ)
        env.start()
        self.addCleanup(env.stop)
        for name in SHIFTS_VARS:
            os.environ.pop(name, None)

    def write(self, path, text):
        target = self.tmp / path
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(text, encoding="utf-8")
        return target

    def make_repo(self, agents=None, skills=None):
        """A minimal shifts checkout, selected through SHIFTS_REPO."""
        (self.tmp / "kit/core/agents").mkdir(parents=True)
        for kind, files in (("agents", agents or {}), ("skills", skills or {})):
            for name, text in files.items():
                self.write(f"kit/core/{kind}/{name}.md", text)
        os.environ["SHIFTS_REPO"] = str(self.tmp / "kit")
        return self.tmp / "kit"


def call(main, *argv):
    """Run a CLI `main` in process. Returns `(exit code, stdout, stderr)`."""
    out, err = io.StringIO(), io.StringIO()
    with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
        try:
            code = main([str(arg) for arg in argv])
        except SystemExit as stop:
            code = stop.code
    return code, out.getvalue(), err.getvalue()


def run(*command, cwd=None, env=None):
    """Run a real process with a time limit."""
    return subprocess.run(
        [str(part) for part in command],
        cwd=cwd,
        env=env,
        stdin=subprocess.DEVNULL,
        capture_output=True,
        text=True,
        timeout=60,
    )
