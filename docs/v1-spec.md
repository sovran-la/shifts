# shifts — v1 Specification

## Goals

One standalone, public, zero-infrastructure kit shipping two plugins from a single repo (`dayshift` and `nightshift`), backed by shared canonical agent seats, deterministic verification, and runtime prompt composition (`shifts-fetch`).

- **Zero external runtime dependencies:** Python 3 stdlib + POSIX shell + `git` + `gh` (for PR/issue operations).
- **Zero-to-useful in 60 seconds** in Base Mode (Spec Mode `--specs` and portable CI gates are v2).
- **Humans own decisions; agents execute settled contracts.** Interactive planning is the default; non-interactive execution runs only when an approved plan or issue leaves zero open questions.
- **Keep every source file under ~300 lines** — split logical modules cleanly instead of creating monoliths.

## Repository Layout (v1)

```text
shifts/
├── bin/
│   ├── shifts-fetch               # CLI entrypoint (execs shifts_lib.fetch)
│   └── nightshift                 # CLI launcher for unattended runs
├── shifts_lib/                    # Small stdlib Python package (each module <300 lines)
│   ├── __init__.py
│   ├── frontmatter.py             # Closed YAML-subset parser (matches sovran_agents grammar)
│   ├── resolve.py                 # Single-parent extends: resolver + tool mapping
│   ├── fetch.py                   # Core prompt composer & --emit claude renderer
│   └── nightshift_cli.py          # Unattended launcher logic (state dir, lock, flags, exec)
├── core/
│   ├── agents/
│   │   ├── core-default.md        # Universal background-agent discipline
│   │   ├── core-coding.md         # Production coding & testing standards
│   │   ├── core-builder.md        # Sole writer + paired fast reviewer workflow
│   │   ├── core-reviewer.md       # Lean fast reviewer (~60-80 lines, concrete-trigger, no monograph)
│   │   ├── core-reviewer-deep.md  # Extends core-reviewer: adversarial self-check, negative controls, probes
│   │   └── core-reader.md         # Read-only parallel codebase explorer
│   ├── skills/
│   │   ├── init.md                # /dayshift:init (Base Mode)
│   │   ├── plan.md                # /dayshift:plan (interactive design until Open questions empty)
│   │   ├── build.md               # /dayshift:build (contract gate + builder + paired fast reviewer)
│   │   ├── review.md              # /dayshift:review (fast default, --deep opt-in)
│   │   └── nightshift.md          # /nightshift (GitHub Issues classifier, worktree batches, morning report)
│   └── templates/
│       ├── AGENTS.md              # Minimal Base Mode repo harness template
│       ├── CLAUDE.md              # @AGENTS.md import
│       └── REVIEW.md              # Concrete-trigger review standard template
├── trackers/
│   └── github-issues.md           # GitHub Issues queue rules (nightshift -> needs-decision)
├── plugins/
│   ├── dayshift/
│   │   ├── .claude-plugin/plugin.json
│   │   └── skills/{init,plan,build,review}/SKILL.md
│   └── nightshift/
│       ├── .claude-plugin/plugin.json
│       └── skills/nightshift/SKILL.md
├── .agents/
│   └── skills/
│       ├── dayshift-init/SKILL.md
│       ├── dayshift-plan/SKILL.md
│       ├── dayshift-build/SKILL.md
│       ├── dayshift-review/SKILL.md
│       └── nightshift/SKILL.md
├── install.sh                     # Installs .agents/skills/ + bin/ globally or per-repo
└── tests/                         # unittest suite covering all modules, CLI contracts, skills, and install.sh
```

## Contracts

### 1. Frontmatter & `extends:` Resolution (`shifts_lib/frontmatter.py`, `shifts_lib/resolve.py`)

