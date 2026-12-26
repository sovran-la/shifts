---
name: plan
description: Design a change with the user and settle its contract. Reads the code, surfaces every choice it forces, and iterates until no question is open. Use before building anything large, ambiguous, or breaking.
argument-hint: "[idea or issue]"
allowed-tools: Bash("${CLAUDE_PLUGIN_ROOT}/bin/shifts-fetch" *), Bash(${CLAUDE_PLUGIN_ROOT}/bin/shifts-fetch *), Bash(shifts-fetch *)
---
!`"${CLAUDE_PLUGIN_ROOT}/bin/shifts-fetch" skill plan`

## Request

$ARGUMENTS
