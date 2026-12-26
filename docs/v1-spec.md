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
│   └── nightshift                 # Unattended runner
├── shifts_lib/                    # Small stdlib Python package (each module <300 lines)
│   ├── __init__.py
│   ├── frontmatter.py             # Closed YAML-subset parser
│   ├── resolve.py                 # Single-parent extends: resolver + tool mapping
│   ├── fetch.py                   # Core prompt composer & --emit claude renderer
│   ├── proc.py                    # Child processes: time limits, process groups, stopping
│   ├── nightshift_cli.py          # Flags and --dry-run
│   ├── nightshift_runner.py       # One run: preflight, queue, batches, cleanup, report
│   ├── nightshift_unit.py         # One issue: classify, build, verify, PR, CI, ready
│   ├── nightshift_model.py        # Settings, units, code areas, batching
│   ├── nightshift_git.py          # Main checkout, lock, base, worktrees, push
│   ├── nightshift_gh.py           # gh: queue, labels, PRs, permissions
│   ├── nightshift_trust.py        # Who approved an issue, and edits since
│   ├── nightshift_ci.py           # Waiting for CI on one commit
│   ├── nightshift_verify.py       # Reads and runs the verifier
│   ├── nightshift_agent.py        # Worker commands, prompts, result files
│   └── nightshift_report.py       # Report text and rotation
├── scripts/
│   ├── check.sh                   # What install.sh --check runs
│   └── sync_plugins.py            # Vendors files into plugins/; --check finds drift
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
│   │   └── nightshift.md          # /nightshift (worker jobs: classify, build + review, fix-ci)
│   └── templates/
│       ├── AGENTS.md              # Minimal Base Mode repo harness template
│       ├── CLAUDE.md              # @AGENTS.md import
│       └── REVIEW.md              # Concrete-trigger review standard template
├── trackers/
│   └── github-issues.md           # Labels, trust rules, and the decision comment
├── plugins/                       # Self-contained; bin/, shifts_lib/, core/, trackers/ are copies
│   ├── dayshift/
│   │   ├── .claude-plugin/plugin.json
│   │   ├── bin/ shifts_lib/ core/ LICENSE
│   │   └── skills/{init,plan,build,review}/SKILL.md
│   └── nightshift/
│       ├── .claude-plugin/plugin.json
│       ├── bin/ shifts_lib/ core/ trackers/ LICENSE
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
- A leading UTF-8 byte order mark and blank lines above the opening fence are skipped. YAML block scalars (`|`, `>`) are rejected.
- `extends:` is single-parent, resolved recursively with cycle detection.
- Bodies concatenate parent-first, separated by a blank line.
- `runtime`, `model`, `tools`, `disallowed`, `name` are **last-writer-wins**.
- `hooks` folds per key (`pre_work`, `post_work`, `timeout_secs`); `""` explicitly opts out.
- **`runtime` and `hooks` are for external agent daemons.** A daemon that spawns agents from these same files can read which CLI to use and which commands to run before and after. shifts validates and folds both keys so the files stay compatible, but never runs a hook. Its only use of `runtime` is that `--emit claude` skips, with a message, a seat meant for another runtime.
- **Canonical delegation:** `core-builder.md` declares `agent` in `tools.builtin`. `--emit claude` maps:
  - `read` -> `Read`, `write` -> `Write`, `edit` -> `Edit`, `bash` -> `Bash`, `grep` -> `Grep`, `glob` -> `Glob`
  - `agent` -> `Agent`, `SendMessage`
  - `mcp` entries `server.tool` / `server.*` -> `mcp__server__tool` / `mcp__server__*`
- Overlay search order: `SHIFTS_OVERLAY_DIR` (when set) overrides names in `<repo>/core/agents/`, allowing thin leaf types (`builder.md` extending `core-builder`, `default.md` extending `core-default`) without modifying core files.
- An overlay leaf that extends a dispatchable core seat also reaches the core seats built on it: `reviewer.md` extending `core-reviewer` applies to `reviewer-deep`, except for its `name`. Leaves of the base seats (`default.md`, `coding.md`) stay seats of their own. A leaf that does not extend its core seat is a replacement for that one seat only.