- Closed YAML subset: scalar `key: value`, one-level maps (`tools:`, `disallowed:`, `hooks:`), flow lists (`[a, b]`) and block lists (`- a`), `#` comments. Reject malformed or unknown `tools:`/`hooks:` keys with line numbers rather than silently ignoring them.
- `extends:` is single-parent, resolved recursively with cycle detection.
- Bodies concatenate parent-first, separated by a blank line.
- `runtime`, `model`, `tools`, `disallowed`, `name` are **last-writer-wins**.
- `hooks` folds per key (`pre_work`, `post_work`, `timeout_secs`); `""` explicitly opts out.
- **Canonical delegation:** `core-builder.md` declares `agent` in `tools.builtin`. `--emit claude` maps:
  - `read` -> `Read`, `write` -> `Write`, `edit` -> `Edit`, `bash` -> `Bash`, `grep` -> `Grep`, `glob` -> `Glob`
  - `agent` -> `Agent`, `SendMessage`
  - `mcp` entries `server.tool` / `server.*` -> `mcp__server__tool` / `mcp__server__*`
- Overlay search order: `SHIFTS_OVERLAY_DIR` (when set) overrides names in `<repo>/core/agents/`, allowing thin leaf types (`builder.md` extending `core-builder`, `default.md` extending `core-default`) without modifying core files.

### 2. `bin/shifts-fetch`

Subcommands:
- `shifts-fetch skill <name>` — prints canonical prompt for `<name>` (`init`, `plan`, `build`, `review`, `nightshift`). Prepends a one-line HTML provenance comment (`<!-- shifts ... -->`). When `nightshift` is fetched, includes `trackers/github-issues.md` cleanly.
- `shifts-fetch agent <name>` — resolves the full `extends:` chain for `<name>` (respecting `SHIFTS_OVERLAY_DIR`) and prints the assembled body.
- `shifts-fetch template <name>` — prints `core/templates/<name>` (`AGENTS.md`, `CLAUDE.md`, `REVIEW.md`).
- `shifts-fetch --emit claude --out <dir>` — renders flattened Claude Code subagent `.md` files (with frontmatter `name`, `description`, `tools`, optional `model`) into `<dir>` for all non-base seats (`builder`, `reviewer`, `reviewer-deep`, `reader`, plus any overlay leaves).

Environment:
- `SHIFTS_REPO`: overrides the shifts repo root (for live dev against uncommitted edits). Defaults to the repo containing `bin/shifts-fetch`.
- `SHIFTS_OVERLAY_DIR`: optional directory of thin `extends:` `.md` overlay files.
- Strict path validation: reject `..`, slashes in names, unknown targets, missing files — exit non-zero with clear stderr message (fail closed).

### 3. Lean Fast Reviewer (`core/agents/core-reviewer.md`) & Deep Reviewer (`core/agents/core-reviewer-deep.md`)

- **Fast Reviewer (~60–80 lines):**
  - Default model: `opus` (overridable). Read-only tools (`builtin: [read, bash, grep, glob]`).
  - Reads **only**: the settled contract, `REVIEW.md`, the diff, callers/neighbors of changed code, and verifier output. No whole-repo mapping ceremony.
  - Silent on anything deterministic checks (formatter, linter, typechecker, tests) enforce.
  - **Concrete-trigger rule for Blocking findings:** must name the concrete failing input/state, reachable caller path, and visible consequence (crash, wrong output, data loss, security bug, or broken contract statement).
  - **No monograph:** returns a short structured block directly (`Verdict: pass | needs-fixes`, numbered Blocking findings with `file:line`, trigger, and suggested fix, plus optional 1-line Minors). Never writes a file to `docs/reviews/`.
  - Supports **Paired Review** mode (prepares from contract before code exists, then reviews commit SHA + base + test output with zero builder rationale).
- **Deep Reviewer (`core/agents/core-reviewer-deep.md`, `extends: core-reviewer`):**
  - Used for `--deep` or automatically when a diff touches concurrency, persistence, or auth/security.
  - Adds adversarial self-check, negative controls on validation gates, isolated mutation probes, and optional persisted report.

### 4. The 5 Core Skills (`core/skills/`)

