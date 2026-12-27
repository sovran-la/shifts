# shifts

**Dayshift** while you're at your desk. **Nightshift** while you sleep.

`shifts` is a standalone, zero-infrastructure agentic development kit. It is built for Claude Code, and ships the same prompts as portable skills for other agents. See [what has been tested](#what-has-been-tested).

## Two shifts, one repo

- **`dayshift`** — interactive, human-in-the-loop workflows built around living specs (`docs/specs/`), plans (`docs/plans/`), and known work (`docs/todo/`):
  - `/dayshift:init` — discover your repo's deterministic verifier, generate living specs (`docs/specs/`), capture suspected bugs and untested statements in `docs/todo/`, and write `AGENTS.md`, `CLAUDE.md`, and `REVIEW.md`.
  - `/dayshift:plan` — read specs and `docs/todo/`, work through forced choices interactively until no open questions remain, and save a settled plan in `docs/plans/`.
  - `/dayshift:build` — execute a settled plan in clean commit order (plan -> spec diff -> code + tests + todo cleanup) with a builder + lean paired reviewer, or pass `--fast` as a prototype escape hatch that skips specs, plans, and review.
  - `/dayshift:review` — fast, concrete-trigger diff review against `docs/plans/`, `docs/specs/`, `docs/todo/`, and `REVIEW.md` (`--deep` opt-in for high-risk audits).
- **`nightshift`** — unattended overnight runner that works through either GitHub Issues (labeled `nightshift`) or `docs/todo/` items (`--tracker auto|issues|todo`), refuses to guess on ambiguous or breaking items, runs parallel per-area worktrees with deterministic checks + one round of clean review, opens PRs, never merges them, and leaves a morning report.

*(Optional portable CI and semver `--gates` are planned for v2.)*

## Install

You need `git`, Python 3.9 or newer, and an authenticated `gh` for PRs and issues.
There is nothing else to install.

### Claude Code

```sh
claude plugin marketplace add sovran-la/shifts
claude plugin install dayshift@shifts
claude plugin install nightshift@shifts
```

That is the whole install. Each plugin carries its own copy of the prompts, templates,
and commands it needs, and works without the other.

### Portable (Antigravity, Codex, Cursor, raw CLI)

```sh
git clone https://github.com/sovran-la/shifts
cd shifts
./install.sh --global
```

This installs the portable skills into `~/.agents/skills/` and links
`shifts-fetch`, `dayshift`, and `nightshift` into `~/.local/bin/`, which has to be
on your `PATH`. Keep the clone: the links point into it, and `git pull` updates the
prompts. Run it again after an update. It refuses to replace a skill you edited or a
link it does not recognise unless you add `--force`, and it finishes or changes
nothing.

The global install covers any agent that reads `~/.agents/skills/`. To commit the
skills to one repo instead, run `./install.sh --repo /path/to/repo`. Whoever uses
them still needs `shifts-fetch` on `PATH`.

### What has been tested

| Runtime | Dayshift | Nightshift workers |
|---|---|---|
| Claude Code | Supported: tested live across 4 real repos (`init --pr`, `plan`, `build`, `review`, `reviewer-deep`) | Supported: tested live against real GitHub Issues, `docs/todo/`, and GitHub Actions CI (including path-filtered workflows and linked worktrees) |
| Codex CLI | Experimental: portable skills, not run | Experimental: `--runtime codex`, flags not run against a real install |
| Antigravity, Cursor, others that read `.agents/skills/` | Experimental: portable skills, not run | Not available |

## Run a nightshift

Your repo needs a passing verifier: one shell command in a code block under
`## Verifier` in `AGENTS.md`. `/dayshift:init` writes it. Queue work either by
labeling GitHub issues `nightshift` or by keeping bug/untested items in `docs/todo/`,
then:

```sh
nightshift --dry-run                      # show the plan; changes nothing
nightshift --limit 3 --max 5              # default: --tracker auto
nightshift --tracker todo --limit 2       # work only docs/todo/*.md
nightshift --tracker issues --limit 3     # work only GitHub issues labeled nightshift
nightshift --isolated --tracker issues    # strip user MCPs, auto-memory, and ~/.claude/CLAUDE.md
dayshift --isolated                       # launch isolated Claude Code with dayshift loaded
```

If you installed only the plugin, use `/nightshift:nightshift` instead. A run can
take hours, so your own terminal is the better place for a long one.

`nightshift` itself does everything that has one right answer: the lock, worktrees,
spec-area batching, running your verifier, pushing, PRs, labels, waiting for CI, and
the report. Agents decide whether an item is settled, build it, and review it.
`nightshift --help` lists every flag.

- **Trackers (`--tracker auto|issues|todo`):** `auto` (default) runs open GitHub
  issues labeled `nightshift` when any exist, and otherwise falls back to
  `docs/todo/*.md`. Pass `--tracker issues` or `--tracker todo` to select one
  explicitly.
- **GitHub Issues:** move from `nightshift` to `needs-decision` with a question,
  to `nightshift-pr` with a PR, or to `nightshift-stuck` if a run gets stuck without
  opening a PR. Closed unmerged PRs and `nightshift-stuck` issues are not retried
  automatically until you add `nightshift` back.
- **`docs/todo/` items:** bug todos (`docs/todo/<area>-<slug>.md`) run unattended
  only when `What was intended` is concrete and `Callers could depend on the current
  behavior` is `No`; fix PRs delete the todo file (and update `docs/plans/` and
  `docs/specs/` when behavior changes). Untested-statement todos
  (`docs/todo/<area>-untested.md`) skip items already listed as `- Covers:` in open
  PRs, remove covered items, and delete the file when empty. Ambiguous or stuck
  todos are left untouched, reported in `report.md`, and cached by content SHA-256
  in `todo_state.json` so future runs skip them with zero LLM calls until the file
  is edited.
- **One unit per area per run:** when `docs/specs/<area>.md` files exist, disjoint
  areas run in parallel while at most one unit per area runs in a given Nightshift
  run (including at most one `no-area-spec` unit); additional same-area units are
  deferred (`Deferred (area busy)`) to the next run instead of colliding on the same
  base commit.
- **Clean-context review & push ban:** workers are blocked from running `git push`
  via `remote.origin.pushurl` (`GIT_CONFIG_COUNT`), so only `nightshift` pushes.
  Python never trusts builder self-certification: after the verifier passes, Python
  launches a separate clean-context reviewer subprocess (`reviewer` or
  `reviewer-deep` on high-risk diffs) — and also reviews any `fix-ci` commit before
  marking a PR ready. Anything with unresolved Blocking findings, failed checks, or
  missing cleanup stays a draft that says why.
- **Opt-in clean-room isolation (`--isolated` or `SHIFTS_ISOLATED=1`):** by default,
  both `dayshift` and `nightshift` inherit your normal Claude Code environment
  (configured MCPs, memory, and user `CLAUDE.md`). Pass `--isolated` (or set
  `SHIFTS_ISOLATED=1`) to strip user MCPs, auto-memory, user `CLAUDE.md`, and default
  tool attribution while keeping OAuth auth and the repo's `CLAUDE.md`/`AGENTS.md` —
  useful for E2E tests and unattended runs on public repos.
- **Files & lock:** live in `<your-checkout>.nightshift/`, next to your checkout:
  `run.lock` (JSON with `pid` and `hostname`), `todo_state.json`, `report.md`,
  earlier reports, and run logs. Stale locks from a dead local PID are reclaimed
  automatically and noted in `report.md`; live local PIDs and foreign-host locks are
  refused.

### Who can start work (GitHub Issues)

A nightshift runs what issues ask for, on your machine, with your credentials. So:

- The `nightshift` label counts only if someone with write access added it.
- The label approves the issue as it was at that moment. If anyone without write
  access edits the title or description afterwards, the issue goes back with
  `needs-decision`. Adding the label again approves the new text. Read the issue
  right before you label it: an edit made just before counts as approved.
- Agents see only comments from people with write access.
- Nothing is ever merged for you.

### Codex workers and your git hooks

`--runtime codex` runs workers in Codex's sandbox, with network access. A commit
made in a worktree writes to your checkout's `.git` directory, so build workers can
write there too, and that includes `.git/hooks` and `.git/config`. Code run by a
worker could leave a hook or a setting there that later runs **outside** the
sandbox, the next time you or `nightshift` use git. Use a separate clone for Codex
runs, and check `.git/hooks` and `.git/config` afterwards. Claude Code workers have
no such sandbox to escape: they run with your account's access in `auto`
permission mode.

## Customise the agents

Point `SHIFTS_OVERLAY_DIR` at a directory of small files that extend a core seat:

```markdown
---
extends: core-builder
model: sonnet
---
Always update CHANGELOG.md.
```

Saved as `builder.md`, that replaces the `builder` seat everywhere. A
`reviewer.md` that extends `core-reviewer` applies to `reviewer-deep` as well,
including any `model:` it sets. To give the deep reviewer its own, add a
`reviewer-deep.md` that extends `core-reviewer-deep`.

To register the seats as Claude Code subagents, run
`shifts-fetch --emit claude --out ~/.claude/agents`.

## Develop

```sh
python3 -m unittest discover -s tests
./scripts/run_e2e.sh
./scripts/run_e2e.sh --live
./install.sh --check
```

`./scripts/run_e2e.sh` runs the offline end-to-end suite (`tests/e2e/`) covering
standalone plugin copies (all 8 templates and both trackers), `install.sh` workflows
and drift checks, overlay chains and `--emit claude`, and full `nightshift` runs for
both GitHub Issues and `docs/todo/` (`--tracker auto|todo`) against a real bare
`origin.git` remote with stand-in `gh` and worker CLIs. Add `--live` to also run
`./install.sh --check`, `claude plugin validate --strict`, and a standalone plugin
load smoke check when `claude` is on `PATH`.

Set `SHIFTS_REPO` to a checkout to try uncommitted prompt edits. The installed
plugins honour it too.

The files under `plugins/*/{bin,core,shifts_lib,trackers}` are copies. Edit the
originals at the repo root, then run `scripts/sync_plugins.py`. `./install.sh
--check` fails while a copy is out of date.

See [docs/v1-spec.md](docs/v1-spec.md) for the v1 architecture and CLI contracts.

## License

[MIT](LICENSE)
