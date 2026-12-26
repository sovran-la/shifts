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
one: a check the repo does not have is recorded as `none`.

## 2. Baseline

Run each command once and record its real result. Give slow commands a time
limit. Do not install tools or fix failures.

- **Something fails:** record it as failing and keep going. Knowing that the
  baseline is red is the point.
- **There are no tests:** do not stop. Record the checks that do exist, and
  suggest adding a test runner as the first `/dayshift:build` task.
- **There are no checks at all:** say so, and suggest the smallest useful one.

## 3. Confirm once

Show the user, in one message:

- the verifier table with baseline results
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
  true to say in, and leave no placeholder or template comment behind.
- `CLAUDE.md` is only the line `@AGENTS.md`, so there is one source of truth.
- In `REVIEW.md`, list the high-risk paths you actually found, or delete that
  list.

Never overwrite an existing file. Merge into it, keep the user's words, and add
only what is missing. If `CLAUDE.md` already holds instructions, leave them and
add the import line.

## 5. Report

List the files written, the baseline result for each check, and the suggested
next step. Do not commit unless the user asks.
