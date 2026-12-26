---
name: nightshift
description: Run a repo's queue of GitHub issues labeled nightshift, unattended. Builds settled issues in parallel worktrees, hands ambiguous ones back with a question, opens PRs, and never merges. Use only when the user asks for a nightshift run.
argument-hint: "[limit=N] [max=N] [base=BRANCH]"
disable-model-invocation: true
allowed-tools: Bash(shifts-fetch *)
---
!`shifts-fetch skill nightshift`

## Request

$ARGUMENTS
