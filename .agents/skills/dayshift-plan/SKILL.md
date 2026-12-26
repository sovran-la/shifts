---
name: dayshift-plan
description: Design a change with the user and settle its contract. Reads the code, surfaces every choice it forces, and iterates until no question is open. Use before building anything large, ambiguous, or breaking.
compatibility: Requires git, Python 3, and shifts-fetch on PATH.
---
# Dayshift plan

Before doing anything else, run this command and read all of its output:

```sh
shifts-fetch skill plan
```

The output is your instructions for this task. Follow it exactly, and treat what
the user asked for as the request it refers to. Where it names a command such as
`/dayshift:build`, use the matching skill here, `dayshift-build`.

If the command is missing or fails, stop and show the user the error. Do not
improvise the workflow. `shifts-fetch` is installed by running
`./install.sh --global` in a clone of the shifts repo.
