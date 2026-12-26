#!/bin/sh
# Verify that this checkout is complete and working. Changes nothing.
set -eu

root=$(CDPATH='' cd -- "$(dirname -- "$0")/.." && pwd -P)

problems=0
problem() {
    printf 'FAIL  %s\n' "$1" >&2
    problems=$((problems + 1))
}
# Keep Python from writing bytecode into the checkout.
PYTHONDONTWRITEBYTECODE=1
export PYTHONDONTWRITEBYTECODE
# Check this checkout, whatever the caller's environment points at.
unset SHIFTS_REPO SHIFTS_OVERLAY_DIR

for tool in git python3; do
    command -v "$tool" >/dev/null 2>&1 || problem "$tool is not on PATH"
done
command -v gh >/dev/null 2>&1 || echo "note: gh is not on PATH; PR and issue commands need it"

for file in bin/shifts-fetch bin/dayshift bin/nightshift install.sh scripts/check.sh scripts/sync_plugins.py; do
    [ -x "$root/$file" ] || problem "$file is missing or not executable"
done
for file in bin/dayshift plugins/dayshift/bin/dayshift bin/nightshift plugins/nightshift/bin/nightshift; do
    "$root/$file" --help >/dev/null 2>&1 || problem "$file does not run"
done

for name in init plan build review nightshift; do
    "$root/bin/shifts-fetch" skill "$name" >/dev/null || problem "skill $name does not fetch"
    case $name in
        nightshift) plugin=nightshift portable=nightshift ;;
        *) plugin=dayshift portable="dayshift-$name" ;;
    esac
    for file in "plugins/$plugin/skills/$name/SKILL.md" ".agents/skills/$portable/SKILL.md"; do
        grep -q "shifts-fetch\"\{0,1\} skill $name" "$root/$file" 2>/dev/null ||
            problem "$file is missing or does not fetch $name"
    done
    "$root/plugins/$plugin/bin/shifts-fetch" skill "$name" >/dev/null ||
        problem "plugin $plugin does not fetch $name on its own"
done
for name in default coding builder reviewer reviewer-deep reader; do
    "$root/bin/shifts-fetch" agent "core-$name" >/dev/null || problem "agent core-$name does not resolve"
done
emit_dir=$(mktemp -d)
trap 'rm -rf "$emit_dir"' EXIT HUP INT TERM
"$root/bin/shifts-fetch" --emit claude --out "$emit_dir" >/dev/null ||
    problem "claude subagents do not emit"
for name in AGENTS.md CLAUDE.md REVIEW.md SPEC.md area-spec.md plan.md todo.md untested.md; do
    "$root/bin/shifts-fetch" template "$name" >/dev/null || problem "template $name does not fetch"
done
"$root/scripts/sync_plugins.py" --check || problem "the plugins' copies are out of date"
for file in .claude-plugin/marketplace.json \
    plugins/dayshift/.claude-plugin/plugin.json \
    plugins/nightshift/.claude-plugin/plugin.json; do
    python3 -m json.tool "$root/$file" >/dev/null 2>&1 || problem "$file is missing or not valid JSON"
done

if [ "$problems" -ne 0 ]; then
    printf 'check.sh: %s\n' "$problems problem(s) found" >&2
    exit 1
fi
echo "ok: this checkout is complete"