- **`init.md` (`/dayshift:init`):** Discovers repo build/lint/typecheck/test commands, runs baseline once, records whatever deterministic check exists (does not block if a repo has no tests yet — suggests adding a test runner as a first `/dayshift:build` task), asks one confirmation, writes `AGENTS.md`, `CLAUDE.md` (`@AGENTS.md`), and `REVIEW.md`.
- **`plan.md` (`/dayshift:plan`):** Interactive design & contract with the user. Reads relevant code first (spawning parallel read-only `reader`s if the surface is wide), surfaces every real choice the code forces, iterates until **Open questions** is empty, and outputs a concise settled contract/plan ready for `/dayshift:build` or `/nightshift`.
- **`build.md` (`/dayshift:build`):**
  - Given a settled plan or already-decided issue with zero open questions: goes straight to execution.
  - Given a raw prompt: inspects code first, surfaces real open questions interactively (or recommends `/dayshift:plan` if scope is large), gets sign-off, *then* executes.
  - `--fast`: T0 mode — builder + deterministic verifier, skips paired review.
  - Default: T1 mode — spawns paired fast reviewer from the settled contract while builder works, runs deterministic verifier first, then sends only commit SHA + base + test output to reviewer, fixes valid findings, stops when no new blocking finding remains (bounded at max 3 rounds; escalates to user instead of churning).
  - Git defaults: stay on current feature branch and commit locally; if on `main`/`master`, create `dayshift/<slug>`; only push / open PR on `--pr` or inside `nightshift`.
  - Clean single-session fallback when nested subagents are unavailable (never silently self-reviews in builder context).
- **`review.md` (`/dayshift:review`):** Clean-context review of current branch or PR (`--deep` optional; auto-escalates concurrency/persistence/auth/security hunks).
- **`nightshift.md` (`/nightshift`):**
  - Unattended overnight runner over GitHub Issues labeled `nightshift` (documented in `trackers/github-issues.md`).
  - Preflight: state dir `<main-checkout>.nightshift/`, atomic `run.lock`, fetch base, run baseline verifier in clean base worktree (abort if base is red), check open `nightshift/` drafts.
  - **Never-guess classifier:** inspects each issue and the code it touches. Anything ambiguous, underspecified, or breaking gets a concise comment on the GitHub Issue stating the exact decision needed and swaps label `nightshift` -> `needs-decision`. Zero code written for ambiguous issues.
  - **Parallel per-area worktree batches:** bounded by `limit` (default 3) and `max` (default 5), strictly one writer per inferred code area, isolated worktrees under `<state-dir>/runs/<id>/`, branch `nightshift/<date>-<slug>`.
  - Each worker builds, runs verifier, opens draft PR, runs **1 round** of fast clean review + fresh blocking-finding re-checker (demotes on doubt), resolves findings once, waits on CI (1 CI fix attempt max), marks passing PR ready (`gh pr ready`), **never auto-merges**. Stuck items stay drafts with failure reason logged.
  - Cleans up clean worktrees (never deletes branches), rotates earlier report, writes `<state-dir>/report.md` and prints morning summary, releases own lock.

### 5. `bin/nightshift` CLI Launcher

- Wrapper so users run `nightshift [--limit N] [--max N] [--base BRANCH] [--model MODEL] [--runtime claude|codex] [--repo PATH] [--dry-run]` without memorizing mkdir/permission flags.
- Resolves the main git checkout (even when run inside a worktree), creates `<main-checkout>.nightshift/`, checks for an active lock (exits non-zero with clear message + age if locked), builds the exact unattended command (`claude --permission-mode auto --add-dir <state-dir> -p ...` or `codex ...`), prints it on `--dry-run`, or execs it.

### 6. Packaging & `install.sh`

- **Claude Code plugins:**
  - `plugins/dayshift/`: `.claude-plugin/plugin.json` + `skills/{init,plan,build,review}/SKILL.md` using `` !`shifts-fetch skill <name>` ``.
  - `plugins/nightshift/`: `.claude-plugin/plugin.json` + `skills/nightshift/SKILL.md` using `` !`shifts-fetch skill nightshift` ``.
- **Portable skills (`.agents/skills/`):**
  - Standard `agentskills.io` `SKILL.md` files for `dayshift-init`, `dayshift-plan`, `dayshift-build`, `dayshift-review`, `nightshift` — zero vendor syntax, instructs the agent to run `shifts-fetch skill <name>` on turn 1.
- **`install.sh`:**
  - Supports `--global` (installs `.agents/skills/` to `~/.agents/skills/` and links `bin/shifts-fetch` + `bin/nightshift` to `~/.local/bin/`) and `--repo <path>` (copies `.agents/skills/` into `<path>/.agents/skills/`), plus `--check` (validates repo integrity without modifying files).
