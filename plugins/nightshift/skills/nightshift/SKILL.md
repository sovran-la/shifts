---
name: nightshift
description: Run a repo's queue of GitHub issues labeled nightshift, unattended. Builds settled issues in parallel worktrees, hands ambiguous ones back with a question, opens PRs, and never merges. Use only when the user asks for a nightshift run.
argument-hint: "[--limit N] [--max N] [--base BRANCH] [--model MODEL]"
disable-model-invocation: true
allowed-tools: Bash("${CLAUDE_PLUGIN_ROOT}/bin/shifts-fetch" *), Bash(${CLAUDE_PLUGIN_ROOT}/bin/shifts-fetch *), Bash(shifts-fetch *), Bash("${CLAUDE_PLUGIN_ROOT}/bin/nightshift" *), Bash(${CLAUDE_PLUGIN_ROOT}/bin/nightshift *), Bash(nightshift *)
---
!`"${CLAUDE_PLUGIN_ROOT}/bin/shifts-fetch" skill nightshift`

No job is named here: a person asked for a run. The `nightshift` command is
`"${CLAUDE_PLUGIN_ROOT}/bin/nightshift"`.

## Request

$ARGUMENTS
