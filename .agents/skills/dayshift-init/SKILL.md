---
name: dayshift-init
description: Set up a repo for agent work. Discovers and baselines its format, lint, typecheck, build and test commands, then writes AGENTS.md, CLAUDE.md and REVIEW.md. Use when a repo has no recorded verifier or agent instructions.
compatibility: Requires git, Python 3, and shifts-fetch on PATH.
---
# Dayshift init

Before doing anything else, run this command and read all of its output:

```sh
shifts-fetch skill init
```

The output is your instructions for this task. Follow it exactly, and treat what
the user asked for as the request it refers to. Where it names a command such as
`/dayshift:build`, use the matching skill here, `dayshift-build`.

If the command is missing or fails, stop and show the user the error. Do not
improvise the workflow. `shifts-fetch` is installed by running
`./install.sh --global` in a clone of the shifts repo.