### 2. `bin/shifts-fetch`

Subcommands:
- `shifts-fetch skill <name>` — prints canonical prompt for `<name>` (`init`, `plan`, `build`, `review`, `nightshift`). Prepends a one-line HTML provenance comment (`<!-- shifts ... -->`). When `nightshift` is fetched, includes `trackers/github-issues.md` cleanly.
- `shifts-fetch agent <name>` — resolves the full `extends:` chain for `<name>` (respecting `SHIFTS_OVERLAY_DIR`) and prints the assembled body.
- `shifts-fetch template <name>` — prints `core/templates/<name>` (`AGENTS.md`, `CLAUDE.md`, `REVIEW.md`).
- `shifts-fetch --emit claude --out <dir>` — renders flattened Claude Code subagent `.md` files (with frontmatter `name`, `description`, `tools`, optional `model`) into `<dir>` for all non-base seats (`builder`, `reviewer`, `reviewer-deep`, `reader`, plus any overlay leaves). Refuses to write through a symbolic link or over a file it did not generate.
- `skill` and `agent` output names this copy of `shifts-fetch` by its full path when `PATH` would find another one or none, so a prompt's own commands always work.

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

- **`init.md` (`/dayshift:init`):** Discovers repo build/lint/typecheck/test commands, runs baseline once, joins whatever deterministic checks exist into **one runnable shell command**, recorded in the only code block under `## Verifier` in `AGENTS.md` (does not block if a repo has no tests yet — suggests adding a test runner as a first `/dayshift:build` task), asks one confirmation, writes `AGENTS.md`, `CLAUDE.md` (`@AGENTS.md`), and `REVIEW.md`.
- **`plan.md` (`/dayshift:plan`):** Interactive design & contract with the user. Reads relevant code first (spawning parallel read-only `reader`s if the surface is wide), surfaces every real choice the code forces, iterates until **Open questions** is empty, and outputs a concise settled contract/plan, saved word for word where a later session can read it, ready for `/dayshift:build` or `/nightshift`.
- **`build.md` (`/dayshift:build`):**
  - Given a settled plan or already-decided issue with zero open questions: goes straight to execution.
  - Given a raw prompt: inspects code first, surfaces real open questions interactively (or recommends `/dayshift:plan` if scope is large), gets sign-off, *then* executes.
  - `--fast`: T0 mode — builder + deterministic verifier, skips paired review.
  - Default: T1 mode — spawns paired fast reviewer from the settled contract while builder works, runs deterministic verifier first, then sends only commit SHA + base + test output to reviewer, fixes valid findings, stops when no new blocking finding remains (bounded at max 3 rounds; escalates to user instead of churning).
  - Git defaults: stay on current feature branch and commit locally; if on `main`/`master`, create `dayshift/<slug>`; only push / open PR on `--pr` or inside `nightshift`.
  - **Durable contract:** the first commit's message ends with a `Contract:` section holding the settled contract, or the path or issue number where it lives. With `--pr` the PR body has it under `## Contract`.
  - Clean single-session fallback when nested subagents are unavailable (never silently self-reviews in builder context).
- **`review.md` (`/dayshift:review`):** Clean-context review of current branch or PR against the recorded contract: the PR's `## Contract`, else the latest `Contract:` in the commits (`--deep` optional; auto-escalates concurrency/persistence/auth/security hunks).
- **`nightshift.md` (`/nightshift`):** The judgment in an unattended run, as three jobs. Each worker process gets one job and writes one JSON result file:
  - **classify:** `fixable` with a code `area`, or `needs-decision` with the exact question. Anything ambiguous, underspecified, or breaking needs a decision.
  - **build:** implement, verify, commit, **1 round** of fast clean review, a fresh re-checker for blocking findings (demotes on doubt), and one round of fixes.
  - **fix-ci:** one attempt at a CI failure.
  - Without a job it explains how to start a run and relay its report.

### 5. `bin/nightshift` Runner

