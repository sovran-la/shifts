# Dayshift: review

Get a clean-context review of the current branch or a PR against its plan,
living specs, `docs/todo/`, and `REVIEW.md`. Fast is the default. Review
reports findings; it does not edit code.

The request may name a PR number, branch, base, or plan path, and may carry
`--deep`.

## 1. Pin down the change

- **A PR:** run `gh pr view <n>` for its description, base, head, and linked
  issue, then `git fetch` its head. Review commits; do not check the branch out
  over the user's work.
- **A branch, or nothing named:** review the current branch against its merge
  base with the default branch.

Resolve base and head to full SHAs. If there is no diff, say so and stop. If
there are uncommitted changes, note that they are not covered.

## 2. Gather plan, specs, todo, and `REVIEW.md`

Find the plan or contract using the first source that exists:

1. What the user named in the request
2. A plan file added or modified in the diff (`docs/plans/*.md`) at `<head>`
3. The `## Contract` section of the PR body
4. The latest `Contract:` section in commit messages:
   `git log --format=%B <base>..<head>`
5. The issue linked by the PR or commits

When a source names a file path, read it at `<head>` (`git show <head>:<path>`).
Also read at `<head>` whenever present:

- Touched area specs in `docs/specs/` (listed in the plan's `specs:`
  frontmatter, changed in the diff, or owning the modified components) and
  `docs/specs/SPEC.md`
- Relevant `docs/todo/` files for the touched areas (to confirm resolved bug
  todos were deleted and newly tested items were removed from `-untested.md`)
- `REVIEW.md`

Quote the plan/contract and touched specs to the reviewer in full, and note in
the report where they came from. Never reconstruct a plan from the diff. If no
plan or contract exists, say so and review for correctness and spec alignment.

## 3. Pick the depth

Use `reviewer` (`shifts-fetch agent reviewer`) unless any of these apply, in
which case use `reviewer-deep` (`shifts-fetch agent reviewer-deep`) and tell
the user which triggered it:

- The request specifies `--deep`
- A hunk touches concurrency: threads, locks, async ordering, shared state
- A hunk touches persistence: schemas, migrations, transactions, file formats,
  caches that outlive the process
- A hunk touches auth or security: permissions, sessions, secrets, crypto,
  untrusted input reaching a sensitive sink
- `REVIEW.md` lists the path as high risk

Judge by what the hunk does, not by its file name.

## 4. Run the verifier

Run the verifier command in `AGENTS.md` verbatim against `<head>`. Use a
temporary worktree when `<head>` is not checked out, and remove it afterwards.
For a PR whose CI finished on that exact SHA, CI output suffices; for an
untrusted PR, rely on CI rather than running untrusted test code locally.

If the verifier fails, report that first and proceed to review only if the user
asks for a review on a red build.

## 5. Review with clean context

Dispatch one reviewer (`shifts-fetch agent reviewer` or
`shifts-fetch agent reviewer-deep`, or the registered subagent) with ONLY:

- The plan/contract, touched area specs, relevant `docs/todo/` files, and
  `REVIEW.md`
- The base and head SHAs
- The verifier output

Pass no opinion of the code and no conversation history. Ensure the reviewer
checks that code matches its plan and specs, caller-visible behavior changes
updated `docs/specs/`, and resolved `docs/todo/` items were cleaned up.

If subagents are unavailable:

- If this session wrote none of the change: follow the reviewer seat yourself.
- If this session wrote any of it: say you cannot give a clean review here and
  ask the user to run `/dayshift:review` in a fresh session.

## 6. Report

Return the reviewer's block as it came back (verdict, Blocking findings,
Minors). Before passing on any Blocking finding, open the cited file and line;
if the code plainly contradicts the finding, keep the finding and add what you
saw.

Do not write a report file or post to the PR unless the user asks. Offer to fix
Blocking findings with `/dayshift:build`.
