#!/bin/sh
# Install the portable shifts skills and commands. Safe to run again: it updates
# what it installed, refuses to touch anything changed or foreign without --force,
# and either finishes or puts everything back.
set -eu

root=$(CDPATH='' cd -- "$(dirname -- "$0")" && pwd -P)
skills_src="$root/.agents/skills"
commands="shifts-fetch dayshift nightshift"

usage() {
    cat <<'USAGE'
Usage: ./install.sh --global [--force] | --repo <path> [--force] | --check

  --global        install the skills to ~/.agents/skills and link shifts-fetch,
                  dayshift, and nightshift into ~/.local/bin
  --repo <path>   copy the skills into <path>/.agents/skills
  --force         replace changed or foreign files and links instead of refusing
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

# --- preflight ------------------------------------------------------------

# Everything that could go wrong is looked for first, so a refusal changes nothing.

# refuse <path> <why>: stop, unless --force allows replacing it.
refuse() {
    [ -n "$force" ] || fail "refusing to replace $1: $2 (--force replaces it)"
}

# A directory we will create or write into: its nearest existing ancestor must be
# a directory that we can write to.
preflight_dir() {
    dir=$1
    while [ ! -d "$dir" ]; do
        if [ -e "$dir" ] || [ -L "$dir" ]; then fail "$dir is not a directory"; fi
        dir=$(dirname "$dir")
    done
    if [ ! -w "$dir" ] || [ ! -x "$dir" ]; then fail "cannot write to $dir"; fi
}

# True when <file> is byte for byte a version of <src> that shifts has shipped.
# Anything else was edited here, or is somebody else's.
is_shipped() {
    blob=$(git hash-object "$2") || return 1
    git -C "$root" log --format= --raw --no-abbrev -- "$1" 2>/dev/null | grep -q " $blob "
}

preflight_skills() {
    preflight_dir "$1"
    for src in "$skills_src"/*/SKILL.md; do
        skill=$(basename "$(dirname "$src")")
        file="$1/$skill/SKILL.md"
        if [ -L "$1/$skill" ]; then
            refuse "$1/$skill" "it is a link"
            continue
        fi
        preflight_dir "$1/$skill"
        [ -e "$file" ] || [ -L "$file" ] || continue
        if [ -L "$file" ]; then
            refuse "$file" "it is a link"
        elif [ ! -f "$file" ]; then
            fail "$file is not a file"
        elif ! cmp -s "$src" "$file" && ! is_shipped ".agents/skills/$skill/SKILL.md" "$file"; then
            refuse "$file" "it was changed here, or shifts did not install it"
        fi
    done
}

# A link is ours when it points at the same command in a shifts checkout.
preflight_commands() {
    preflight_dir "$1"
    for name in $commands; do
        link="$1/$name"
        if [ -L "$link" ]; then
            target=$(readlink "$link")
            [ "$target" = "$root/bin/$name" ] && continue
            case $target in /*) ;; *) target="$1/$target" ;; esac
            [ -e "$link" ] && [ "$(basename "$target")" = "$name" ] &&
                [ -f "$(dirname "$target")/../shifts_lib/fetch.py" ] && continue
            refuse "$link" "it is a link that does not lead to a shifts checkout"
        elif [ -d "$link" ]; then
            fail "$link is a directory"
        elif [ -e "$link" ]; then
            refuse "$link" "shifts did not install it"
        fi
    done
}

# --- transaction ----------------------------------------------------------

# Each step is logged before it runs. If the script stops early for any reason,
# undo walks the log backwards and puts everything back.
begin() {
    work=$(mktemp -d)
    : >"$work/log"
    count=0
    trap undo EXIT
    trap 'exit 129' HUP
    trap 'exit 130' INT
    trap 'exit 143' TERM
}

commit() {
    trap - EXIT HUP INT TERM
    while read -r action path; do
        if [ "$action" = replaced ]; then rm -f "$path.shifts-old"; fi
    done <"$work/log"
    rm -rf "$work"
}

undo() {
    status=$?
    trap '' HUP INT TERM
    set +e
    sed '1!G;h;$!d' "$work/log" | while read -r action path; do
        case $action in
            made) rmdir "$path" 2>/dev/null ;;
            staged) rm -f "$path.shifts-new" ;;
            created) rm -f "$path" ;;
            replaced)
                if [ -e "$path.shifts-old" ] || [ -L "$path.shifts-old" ]; then
                    rm -f "$path"
                    mv "$path.shifts-old" "$path"
                fi
                ;;
        esac
    done
    rm -rf "$work"
    echo "install.sh: stopped early; everything was put back" >&2
    exit "$status"
}

log() {
    printf '%s %s\n' "$1" "$2" >>"$work/log"
}

make_dir() {
    [ -d "$1" ] && return
    make_dir "$(dirname "$1")"
    log made "$1"
    mkdir "$1"
}

# put <path>: move the staged <path>.shifts-new into place.
put() {
    if [ -e "$1" ] || [ -L "$1" ]; then
        log replaced "$1"
        mv "$1" "$1.shifts-old"
    else
        log created "$1"
    fi
    mv "$1.shifts-new" "$1"
}

install_skills() {
    for src in "$skills_src"/*/SKILL.md; do
        skill=$(basename "$(dirname "$src")")
        file="$1/$skill/SKILL.md"
        if [ -L "$1/$skill" ]; then
            # Only --force gets here. Replace the link, never what it leads to.
            log replaced "$1/$skill"
            mv "$1/$skill" "$1/$skill.shifts-old"
        elif [ ! -L "$file" ] && cmp -s "$src" "$file"; then
            echo "unchanged  $file"
            continue
        fi
        make_dir "$1/$skill"
        log staged "$file"
        cp "$src" "$file.shifts-new"
        put "$file"
        echo "installed  $file"
    done
}

link_commands() {
    make_dir "$1"
    for name in $commands; do
        link="$1/$name"
        if [ -L "$link" ] && [ "$(readlink "$link")" = "$root/bin/$name" ]; then
            echo "unchanged  $link"
            continue
        fi
        log staged "$link"
        ln -s "$root/bin/$name" "$link.shifts-new"
        put "$link"
        echo "linked     $link -> $root/bin/$name"
    done
}

# --- modes ----------------------------------------------------------------

install_global() {
    [ -n "${HOME:-}" ] && [ -d "$HOME" ] || fail "HOME is not set to a directory"
    preflight_skills "$HOME/.agents/skills"
    preflight_commands "$HOME/.local/bin"
    begin
    install_skills "$HOME/.agents/skills"
    link_commands "$HOME/.local/bin"
    commit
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
    begin
    install_skills "$repo/.agents/skills"
    commit
    command -v shifts-fetch >/dev/null 2>&1 ||
        echo "note: these skills need shifts-fetch on PATH; run ./install.sh --global to add it"
}

force=
mode=${1:-}
case $mode in
    --global) shift ;;
    --repo)
        [ $# -ge 2 ] && [ -n "$2" ] || usage_error "--repo takes one path"
        target_repo=$2
        shift 2
        ;;
    --check) shift ;;
    -h | --help) usage; exit ;;
    "") usage_error "choose --global, --repo <path>, or --check" ;;
    *) usage_error "unknown option: $mode" ;;
esac
if [ "${1:-}" = --force ] && [ "$mode" != --check ]; then
    force=1
    shift
fi
[ $# -eq 0 ] || usage_error "unexpected argument: $1"
case $mode in
    --global) install_global ;;
    --repo) install_repo "$target_repo" ;;
    --check) exec "$root/scripts/check.sh" ;;
esac
