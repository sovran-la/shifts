# Dayshift: init

Give this repo its harness and living specs: a recorded verifier, `AGENTS.md`,
`CLAUDE.md`, `REVIEW.md`, and `docs/specs/` (`SPEC.md` + area specs) backed by
`docs/plans/` and `docs/todo/`.

The request may carry `--pr`: push the adoption branch and open an `"Adopt
shifts"` PR once the files are committed and verified. Without `--pr`, commit
cleanly on the adoption branch and offer to open the PR.

## 1. Discover and baseline the verifier

Look at what already exists before proposing anything:

- `docs/specs/SPEC.md`, `docs/specs/`, `docs/plans/`, `docs/todo/`
- `AGENTS.md`, `CLAUDE.md`, `REVIEW.md`, and other agent instruction files
- Manifests, task runners, CI config, and formatter/linter/typechecker config

Work out the exact command for each of format (check-only), lint, typecheck,
build, and test. Prefer what CI runs. Leave out any check the repo does not
have, and join what exists into **one single-line shell command** with `&&`
(cheapest first, no `;`, no pipe hiding failures). Every agent and `nightshift`
runs this line verbatim from the repo root — including in fresh git worktrees
that lack gitignored dependency directories (such as `node_modules` or `.venv`),
so prefix a guarded bootstrap when CI needs one (for example,
`(test -d node_modules || npm ci) && npm run typecheck && npm test`).

Run each check once and then the joined command to record the real baseline. Do
not install tools or fix failures.

- **Something fails:** keep it in the command, name the failure in `Baseline:`,
  and note that `nightshift` waits for a green baseline.
- **No tests yet:** do not block. Join any other checks that exist, and suggest
  adding a test runner as the first `/dayshift:build` task.
- **No checks at all:** note it, suggest the smallest useful check, and leave
  the `## Verifier` section out of `AGENTS.md`.

## 2. Choose the path

Pick one of the three paths below based on what the repo contains.

### Path A: Already initialized (`docs/specs/SPEC.md` exists)

Tell the user specs are already initialized. Do not overwrite or regenerate
existing specs. Offer only to refresh `AGENTS.md`, `## Verifier`, `CLAUDE.md`,
or `REVIEW.md` if they ask, then stop.

### Path B: Greenfield repo (empty or minimal starter with no substantial areas)

Take the fast interactive path (a couple of minutes):

1. Ask the user what this repo will do, what is out of scope, and the initial
   caller-visible area(s) they want to start with.
2. Fetch templates and draft `docs/specs/SPEC.md`, any initial
   `docs/specs/<area>.md`, `AGENTS.md`, `CLAUDE.md`, and `REVIEW.md`.
3. Confirm once with the user, write the files cleanly (merging rather than
   clobbering any existing file), and skip to Step 4.

### Path C: Existing codebase without `docs/specs/SPEC.md`

Walk the repo layout, entry points, public APIs, tests, and git history (focus
on design reasons, reversals, and recurring bugs — skip routine churn).

#### Checkpoint 1: Area map

Propose:

- Repo `Summary` and `Out of scope` for `docs/specs/SPEC.md`
- The list of caller-visible areas (`docs/specs/<area>.md`) with a one-line
  responsibility for each

Wait for the user's agreement before drafting any area specs.

#### Parallel per-area spec generation

Once the area map is agreed, dispatch one read-only `reader` subagent per area
in parallel (batched if there are many areas). Get its instructions from
`shifts-fetch agent reader`, or use the registered `reader` subagent. When
subagents are unavailable, read the areas yourself one at a time.

Each `reader` reads its area's code and tests in full and returns:

- A draft of `docs/specs/<area>.md` (present tense, caller-visible behavior and
  public API only — no internal file layout, dates, or frontmatter; one
  assertable statement per bullet)
- Untested spec statements (exact statements with no test proving them)
- Suspected bugs where code disagrees with tests, docs, commits, or obvious
  intent — with file:line evidence, a lean (`bug`, `intended`, or `unsure`),
  and whether callers could depend on the current behavior (`Yes`, `No`, or
  `Unknown`)

