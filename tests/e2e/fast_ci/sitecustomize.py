"""Subprocess import hook that accelerates CI polling during offline E2E runs.

Active only when SHIFTS_E2E_FAST_CI=1 is set in the environment. Allows E2E
tests to execute the real `bin/nightshift` entrypoint as a child process
without waiting 30s/120s per CI poll cycle or altering `sys.path`.
"""

from __future__ import annotations

import os
import sys

if os.environ.get("SHIFTS_E2E_FAST_CI") == "1":

    class _FastCILoader:
        def __init__(self, wrapped):
            self._wrapped = wrapped

        def create_module(self, spec):
            if hasattr(self._wrapped, "create_module"):
                return self._wrapped.create_module(spec)
            return None

        def exec_module(self, module):
            self._wrapped.exec_module(module)
            module.POLL = float(os.environ.get("SHIFTS_E2E_CI_POLL", "0.01"))
            module.SETTLE = float(os.environ.get("SHIFTS_E2E_CI_SETTLE", "0.0"))
            module.LIMIT = float(os.environ.get("SHIFTS_E2E_CI_LIMIT", "5.0"))

    class _FastCIFinder:
        def __init__(self):
            self._active = False

        def find_spec(self, fullname, path, target=None):
            if self._active or fullname != "shifts_lib.nightshift_ci":
                return None
            self._active = True
            try:
                for finder in sys.meta_path:
                    if finder is self or not hasattr(finder, "find_spec"):
                        continue
                    spec = finder.find_spec(fullname, path, target)
                    if spec is not None and spec.loader is not None:
                        spec.loader = _FastCILoader(spec.loader)
                        return spec
            finally:
                self._active = False
            return None

    sys.meta_path.insert(0, _FastCIFinder())
