---
name: review
description: Clean-context review of the current branch or a pull request, reporting only findings with a concrete trigger. Use when the user asks for a code review.
argument-hint: "[PR, branch, or base] [--deep]"
allowed-tools: Bash("${CLAUDE_PLUGIN_ROOT}/bin/shifts-fetch" *), Bash(${CLAUDE_PLUGIN_ROOT}/bin/shifts-fetch *), Bash(shifts-fetch *)
---
!`"${CLAUDE_PLUGIN_ROOT}/bin/shifts-fetch" skill review`

## Request

$ARGUMENTS
