---
name: build
description: Execute a settled plan, a decided issue, or a small request with a builder, the repo's verifier, and a paired clean-context reviewer. Use when the user asks for a change to be implemented.
argument-hint: "[plan, issue, or request] [--fast] [--pr]"
allowed-tools: Bash("${CLAUDE_PLUGIN_ROOT}/bin/shifts-fetch" *), Bash(${CLAUDE_PLUGIN_ROOT}/bin/shifts-fetch *), Bash(shifts-fetch *)
---
!`"${CLAUDE_PLUGIN_ROOT}/bin/shifts-fetch" skill build`

## Request

$ARGUMENTS
