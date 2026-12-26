#!/bin/sh
# Install the portable shifts skills and commands. Safe to run again: it updates
# what it installed, and refuses to touch a file it does not recognise.
set -eu

root=$(CDPATH='' cd -- "$(dirname -- "$0")" && pwd -P)
skills_src="$root/.agents/skills"
commands="shifts-fetch nightshift"

usage() {
    cat <<'USAGE'
Usage: ./install.sh --global | --repo <path> | --check

  --global        install the skills to ~/.agents/skills and link shifts-fetch
                  and nightshift into ~/.local/bin
  --repo <path>   copy the skills into <path>/.agents/skills
  --check         verify this checkout is complete and working; changes nothing
USAGE
}

fail() {
    printf 'install.sh: %s\n' "$1" >&2
    exit 1
}

usage_error() {
    printf 'install.sh: %s\n' "$1" >&2
    usage >&2
    exit 2
}

# --- skills ---------------------------------------------------------------

# Every shifts skill tells the agent to run `shifts-fetch skill <name>`. A file
# that does not is somebody else's.
preflight_skills() {
    for src in "$skills_src"/*/SKILL.md; do
        skill=$(basename "$(dirname "$src")")
        file="$1/$skill/SKILL.md"
        [ -e "$file" ] || [ -L "$file" ] || continue
        cmp -s "$src" "$file" && continue
        if [ -L "$file" ] || [ ! -f "$file" ] || ! grep -q '^shifts-fetch skill ' "$file"; then
            fail "refusing to replace $file: shifts did not install it"
        fi
    done
}

install_skills() {
    for src in "$skills_src"/*/SKILL.md; do
        skill=$(basename "$(dirname "$src")")
        file="$1/$skill/SKILL.md"
        if cmp -s "$src" "$file"; then
            echo "unchanged  $file"
        else
            mkdir -p "$1/$skill"
            cp "$src" "$file"
            echo "installed  $file"
        fi
    done
}

# --- commands -------------------------------------------------------------

# A link is ours when it is dangling or points into a shifts checkout.
preflight_commands() {
    for name in $commands; do
        link="$1/$name"
        [ -e "$link" ] || [ -L "$link" ] || continue
        if [ -L "$link" ]; then
            target=$(readlink "$link")
            [ -e "$link" ] || continue
            [ -d "$(dirname "$target")/../shifts_lib" ] && continue
        fi
        fail "refusing to replace $link: shifts did not install it"
    done
}

link_commands() {
    mkdir -p "$1"
    for name in $commands; do
        link="$1/$name"
        if [ -L "$link" ] && [ "$(readlink "$link")" = "$root/bin/$name" ]; then
            echo "unchanged  $link"
        else
            rm -f "$link"
            ln -s "$root/bin/$name" "$link"
            echo "linked     $link -> $root/bin/$name"
        fi
    done
}

# --- modes ----------------------------------------------------------------

install_global() {
    [ -n "${HOME:-}" ] && [ -d "$HOME" ] || fail "HOME is not set to a directory"
    # Look for every conflict first, so a refusal leaves nothing half-installed.
    preflight_skills "$HOME/.agents/skills"
    preflight_commands "$HOME/.local/bin"
    install_skills "$HOME/.agents/skills"
    link_commands "$HOME/.local/bin"
    case ":$PATH:" in
        *":$HOME/.local/bin:"*) ;;
        *) echo "note: add $HOME/.local/bin to your PATH so agents can run shifts-fetch" ;;
    esac
}

install_repo() {
    [ -d "$1" ] || fail "not a directory: $1"
    repo=$(CDPATH='' cd -- "$1" && pwd -P)
    git -C "$repo" rev-parse --is-inside-work-tree >/dev/null 2>&1 || fail "not a git repo: $repo"
    preflight_skills "$repo/.agents/skills"
    install_skills "$repo/.agents/skills"
    command -v shifts-fetch >/dev/null 2>&1 ||
        echo "note: these skills need shifts-fetch on PATH; run ./install.sh --global to add it"
}

check() {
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

    for file in bin/shifts-fetch bin/nightshift install.sh; do
        [ -x "$root/$file" ] || problem "$file is missing or not executable"
    done
    "$root/bin/nightshift" --help >/dev/null 2>&1 || problem "bin/nightshift does not run"

    for name in init plan build review nightshift; do
        "$root/bin/shifts-fetch" skill "$name" >/dev/null || problem "skill $name does not fetch"
        case $name in
            nightshift) plugin=nightshift portable=nightshift ;;
            *) plugin=dayshift portable="dayshift-$name" ;;
        esac
        for file in "plugins/$plugin/skills/$name/SKILL.md" ".agents/skills/$portable/SKILL.md"; do
            grep -q "shifts-fetch skill $name" "$root/$file" 2>/dev/null ||
                problem "$file is missing or does not fetch $name"
        done
    done
    for name in default coding builder reviewer reviewer-deep reader; do
        "$root/bin/shifts-fetch" agent "core-$name" >/dev/null || problem "agent core-$name does not resolve"
    done
    for name in AGENTS.md CLAUDE.md REVIEW.md; do
        "$root/bin/shifts-fetch" template "$name" >/dev/null || problem "template $name does not fetch"
    done
    for file in .claude-plugin/marketplace.json \
        plugins/dayshift/.claude-plugin/plugin.json \
        plugins/nightshift/.claude-plugin/plugin.json; do
        python3 -m json.tool "$root/$file" >/dev/null 2>&1 || problem "$file is missing or not valid JSON"
    done

    [ "$problems" -eq 0 ] || fail "$problems problem(s) found"
    echo "ok: this checkout is complete"
}

case "${1:-}" in
    --global) [ $# -eq 1 ] || usage_error "--global takes no arguments"; install_global ;;
    --repo) [ $# -eq 2 ] && [ -n "$2" ] || usage_error "--repo takes one path"; install_repo "$2" ;;
    --check) [ $# -eq 1 ] || usage_error "--check takes no arguments"; check ;;
    -h | --help) usage ;;
    "") usage_error "choose --global, --repo <path>, or --check" ;;
    *) usage_error "unknown option: $1" ;;
esac
