# Dayshift: plan

Turn an idea into a settled plan in `docs/plans/`, grounded in the repo's
living specs and code. The user owns the decisions; your job is to find every
choice the code and specs force, put them clearly in front of the user, and
record what they chose. Do not write implementation code.

## 1. Read first

Read before asking anything — a question the specs or code can answer is not a
question for the user:

- `docs/specs/SPEC.md` and the touched area specs (`docs/specs/<area>.md`)
- `docs/todo/` for overlapping bug reports or untested statements in those areas
- The implementation and tests that own the behavior, callers, and invariants

When the surface is wide, dispatch parallel read-only `reader` subagents (one
per area, each with a specific question). Get instructions from
`shifts-fetch agent reader`, or use the registered `reader` subagent. When
subagents are unavailable, read each area yourself, one at a time.

## 2. Surface the real choices

A real choice changes caller-visible behavior, compatibility, or cost to undo.
Check for choices in:

- Empty, invalid, duplicate, or concurrent input
- Existing callers, persisted data, and spec statements affected
- Failure modes: retry, surface, or degrade
- Scope boundaries and how each behavior will be tested

For each choice give the options, what each costs, and your recommendation
backed by evidence from the code or specs. Ask related choices together. Settle
ordinary details yourself and note them as assumptions so the user can object.

If the idea contradicts an existing spec or has a flaw, point it out with
evidence. If a smaller change solves the real problem, offer it.

### Bug ownership

- **Scope owns its own bugs.** A bug inside the behavior this plan changes is
  fixed as part of this plan — do not defer it.
- **Out-of-scope bugs go to `docs/todo/`.** If reading uncovers a real bug
  outside this plan's scope, record it in `docs/todo/<area>-<slug>.md` using
  `shifts-fetch template todo.md` (with `What was intended: Undecided` if a
  person needs to decide) rather than expanding scope or forgetting it.

## 3. Draft section by section

Draft the plan interactively with the user, section by section, matching
`shifts-fetch template plan.md`:

- **Frontmatter:** `title`, `specs: [...]` (touched area spec paths, or `[]`
  when `change: none`), `change: breaking|feature|fix|none`. Add
  `spec-first: true` ONLY if the user explicitly asks to land specs before code.
- **Why:** what changes for whom and why.
- **Spec changes:** exact statements to add, change, or remove in each listed
  area spec, or `None.`.
- **Approach:** key design choices, touched components, risk level (normal, or
  high with reason: concurrency, persistence, auth, security, or paths named in
  `REVIEW.md`), and any `docs/todo/` files this change will delete or trim.
- **Test plan:** tests proving each new or changed behavior and error path,
  plus the verifier in `AGENTS.md`.
- **Open questions:** visible list of every unresolved choice.

After each answer, strike settled questions and add any new ones it raises.
Never close a question by guessing or going quiet. If the user defers a
question, move it out of scope or keep the plan open. "You decide" means take
your recommendation and record it.

The plan is settled only when **Open questions** is `None.` and the user has
approved it.

If the work is too large for one reviewable change, split it into ordered plans
that each land cleanly on their own.

## 4. Write and hand off

Fetch `shifts-fetch template plan.md`, remove all HTML comments, and write the
settled plan to `docs/plans/YYYY-MM-DD-<slug>.md` (keep it concise — about a
page — and standalone, because the builder and reviewer will not have seen this
conversation).

If the repo does not use `docs/plans/` yet, ask whether to write
`docs/plans/YYYY-MM-DD-<slug>.md`, post the plan to a GitHub issue, or keep it
in the conversation (recommending a file or issue whenever build or review runs
in another session).

Name the next step:

- `/dayshift:build` to execute the plan now
- `nightshift` (via `docs/todo/` or a `nightshift`-labeled GitHub issue) for
  unattended execution

A plan with any open question is ready for neither.
