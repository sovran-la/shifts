# shifts — v1 Specification

## Goals

One standalone, public, zero-infrastructure kit shipping two plugins from a single repo (`dayshift` and `nightshift`), backed by shared canonical agent seats, living specs (`docs/specs/`), plans (`docs/plans/`), todos (`docs/todo/`), deterministic verification, and runtime prompt composition (`shifts-fetch`).

- **Zero external runtime dependencies:** Python 3 stdlib + POSIX shell + `git` + `gh` (for PR/issue operations).
- **Specs, plans, and todos as v1 defaults:** `/dayshift:init` creates living specs (`docs/specs/`), `/dayshift:plan` and `/dayshift:build` keep specs and `docs/todo/` in sync, and `--fast` provides a prototype escape hatch. Optional portable CI/semver `--gates` are v2.
- **Humans own decisions; agents execute settled contracts.** Interactive planning is the default; non-interactive execution runs only when an approved plan, issue, or todo leaves zero open questions.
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
│   ├── nightshift_cli.py          # Flags (--tracker auto|issues|todo) and --dry-run
│   ├── nightshift_runner.py       # One run: preflight, tracker selection, scheduling, cleanup, report
│   ├── nightshift_unit.py         # One unit: classify, build, verify, review, PR, CI, ready
│   ├── nightshift_review.py       # Python-owned clean-context reviewer subprocess + bounded fix pass
│   ├── nightshift_state.py        # Per-checkout todo_state.json SHA-256 poison-retry cache
│   ├── nightshift_model.py        # Settings, units, spec areas, disjoint selection
│   ├── nightshift_todo.py         # Spec-area discovery, docs/todo/ queue, open-PR dedup, cleanup checks
│   ├── nightshift_pr.py           # PR title/body rendering, publishing, finalization
│   ├── nightshift_lock.py         # Atomic run.lock with local PID + hostname liveness checks
│   ├── nightshift_git.py          # Main checkout, base, worktrees, push
│   ├── nightshift_gh.py           # gh: queue, labels, PRs, permissions
│   ├── nightshift_trust.py        # Who approved an issue, and edits since
│   ├── nightshift_ci.py           # Waiting for CI on one commit
│   ├── nightshift_verify.py       # Reads and runs the verifier
│   ├── nightshift_agent.py        # Worker commands, push ban env, prompts, result files
│   └── nightshift_report.py       # Report text and rotation
├── scripts/
│   ├── check.sh                   # What install.sh --check runs
│   ├── run_e2e.sh                 # Offline + --live end-to-end suite runner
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
│   │   ├── init.md                # /dayshift:init (verifier + living specs + adoption plan)
│   │   ├── plan.md                # /dayshift:plan (interactive design -> docs/plans/)
│   │   ├── build.md               # /dayshift:build (default T1 with specs/plans + --fast T0 escape hatch)
│   │   ├── review.md              # /dayshift:review (plan/spec/todo-aware fast default, --deep opt-in)
│   │   └── nightshift.md          # /nightshift (worker jobs: classify, build, review, fix-review, fix-ci)
│   └── templates/
│       ├── AGENTS.md              # Repo harness template (single ## Verifier + specs/plans/todo rules)
│       ├── CLAUDE.md              # @AGENTS.md import
│       ├── REVIEW.md              # Concrete-trigger review standard template
│       ├── SPEC.md                # docs/specs/SPEC.md index template
│       ├── area-spec.md           # docs/specs/<area>.md caller-visible behavior template
│       ├── plan.md                # docs/plans/YYYY-MM-DD-<slug>.md template
│       ├── todo.md                # docs/todo/<area>-<slug>.md bug todo template
│       └── untested.md            # docs/todo/<area>-untested.md untested statements template
├── trackers/
│   ├── github-issues.md           # Labels, trust rules, and the decision comment
│   └── todo-dir.md                # docs/todo/ queue, unattended-fix test, cleanup, open-PR dedup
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
└── tests/                         # unittest + tests/e2e/ suite
```

## Contracts

### 1. Frontmatter & `extends:` Resolution (`shifts_lib/frontmatter.py`, `shifts_lib/resolve.py`)

- Closed YAML subset: scalar `key: value`, one-level maps (`tools:`, `disallowed:`, `hooks:`), flow lists (`[a, b]`) and block lists (`- a`), `#` comments. Reject malformed or unknown `tools:`/`hooks:` keys with line numbers rather than silently ignoring them.
- A leading UTF-8 byte order mark and blank lines above the opening fence are skipped. YAML block scalars (`|`, `>`) are rejected.
- `extends:` is single-parent, resolved recursively with cycle detection.
- Bodies concatenate parent-first, separated by a blank line.
- `runtime`, `model`, `tools`, `disallowed`, `name` are **last-writer-wins**.
- `hooks` folds per key (`pre_work`, `post_work`, `timeout_secs`); `""` explicitly opts out.
- **`runtime` and `hooks` are for external agent daemons.** shifts validates and folds both keys so the files stay compatible, but never runs a hook. Its only use of `runtime` is that `--emit claude` skips, with a message, a seat meant for another runtime.
- **Canonical delegation:** `core-builder.md` declares `agent` in `tools.builtin`. `--emit claude` maps:
  - `read` -> `Read`, `write` -> `Write`, `edit` -> `Edit`, `bash` -> `Bash`, `grep` -> `Grep`, `glob` -> `Glob`
  - `agent` -> `Agent`, `SendMessage`
  - `mcp` entries `server.tool` / `server.*` -> `mcp__server__tool` / `mcp__server__*`
