# Tracker: `docs/todo/`

The queue is the markdown files directly under `docs/todo/` on the base branch.
Two kinds of files live there:

- **Bug todos** (`docs/todo/<area>-<slug>.md`): one suspected or confirmed bug,
  following `shifts-fetch template todo.md`.
- **Untested-statement todos** (`docs/todo/<area>-untested.md`): verbatim spec
  statements from `docs/specs/<area>.md` that lack tests, listed as
  `- "<statement>"` following `shifts-fetch template untested.md`.

## Spec areas and batching

When `docs/specs/` exists, canonical area names come from the filenames
`docs/specs/<area>.md` (excluding `SPEC.md`).

- `<area>-untested.md` matches `<area>` when `docs/specs/<area>.md` exists.
- `<area>-<slug>.md` matches the longest canonical `<area>` prefix followed by
  `-` and a non-empty slug.
- A file that matches no spec area gets area `no-area-spec`.

Nightshift runs at most **one unit per area per run** (including at most one
`no-area-spec` unit per run), because Nightshift never merges and `base_sha`
does not advance during a run. Additional ready units in an area already taken
in the current run are deferred (`Deferred (area busy)`) to the next run.

## Poison-retry suppression (`todo_state.json`)

When a `docs/todo/` unit ends `needs-decision` or `stuck`, Nightshift records
its repo-relative path and content SHA-256 in `<state-dir>/todo_state.json`. On
future runs, any todo whose SHA-256 still matches a recorded `needs-decision` or
`stuck` entry is skipped without spawning a worker. Editing the todo file
changes its SHA-256 and automatically re-queues it.

## Unattended-fix test

A todo is **fixable** unattended only when all four hold:

1. **Intended behavior is stated.** For a bug todo, `What was intended` is
   concrete (not `Undecided`, blank, or a placeholder). For `-untested.md`, each
   quoted statement is unambiguous against its spec.
2. **No breaking-change guess.** For a bug todo,
   `Callers could depend on the current behavior` is `No`. Anything else (`Yes`,
   `Unknown`, or missing) requires a person to decide.
3. **No open design choice.** Reading the code and specs leaves one sensible
   implementation without inventing new contracts.
4. **No conflict in the area.** No sibling todo in the same area contradicts or
   depends on an undecided choice for this fix.

Any doubt means `needs-decision`. Nightshift never edits or deletes an ambiguous
todo and creates no branch or PR for it; it records the exact open decision in
`report.md`.

## Building a todo unit

- **Bug todo (`docs/todo/<area>-<slug>.md`):**
  - Fix the bug with regression tests and **delete** `docs/todo/<area>-<slug>.md`
    in the same change.
  - When caller-visible behavior changes, write a short settled plan at
    `docs/plans/YYYY-MM-DD-<slug>.md` (`shifts-fetch template plan.md`, with
    `Open questions` set to `None.`) and update `docs/specs/<area>.md` (including
    any `Spec statement left out`).
- **Untested statements (`docs/todo/<area>-untested.md`):**
  - One `-untested.md` file with clear uncovered items is **one work unit** (one
    branch, one PR).
  - Test-only items (behavior already implemented, only tests missing) need no
    plan.
  - Unbuilt spec-first items (spec exists, behavior not yet built) get a short
    settled plan at `docs/plans/YYYY-MM-DD-<slug>.md` before the code.
  - Remove each covered `- "<statement>"` line from `docs/todo/<area>-untested.md`
    in the fix commit, and **delete** the file when no items remain.

## Open-PR deduplication

Before classifying, Nightshift checks open PRs so an earlier run's work is never
duplicated:

- A bug todo is skipped if an open PR already deletes `docs/todo/<area>-<slug>.md`
  or targets that todo file in an open PR (such as a `Nightshift:` PR whose body
  contains `Resolves docs/todo/<area>-<slug>.md`).
- An `-untested.md` item is skipped if any open PR body lists
  `- Covers: "<statement>"` with that exact statement. When every item in the
  file is already covered by open PRs, the whole unit is skipped.

Nightshift writes `Resolves docs/todo/...` (or `Updates docs/todo/...`) and
`- Covers: "<statement>"` lines into each todo PR body automatically.
