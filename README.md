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

### Claude Code
```sh
claude plugin marketplace add sovran-la/shifts
claude plugin install dayshift@shifts
claude plugin install nightshift@shifts
```

### Portable (Antigravity, Codex, Cursor, raw CLI)
```sh
git clone https://github.com/sovran-la/shifts
cd shifts
./install.sh --global   # or --repo /path/to/repo
```

See [docs/v1-spec.md](docs/v1-spec.md) for the v1 architecture and CLI contracts.
