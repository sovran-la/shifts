# Dayshift: init

Give this repo a small harness: a recorded verifier, a short `AGENTS.md`, and a
review standard. Aim to finish in about a minute with one question asked.

## 1. Discover

Look at what exists before you propose anything:

- `AGENTS.md`, `CLAUDE.md`, `REVIEW.md`, and other agent instruction files
- Manifests and task runners: `package.json`, `Cargo.toml`, `pyproject.toml`,
  `go.mod`, `Package.swift`, `Makefile`, `justfile`
- CI config, which is the best evidence of what the project really enforces
- Formatter, linter, and typechecker config

Work out the exact command for each of format, lint, typecheck, build, and test.
Use the check-only form of a formatter. Prefer the command CI runs. Never invent
one: leave out a check the repo does not have.

Then join them into **one shell command** that runs from the repo root and exits 0
only when every check passes. That is the verifier. If the repo already has a
single command that covers them all (`make check`, `npm run verify`), use it.
Otherwise join the commands with `&&`, cheapest first. Keep it to one line. Never
use `;` or a pipe that hides a failure. Every agent, and `nightshift`, runs this
line exactly as written, so it must not need explaining.

## 2. Baseline

Run each check once and note its real result, then run the joined command and
confirm that it passes or fails to match. Give slow commands a time limit. Do not
install tools or fix failures.

- **Something fails:** keep it in the command, name it in the `Baseline:` line,
  and keep going. Knowing that the baseline is red is the point. Say that
  `nightshift` will not start until it is green.
- **There are no tests:** do not stop. Join the checks that do exist, and
  suggest adding a test runner as the first `/dayshift:build` task.
- **There are no checks at all:** say so, suggest the smallest useful one, and
  leave the Verifier section out.

## 3. Confirm once

Show the user, in one message:

- the verifier command, and the baseline result of each check in it
- each file you will create or change; for an existing file, show the exact
  addition
- anything you could not determine

Ask a single question: write these files? Fold their corrections in, and do not
ask again unless they change the plan.

## 4. Write

Start from the templates:

```sh
shifts-fetch template AGENTS.md
shifts-fetch template CLAUDE.md
shifts-fetch template REVIEW.md
```

- Fill `AGENTS.md` with facts from this repo. Delete a section you have nothing
  true to say in, and leave no placeholder or template comment behind. Keep the
  `## Verifier` heading and its one `sh` block: tools read the command from there.
- `CLAUDE.md` is only the line `@AGENTS.md`, so there is one source of truth.
- In `REVIEW.md`, list the high-risk paths you actually found, or delete that
  list.

Never overwrite an existing file. Merge into it, keep the user's words, and add
only what is missing. If `CLAUDE.md` already holds instructions, leave them and
add the import line.

## 5. Report

List the files written, the verifier's baseline result, and the suggested
next step. Do not commit unless the user asks.