- Overlay search order: `SHIFTS_OVERLAY_DIR` (when set) overrides names in `<repo>/core/agents/`, allowing thin leaf types (`builder.md` extending `core-builder`, `default.md` extending `core-default`) without modifying core files.
- An overlay leaf that extends a dispatchable core seat also reaches the core seats built on it: `reviewer.md` extending `core-reviewer` applies to `reviewer-deep`, except for its `name`. Leaves of the base seats (`default.md`, `coding.md`) stay seats of their own. A leaf that does not extend its core seat is a replacement for that one seat only.

### 2. `bin/shifts-fetch`

Subcommands:
- `shifts-fetch skill <name>` — prints canonical prompt for `<name>` (`init`, `plan`, `build`, `review`, `nightshift`). Prepends a one-line HTML provenance comment (`<!-- shifts ... -->`). When `nightshift` is fetched, appends both `trackers/github-issues.md` and `trackers/todo-dir.md`.
- `shifts-fetch agent <name>` — resolves the full `extends:` chain for `<name>` (respecting `SHIFTS_OVERLAY_DIR`) and prints the assembled body.
- `shifts-fetch template <name>` — prints `core/templates/<name>` from the 8-template allowlist (`AGENTS.md`, `CLAUDE.md`, `REVIEW.md`, `SPEC.md`, `area-spec.md`, `plan.md`, `todo.md`, `untested.md`).
- `shifts-fetch --emit claude --out <dir>` — renders flattened Claude Code subagent `.md` files (with frontmatter `name`, `description`, `tools`, optional `model`) into `<dir>` for all non-base seats (`builder`, `reviewer`, `reviewer-deep`, `reader`, plus any overlay leaves). Refuses to write through a symbolic link or over a file it did not generate.
- `skill` and `agent` output names this copy of `shifts-fetch` by its full path when `PATH` would find another one or none, so a prompt's own commands always work.

Environment:
- `SHIFTS_REPO`: overrides the shifts repo root (for live dev against uncommitted edits). Defaults to the repo containing `bin/shifts-fetch`.
- `SHIFTS_OVERLAY_DIR`: optional directory of thin `extends:` `.md` overlay files.
- Strict path validation: reject `..`, slashes in names, unknown targets, missing files — exit non-zero with clear stderr message (fail closed).

### 3. Lean Fast Reviewer (`core/agents/core-reviewer.md`) & Deep Reviewer (`core/agents/core-reviewer-deep.md`)