`nightshift [--limit N] [--max N] [--base BRANCH] [--model MODEL] [--runtime claude|codex] [--repo PATH] [--dry-run]`

Python owns every step with one right answer. Workers never push, open a PR, or change a label.

- **`--dry-run`** prints the checkout, the state directory, the settings, and the worker commands. It creates no file or directory, takes no lock, and calls neither GitHub nor an agent. An active lock is a note on stderr.
- **Main checkout:** resolved from anywhere in it or in a linked worktree, including a submodule's. If git cannot say where it is, the run refuses and asks to be started there.
- **Lock:** `<main-checkout>.nightshift/run.lock`, created atomically and released however the run ends, including on an error, SIGINT, SIGTERM, or SIGHUP. An existing lock is always refused, with its age. Exit code 3.
- **Preflight:** fetch the base, then run the base's own verifier in a clean worktree of it. A red base, or an `AGENTS.md` without exactly one verifier command, stops the run.
- **Queue:** open issues labeled `nightshift`, oldest first, minus any that an open PR closes. Both lists are read with `--limit 1000`.
- **Trust:** the latest `nightshift` label must come from a user with write access, and nobody without it may have edited the title or body at or after that time. Otherwise the issue is handed back with a comment. The text that passed is saved, and is the only text workers get. Comments by people without write access are left out.
- **Handing back:** comment first, then swap `nightshift` for `needs-decision`.
- **Batches:** at most `--limit` at once and `--max` built in total, never two in overlapping areas at the same time. Each issue gets its own process and worktree under `<state-dir>/runs/<id>/`, on `nightshift/<date>-<number>-<slug>`.
- **Publishing:** the runner checks the worker's commits, runs the base's verifier on them, pushes without force, opens a draft PR, and swaps `nightshift` for `nightshift-pr`. Closing that PR unmerged therefore never requeues the issue.
- **CI:** polled for up to 30 minutes, for the exact commit pushed. No checks yet counts as pending if the repo has CI config or its base commit has checks. A result needs two matching looks, because checks register one by one.
- **Ready:** only when the verifier, the review, and CI passed (or there is no CI). Otherwise the PR stays a draft that says why. **Never merges.**
- **One failure ends one issue.** The rest of the run goes on.
- **Afterwards, always:** remove worktrees with nothing unsaved in them (never a branch), file the last report as `reports/report-<its own run id>.md`, write `report.md`, print it, release the lock.
- **Codex** is experimental. Build workers need the shared git directory to be writable, which includes its hooks and config. See the README.

### 6. Packaging & `install.sh`

- **Claude Code plugins** are standalone: `claude plugin install` is the only step. Each carries copies of the files it needs, written by `scripts/sync_plugins.py`, and `install.sh --check` fails if one has drifted.
  - `plugins/dayshift/`: `skills/{init,plan,build,review}/SKILL.md` using `` !`"${CLAUDE_PLUGIN_ROOT}/bin/shifts-fetch" skill <name>` ``.
  - `plugins/nightshift/`: `skills/nightshift/SKILL.md`, the same way, plus `bin/nightshift`.
  - `SHIFTS_REPO` still points the bundled `shifts-fetch` at a live checkout.
- **Portable skills (`.agents/skills/`):**
  - Standard `agentskills.io` `SKILL.md` files for `dayshift-init`, `dayshift-plan`, `dayshift-build`, `dayshift-review`, `nightshift` — zero vendor syntax, instructs the agent to run `shifts-fetch skill <name>` on turn 1.
- **`install.sh`:**
  - Supports `--global` (installs `.agents/skills/` to `~/.agents/skills/` and links `bin/shifts-fetch` + `bin/nightshift` to `~/.local/bin/`) and `--repo <path>` (copies `.agents/skills/` into `<path>/.agents/skills/`), plus `--check` (validates repo integrity without modifying files).
  - Replaces only a skill that matches a version this repo has shipped, and only a link that leads to a shifts checkout. `--force` allows the rest, but never removes a directory. Looks for every conflict first, and puts everything back if a step fails.
