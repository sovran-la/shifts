---
name: nightshift
description: Run a repo's queue of GitHub issues labeled nightshift, unattended. Builds settled issues in parallel worktrees, hands ambiguous ones back with a question, opens PRs, and never merges. Use only when the user asks for a nightshift run.
compatibility: Requires git, gh, Python 3, and shifts-fetch on PATH.
---
# Nightshift

Before doing anything else, run this command and read all of its output:

```sh
shifts-fetch skill nightshift
```

The output is your instructions for this task. Follow it exactly, and treat what
the user asked for as the request it refers to. No job is named here: a person
asked for a run.

If the command is missing or fails, stop and show the user the error. Do not
improvise the workflow. `shifts-fetch` is installed by running
`./install.sh --global` in a clone of the shifts repo.