- **Fast Reviewer (~60–80 lines):**
  - Default model: `opus` (overridable). Read-only tools (`builtin: [read, bash, grep, glob]`).
  - Reads **only**: the settled plan/contract, touched `docs/specs/`, `REVIEW.md`, the diff, callers/neighbors of changed code, and verifier output. No whole-repo mapping ceremony.
  - Silent on anything deterministic checks (formatter, linter, typechecker, tests) enforce.
  - **Concrete-trigger rule for Blocking findings:** must name the concrete failing input/state, reachable caller path, and visible consequence (crash, wrong output, data loss, security bug, or broken spec/contract statement).
  - **No monograph:** returns a short structured block directly (`Verdict: pass | needs-fixes`, numbered Blocking findings with `file:line`, trigger, and suggested fix, plus optional 1-line Minors). Writes a report file only when explicitly requested by a brief.
  - Supports **Paired Review** mode (prepares from plan/specs before code exists, then reviews commit SHA + base + test output with zero builder rationale).
- **Deep Reviewer (`core/agents/core-reviewer-deep.md`, `extends: core-reviewer`):**
  - Used for `--deep` or automatically when a diff touches concurrency, persistence, or auth/security.
  - Adds adversarial self-check, negative controls on validation gates, isolated `$probe` worktree mutations, and optional brief-requested report output.

### 4. The 5 Core Skills (`core/skills/`)

- **`init.md` (`/dayshift:init`):**
  - Discovers repo build/lint/typecheck/test commands, baselines them once, and joins what exists into **one single-line shell command** recorded in the only code block under `## Verifier` in `AGENTS.md` (does not block when a repo has no tests yet — omits `## Verifier` only when no checks exist at all, and notes that `nightshift` requires a green verifier).
  - Chooses one of three spec paths:
    1. **Already initialized (`docs/specs/SPEC.md` exists):** refuses to overwrite specs; offers only to refresh `AGENTS.md`/`## Verifier`/`CLAUDE.md`/`REVIEW.md`.
    2. **Greenfield repo:** fast interactive path drafting `docs/specs/SPEC.md`, initial area spec(s), `AGENTS.md`, `CLAUDE.md`, and `REVIEW.md`.
    3. **Existing codebase without `docs/specs/SPEC.md`:** walks code and git history through 3 checkpoints — **Checkpoint 1** (area map) -> parallel read-only `reader` subagents per area -> **Checkpoint 2** (*"Code is evidence, not truth"*: confirmed/undecided bugs stay out of specs and go to `docs/todo/<area>-<slug>.md`; untested statements go to `docs/todo/<area>-untested.md`) -> cross-check invariants -> **Checkpoint 3** (`docs/plans/YYYY-MM-DD-adopt-shifts.md` with `change: none`, confirmed `REVIEW.md` rules, and non-destructive merge into `AGENTS.md` + `CLAUDE.md`).
- **`plan.md` (`/dayshift:plan`):** Reads `docs/specs/SPEC.md`, touched area specs, and `docs/todo/` (using parallel `reader`s if surface is wide), works through forced choices interactively until `Open questions` is `None.`, and writes `docs/plans/YYYY-MM-DD-<slug>.md` (`title`, `specs`, `change`, optional `spec-first: true` only if requested). Out-of-scope bugs go to `docs/todo/`.
- **`build.md` (`/dayshift:build`):**
  - Default (T1): builds from a settled plan in `docs/plans/` (or settles one interactively first on a raw prompt). Commits in clean order: **plan -> spec diff (if any) -> code + tests (deleting resolved bug todos and trimming/deleting `-untested.md`)**. Records out-of-scope bugs in `docs/todo/`. Pairs a lean fast reviewer (auto-escalating to `reviewer-deep` on high-risk areas; bounded at max 3 rounds).
  - `--fast` (T0): prototype escape hatch — skips specs, plans, and paired review for rapid exploration, and explicitly reminds the user on finish that specs, plans, and review were skipped.
  - Git defaults: stay on current feature branch and commit locally; if on `main`/`master`, create `dayshift/<slug>`; push / open PR only on `--pr` or inside `nightshift`.
  - **Durable contract:** the first commit ends with `Contract:` holding the plan path (`Contract: docs/plans/...`), issue number, or inline contract text; `--pr` puts it under `## Contract`.
  - Clean single-session fallback when nested subagents are unavailable (never silently self-reviews in builder context).
