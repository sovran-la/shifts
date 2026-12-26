# shifts

**Dayshift** while you're at your desk. **Nightshift** while you sleep.

`shifts` is a standalone, zero-infrastructure agentic development kit. It is built for Claude Code, and ships the same prompts as portable skills for other agents. See [what has been tested](#what-has-been-tested).

## Two shifts, one repo

- **`dayshift`** — interactive, human-in-the-loop workflows where you own the decisions and agents execute settled contracts fast:
  - `/dayshift:init` — discover your repo's deterministic verifier (lint, typecheck, tests) and drop a lightweight `AGENTS.md` + `REVIEW.md` harness.
  - `/dayshift:plan` — interactive design and contract walkthrough until no open questions remain.
  - `/dayshift:build` — execute a settled contract (or settle open questions first on raw prompts) with a builder + lean paired reviewer.
  - `/dayshift:review` — fast, concrete-trigger diff and contract review (`--deep` opt-in for high-risk audits).
- **`nightshift`** — unattended overnight runner that works through a queue of GitHub Issues (labeled `nightshift`), refuses to guess on ambiguous or breaking items (comments with the open decision and swaps the label to `needs-decision`), runs parallel per-area worktrees with deterministic checks + one round of clean review, opens PRs, never merges them, and leaves a morning report.

## Install

You need `git`, Python 3.9 or newer, and an authenticated `gh` for PRs and issues.
There is nothing else to install.

### Claude Code

```sh
claude plugin marketplace add sovran-la/shifts
claude plugin install dayshift@shifts
claude plugin install nightshift@shifts
```

That is the whole install. Each plugin carries its own copy of the prompts and the
commands it needs, and works without the other.

### Portable (Antigravity, Codex, Cursor, raw CLI)

```sh
git clone https://github.com/sovran-la/shifts
cd shifts
./install.sh --global
```

This installs the portable skills into `~/.agents/skills/` and links
`shifts-fetch` and `nightshift` into `~/.local/bin/`, which has to be on your
`PATH`. Keep the clone: the links point into it, and `git pull` updates the prompts.
Run it again after an update. It refuses to replace a skill you edited or a link it
does not recognise unless you add `--force`, and it finishes or changes nothing.

The global install covers any agent that reads `~/.agents/skills/`. To commit the
skills to one repo instead, run `./install.sh --repo /path/to/repo`. Whoever uses
them still needs `shifts-fetch` on `PATH`.

### What has been tested

| Runtime | Dayshift | Nightshift workers |
|---|---|---|
| Claude Code | Supported: plugin install and prompt loading tested live | Supported: tested live with real workers against a stand-in for GitHub, not yet on a real queue |
| Codex CLI | Experimental: portable skills, not run | Experimental: `--runtime codex`, flags not run against a real install |
| Antigravity, Cursor, others that read `.agents/skills/` | Experimental: portable skills, not run | Not available |

## Run a nightshift

Your repo needs a passing verifier: one shell command in a code block under
`## Verifier` in `AGENTS.md`. `/dayshift:init` writes it. Label the issues you want
built `nightshift`, then:

```sh
nightshift --dry-run              # show the plan; changes nothing
nightshift --limit 3 --max 5      # run it
```

If you installed only the plugin, use `/nightshift:nightshift` instead. A run can
take hours, so your own terminal is the better place for a long one.

`nightshift` itself does everything that has one right answer: the lock, worktrees,
running your verifier, pushing, PRs, labels, waiting for CI, and the report. Agents
decide whether an issue is settled, build it, and review it. `nightshift --help`
lists every flag.

- **Issues** move from `nightshift` to `needs-decision` with a question, or to
  `nightshift-pr` with a PR. If you close that PR without merging, the issue is not
  built again until you add `nightshift` back.
- **PRs** are marked ready only when the verifier, one clean review, and CI all
  passed. Anything else stays a draft that says why.
- **Files** live in `<your-checkout>.nightshift/`, next to your checkout: the lock,
  `report.md`, earlier reports, and the logs of each run. If the process is killed
  outright, delete `run.lock` once you are sure it is gone.

### Who can start work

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
standalone plugin copies, `install.sh` workflows and drift checks, overlay chains
and `--emit claude`, and full `nightshift` runs against a real bare `origin.git`
remote with stand-in `gh` and worker CLIs. Add `--live` to also run
`./install.sh --check`, `claude plugin validate --strict`, and a standalone
plugin load smoke check when `claude` is on `PATH`.

Set `SHIFTS_REPO` to a checkout to try uncommitted prompt edits. The installed
plugins honour it too.

The files under `plugins/*/{bin,core,shifts_lib,trackers}` are copies. Edit the
originals at the repo root, then run `scripts/sync_plugins.py`. `./install.sh
--check` fails while a copy is out of date.

See [docs/v1-spec.md](docs/v1-spec.md) for the v1 architecture and CLI contracts.

## License

[MIT](LICENSE)