#### Checkpoint 2: Suspected bugs

**Code is evidence, not truth.** Group all suspected bugs across areas and
present each with its evidence, your lean (`bug` / `intended` / `unsure`), and
caller-compatibility impact. Wait for the user's call on each:

- **Confirmed bug:** leave it OUT of `docs/specs/<area>.md` and write
  `docs/todo/<area>-<slug>.md` with the intended behavior.
- **Intended behavior:** include it in `docs/specs/<area>.md`.
- **Undecided:** leave it OUT of `docs/specs/<area>.md` and write
  `docs/todo/<area>-<slug>.md` with `What was intended: Undecided`.

Write `docs/todo/<area>-untested.md` for each area that has untested spec
statements, quoting each statement verbatim as `- "<statement>"`.

#### Cross-check the whole set

Before Checkpoint 3, verify every invariant across the files you drafted:

- Every area in `docs/specs/SPEC.md` links to its existing `docs/specs/<area>.md`
  (or says `No spec yet.`), with no orphan area specs.
- No duplicate behavior stated in two different area specs.
- No area spec describes a behavior recorded as a bug or undecided in `docs/todo/`.
- Every item in `docs/todo/<area>-untested.md` matches a bullet in
  `docs/specs/<area>.md` verbatim.

#### Checkpoint 3: Adoption plan, `REVIEW.md` rules, and harness files

Ask the user to confirm:

1. The `Why` for `docs/plans/YYYY-MM-DD-adopt-shifts.md` (`change: none`, and
   `specs:` listing `SPEC` plus every added area spec name without `.md`, e.g.
   `specs: [SPEC, auth, storage]`).
2. Candidate repo-specific rules for `REVIEW.md` drawn from git history and
   past regressions (keep only rules they confirm).
3. The verifier command, baseline result, and exact additions to `AGENTS.md`,
   `CLAUDE.md`, and `REVIEW.md`.

## 3. Write from templates

Fetch the canonical templates and delete every HTML comment as you fill them in:

```sh
shifts-fetch template AGENTS.md
shifts-fetch template CLAUDE.md
shifts-fetch template REVIEW.md
shifts-fetch template SPEC.md
shifts-fetch template area-spec.md
shifts-fetch template plan.md
shifts-fetch template todo.md
shifts-fetch template untested.md
```

Rules when writing:

- Keep `## Verifier` and its single `sh` block in `AGENTS.md` (unless the repo
  has no checks at all). Remove empty sections and leave no placeholders.
- `CLAUDE.md` is `@AGENTS.md`. If `CLAUDE.md` already has user instructions,
  keep them and add `@AGENTS.md`.
- Never overwrite existing `AGENTS.md` or `REVIEW.md` instructions — merge
  cleanly and preserve the user's words.

## 4. Branch, commit, verify, and report

Never commit adoption files directly to `main` or `master`, and never add AI
attribution, `Co-Authored-By` trailers, or session links to commits or PRs.

1. **Branch:** If currently on `main` or `master`, create `dayshift/adopt-shifts`
   before committing (otherwise stay on the current feature branch). Leave any
   unrelated uncommitted changes alone.
2. **Commit in reviewable order** on the branch, staging explicit paths:
   1. Adoption plan (`docs/plans/YYYY-MM-DD-adopt-shifts.md`)
   2. Specs (`docs/specs/SPEC.md` and `docs/specs/<area>.md`)
   3. Todos (`docs/todo/*`, if any)
   4. Harness (`REVIEW.md`, `AGENTS.md`, `CLAUDE.md`)
3. **Verify:** If `AGENTS.md` records a `## Verifier` command, run it once on
   the final commit to confirm the added docs did not trip formatting or lint
   checks.
4. **PR:** If `--pr` was passed (or the user asked to open the PR at Checkpoint
   3), push the branch and open a PR titled `Adopt shifts` summarizing the
   areas specified, todos recorded, and verifier baseline. Never merge.
   Otherwise leave the branch local and offer to open the PR.

Report the branch (and PR URL if opened), the files committed, the verifier
command and real baseline result, and the suggested next step (`/dayshift:plan`
or `/dayshift:build`).