- **`review.md` (`/dayshift:review`):** Clean-context review of current branch or PR against `docs/plans/`, touched `docs/specs/`, `docs/todo/`, and `REVIEW.md` (falling back to PR `## Contract` or commit `Contract:` when a repo has no `docs/plans/`). Verifies code matches specs and resolved todos were cleaned up (`--deep` optional; auto-escalates high-risk hunks).
- **`nightshift.md` (`/nightshift`):** Unattended worker judgment for both GitHub Issues and `docs/todo/` items, across clean-context jobs (`classify`, `build`, `review`, `fix-review`, `review-fix`, `fix-ci`, `review-ci`), each writing one JSON result file.

### 5. `bin/nightshift` Runner

`nightshift [--limit N] [--max N] [--base BRANCH] [--model MODEL] [--runtime claude|codex] [--tracker auto|issues|todo] [--repo PATH] [--dry-run]`

Python owns every step with one right answer. Workers never push, open a PR, or change a label.

- **`--dry-run`** prints the checkout, state directory, base, resolved tracker description, settings, and worker commands. It creates no file or directory, takes no lock, and calls neither GitHub nor an agent. An active lock is a note on stderr.
- **Main checkout & lock:** resolved from anywhere in it or a linked worktree. `<main-checkout>.nightshift/run.lock` is created atomically (JSON carrying `run`, `started`, `pid`, `hostname`) and released however the run ends (including errors, SIGINT, SIGTERM, SIGHUP). When a lock already exists with the local `hostname` and a dead `pid` (`ProcessLookupError`), Nightshift atomically reclaims the stale lock under a directory lock and notes the reclamation in `report.md`; live PIDs, `PermissionError`, foreign hostnames, or unparseable locks refuse with exit 3.
- **Preflight:** fetch the base, then run the base's own verifier in a clean worktree. A red base, or an `AGENTS.md` without exactly one verifier command, stops the run before any worker starts.
- **Tracker selection (`--tracker auto|issues|todo`, default `auto`) & poison-retry suppression:**
  - `issues`: open GitHub issues labeled `nightshift` (oldest first, `--limit 1000`), minus any closed by an open PR, with maintainer label/edit trust checks and write-access comment filtering. When an issue ends stuck without opening a PR, Nightshift swaps `nightshift` -> `nightshift-stuck` (created with `--force` in `ensure_labels`) so future runs do not retry it automatically until a person re-adds `nightshift`.
  - `todo`: markdown files in `docs/todo/` on the base branch (`<area>-<slug>.md` bug todos and `<area>-untested.md` untested-statement todos). Never creates or edits GitHub issue labels. Outcomes of `needs-decision` and `stuck` are cached in `<state-dir>/todo_state.json` keyed by repo-relative path + content SHA-256; subsequent runs skip unchanged files with zero LLM calls and automatically re-queue when the file is edited.
  - `auto`: uses `issues` when open `nightshift`-labeled GitHub issues exist; otherwise uses `todo` when `docs/todo/*.md` files exist; otherwise defaults to empty `issues`.
  - **Lightweight PR queries:** `open_prs()` omits `files` on its `--limit 1000` `gh pr list` GraphQL query. Only `--tracker todo` (when queued todo units remain) issues a separate bounded `--limit 100 --json number,files` query for deleted-file dedup.
