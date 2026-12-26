#!/bin/sh
# Run the shifts E2E test suite.
#
# Usage:
#   ./scripts/run_e2e.sh         # fast, offline, deterministic E2E suite
#   ./scripts/run_e2e.sh --live  # also run install.sh --check + Claude plugin validation & standalone load smoke
set -eu

root=$(CDPATH='' cd -- "$(dirname -- "$0")/.." && pwd -P)
live=0

usage() {
    cat <<'USAGE'
Usage: ./scripts/run_e2e.sh [--live]

  (default)   Run the offline E2E test suite (zero network, Python 3 stdlib + git).
  --live      Also run ./install.sh --check, strict Claude plugin validation, and
              a standalone Claude plugin load check when `claude` is on PATH.
USAGE
}

case "${1:-}" in
    "") ;;
    --live) live=1; shift ;;
    -h | --help) usage; exit 0 ;;
    *) printf 'run_e2e.sh: unknown option: %s\n' "$1" >&2; usage >&2; exit 2 ;;
esac
if [ $# -ne 0 ]; then
    printf 'run_e2e.sh: unexpected argument: %s\n' "$1" >&2
    usage >&2
    exit 2
fi

PYTHONDONTWRITEBYTECODE=1
export PYTHONDONTWRITEBYTECODE
unset SHIFTS_REPO SHIFTS_OVERLAY_DIR

echo "==> Running offline E2E test suite"
(cd "$root" && python3 -m unittest discover -s tests/e2e -v)

if [ "$live" -ne 1 ]; then
    exit 0
fi

echo "==> Running ./install.sh --check"
"$root/install.sh" --check

if ! command -v claude >/dev/null 2>&1; then
    echo "note: claude is not on PATH; skipping live Claude plugin validation"
    exit 0
fi

echo "==> Validating marketplace and plugins with claude plugin validate --strict"
claude plugin validate --strict "$root/.claude-plugin/marketplace.json"
claude plugin validate --strict "$root/plugins/dayshift"
claude plugin validate --strict "$root/plugins/nightshift"

echo "==> Running standalone isolated Claude plugin load & inline-shell smoke"
stage=$(mktemp -d)
trap 'rm -rf "$stage"' EXIT HUP INT TERM

for plugin in dayshift nightshift; do
    cp -R "$root/plugins/$plugin" "$stage/$plugin"
    rm -rf "$stage/$plugin/shifts_lib/__pycache__"
    json_report="$stage/$plugin-validate.json"
    claude plugin validate --strict --json "$stage/$plugin" >"$json_report"
    python3 - "$json_report" "$stage/$plugin" "$root/bin" "$plugin" <<'PY'
import json
import os
import subprocess
import sys
from pathlib import Path

report_path, plugin_root, repo_bin, plugin_name = sys.argv[1:5]
data = json.loads(Path(report_path).read_text(encoding="utf-8"))
if not data.get("success"):
    sys.exit(f"standalone {plugin_name}: claude plugin validate failed")

expected_skills = {
    "dayshift": ["dayshift:build", "dayshift:init", "dayshift:plan", "dayshift:review"],
    "nightshift": ["nightshift:nightshift"],
}[plugin_name]
actual_skills = sorted(data.get("provides", {}).get("skills", []))
if actual_skills != expected_skills:
    sys.exit(f"standalone {plugin_name}: expected skills {expected_skills}, got {actual_skills}")

inline_cmds = data.get("runs", {}).get("inlineShell", [])
if len(inline_cmds) != len(expected_skills):
    sys.exit(f"standalone {plugin_name}: expected {len(expected_skills)} inlineShell entries, got {len(inline_cmds)}")

clean_entries = []
repo_bin_resolved = Path(repo_bin).resolve()
for entry in os.environ.get("PATH", "").split(os.pathsep):
    if not entry:
        continue
    candidate = Path(entry)
    try:
        if candidate.resolve() == repo_bin_resolved:
            continue
    except OSError:
        continue
    if (candidate / "shifts-fetch").exists() or (candidate / "nightshift").exists():
        continue
    clean_entries.append(entry)
clean_path = os.pathsep.join(clean_entries)
env = {k: v for k, v in os.environ.items() if k not in ("SHIFTS_REPO", "SHIFTS_OVERLAY_DIR")}
env["PATH"] = clean_path
env["CLAUDE_PLUGIN_ROOT"] = plugin_root

for entry in inline_cmds:
    proc = subprocess.run(["sh", "-c", entry["command"]], env=env, capture_output=True, text=True, timeout=30)
    if proc.returncode != 0 or "<!-- shifts " not in proc.stdout:
        sys.exit(f"standalone {plugin_name} ({entry['name']}): inlineShell failed:\n{proc.stderr}")

print(f"ok: standalone {plugin_name} validated and executed {len(inline_cmds)} inline skill prompt(s)")
PY
done
