# shifts

**Dayshift** while you're at your desk. **Nightshift** while you sleep.

`shifts` is a standalone, zero-infrastructure agentic development kit that works across Claude Code, Antigravity, Codex CLI, Cursor, and CI from one source of truth.

## Two shifts, one repo

- **`dayshift`** — interactive, human-in-the-loop workflows where you own the decisions and agents execute settled contracts fast:
  - `/dayshift:init` — discover your repo's deterministic verifier (lint, typecheck, tests) and drop a lightweight `AGENTS.md` + `REVIEW.md` harness.
  - `/dayshift:plan` — interactive design and contract walkthrough until no open questions remain.
  - `/dayshift:build` — execute a settled contract (or settle open questions first on raw prompts) with a builder + lean paired reviewer.
  - `/dayshift:review` — fast, concrete-trigger diff and contract review (`--deep` opt-in for high-risk audits).
- **`nightshift`** — unattended overnight runner that works through a queue of GitHub Issues (labeled `nightshift`), refuses to guess on ambiguous or breaking items (comments with the open decision and swaps the label to `needs-decision`), runs parallel per-area worktrees with deterministic checks + one round of clean review, opens ready PRs, never auto-merges, and leaves a morning report.

## Install

You need `git`, Python 3.9 or newer, and an authenticated `gh` for PRs and issues.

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

## Run a nightshift

Label the issues you want built `nightshift`, then:

```sh
nightshift --dry-run              # print the exact command
nightshift --limit 3 --max 5      # run it
```

`nightshift --help` lists every flag. Worktrees, the lock, and `report.md` live in
`<your-checkout>.nightshift/`, next to your checkout. If a run dies, the next one
refuses to start until you delete `run.lock`. Your runtime's permissions have to
allow `git push` and `gh pr ready`, or finished work stays in draft.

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
./install.sh --check
```

Set `SHIFTS_REPO` to a checkout to try uncommitted prompt edits. The installed
plugins honour it too.

The files under `plugins/*/{bin,core,shifts_lib,trackers}` are copies. Edit the
originals at the repo root, then run `scripts/sync_plugins.py`. `./install.sh
--check` fails while a copy is out of date.

See [docs/v1-spec.md](docs/v1-spec.md) for the v1 architecture and CLI contracts.

## License

[MIT](LICENSE)