- **Spec-area discovery & one-unit-per-area scheduling:** when `docs/specs/` exists, canonical area names come from `docs/specs/<area>.md` (excluding `SPEC.md`). Todo filenames match by longest canonical area prefix (fallback `no-area-spec`). Issue classifiers also receive canonical `spec areas`. Because Nightshift never merges and `base_sha` never advances during a run, Nightshift schedules **at most one unit per area per run** (including at most one `no-area-spec` unit); disjoint areas run in parallel up to `--limit` (capped at `--max`), and additional same-area units are **deferred** (`Deferred (area busy)`) to the next run.
- **`docs/todo/` unattended-fix test, cleanup & open-PR dedup:**
  - Bug todos require a concrete `What was intended` (not `Undecided`/blank) and `Callers could depend on the current behavior: No`; otherwise Nightshift records the exact open decision in `report.md` (and caches its SHA-256 in `todo_state.json`) without spawning a worker, branching, or touching the file.
  - `-untested.md` files run as one unit per file, skipping individual statements already listed as `- Covers: "<statement>"` in any open PR body; bug todos already deleted or explicitly resolved by an open PR are skipped.
  - Before marking a todo PR ready, Python verifies the worker deleted the bug todo (or removed covered statements from `-untested.md` and deleted it if empty). Missing cleanup leaves the PR a draft explaining why.
- **Clean-context review, deterministic push ban, CI, Ready & Cleanup:**
  - **Deterministic push ban:** every worker subprocess receives `GIT_CONFIG_COUNT` / `GIT_CONFIG_KEY_*` / `GIT_CONFIG_VALUE_*` (preserving any existing `GIT_CONFIG_COUNT` entries) setting `remote.origin.pushurl = disabled://nightshift-no-push`, blocking `git push` at the `git` binary level across all runtimes while Python's own push runs cleanly without it.
  - **Separate clean-context review:** Python ignores any builder self-reported review status. After verifying commits with the base's verifier, Python spawns a separate fresh reviewer subprocess (`reviewer`, or `reviewer-deep` when the diff touches high-risk paths/patterns) given only the contract, `base..head` diff, and verifier output (zero builder conversation/rationale). Blocking findings trigger at most one bounded `fix-review` pass, Verifier re-run, and `review-fix` re-check; unresolved findings leave the PR a draft.
  - **Publishing & `fix-ci` review:** push without force, open draft PR (`Closes #N` for issues; `Resolves`/`Updates docs/todo/...` + `- Covers:` for todos, title prefixed `Nightshift:`), poll CI up to 30 minutes on exact pushed SHA (two matching looks; no CI config/base checks skips wait), allow at most one `fix-ci` attempt, and when `fix-ci` passes CI, run that same clean-context reviewer (`review-ci`) on `pre_fix_sha..head_sha` before `gh pr ready` (Blocking or malformed review leaves the PR a draft). Mark ready only when verifier + review + CI all pass (never merge), remove clean worktrees (keeping branches), rotate previous `report.md` under `reports/`, write and print `report.md`, release lock.
- **Codex** is experimental. Build workers need the shared git directory to be writable, which includes its hooks and config. See the README.

### 6. Packaging & `install.sh`

- **Claude Code plugins** are standalone: `claude plugin install` is the only step. Each carries copies of the files it needs (including all 8 templates and, for `nightshift`, both trackers), written by `scripts/sync_plugins.py`, and `install.sh --check` fails if any copy has drifted.
  - `plugins/dayshift/`: `skills/{init,plan,build,review}/SKILL.md` using `` !`"${CLAUDE_PLUGIN_ROOT}/bin/shifts-fetch" skill <name>` ``.
  - `plugins/nightshift/`: `skills/nightshift/SKILL.md`, the same way, plus `bin/nightshift`.
  - `SHIFTS_REPO` still points the bundled `shifts-fetch` at a live checkout.
- **Portable skills (`.agents/skills/`):** Standard `agentskills.io` `SKILL.md` files for `dayshift-init`, `dayshift-plan`, `dayshift-build`, `dayshift-review`, `nightshift` — zero vendor syntax, instructs the agent to run `shifts-fetch skill <name>` on turn 1.
- **`install.sh`:** Supports `--global`, `--repo <path>`, and `--check`, refuses to overwrite locally modified skills or unrecognized links without `--force`, and rolls back atomically on failure.
