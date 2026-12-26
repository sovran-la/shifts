---
name: init
description: Set up a repo for agent work. Discovers and baselines its format, lint, typecheck, build and test commands, then writes AGENTS.md, CLAUDE.md and REVIEW.md. Use when a repo has no recorded verifier or agent instructions.
allowed-tools: Bash("${CLAUDE_PLUGIN_ROOT}/bin/shifts-fetch" *), Bash(${CLAUDE_PLUGIN_ROOT}/bin/shifts-fetch *), Bash(shifts-fetch *)
---
!`"${CLAUDE_PLUGIN_ROOT}/bin/shifts-fetch" skill init`

## Request

$ARGUMENTS
