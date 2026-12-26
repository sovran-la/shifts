# Dayshift: build

Execute a settled contract with one writer, a deterministic verifier, and a
clean-context reviewer.

The request may carry flags:

- `--fast` (T0): builder and verifier only, with no paired review.
- `--pr`: push the branch and open a PR when the build is done.

With no flags you get T1: paired review, local commits, nothing pushed.

## 1. Settle the contract

Work out what you were given, and read the code it touches either way.

- **A plan, or an issue that is already decided, with no open questions:** check
  it against the code. If it holds, go straight to step 2. Do not ask the user
  to approve it again.
- **A raw prompt:** find the choices the code forces. Ask the ones that change
  behavior, compatibility, or scope, together, each with a recommendation. Then
  state the contract in a few lines (behavior, scope, done when) and get a yes.
  If nothing is open, those few lines and a yes are enough.
- **A raw prompt with a large scope:** several components, many forced choices,
  or a data migration. Recommend `/dayshift:plan` and stop there unless the user
  wants to go on.

However it was settled, the contract now has fixed text: the plan, the issue, or
the lines the user said yes to. Use that text word for word from here on.

Write no code while a question is open. If one turns up mid-build, stop and ask.
`--fast` skips the review, never this step.

## 2. Set up git

- On a feature branch: stay on it.
- On `main` or `master`: create `dayshift/<slug>` first.
- Uncommitted changes that are not yours: leave them alone and never commit
  them. If they overlap the work, ask.

Record the current commit as the base.

## 3. Build and review

Get each seat's instructions from `shifts-fetch agent <seat>`, or use the
registered subagent with that name. Use the first arrangement your runtime
supports.

**A. Nested agents.** Dispatch one `builder` with the contract, the branch, the
base, the verifier command, and the mode. It runs its own paired reviewer.

**B. Agents, but not nested ones.** Follow the `builder` seat yourself, and
dispatch the reviewer from this session.

**C. No agents.** Follow the `builder` seat yourself through the verifier and
the commit, then stop. Report the review as **not run**, and ask the user to run
`/dayshift:review` in a fresh session. Do not review your own work here: a
builder reading its own diff already believes it.

In every arrangement the T1 loop is the same:

1. Start the paired reviewer from the settled contract while the build begins.
   Use `reviewer-deep` if the work touches concurrency, persistence, auth, or
   security.
2. Build, then run the verifier command from `AGENTS.md` exactly as written, and
   get it to exit 0 before any review.
3. Send the reviewer the commit SHA, the base, and the verifier output. Send no
   rationale.
4. Fix each valid Blocking finding with a test. Reject an invalid one with
   evidence.
5. Stop when a round brings no new Blocking finding, after at most 3 rounds.

If round 3 still has a Blocking finding, stop and take it to the user with what
is open, what was tried, and the decision you need. Do not start a fourth.

In T0, stop after the verifier passes and the work is committed. If the diff
turned out to touch a high-risk area, say so and recommend `/dayshift:review`.

If the verifier was already red at the base, say which failures predate you. Do
not repair them as a side effect.

## 4. Finish

Commit locally in meaningful units. Push and open a PR only with `--pr`. The PR
body says what changed, why, and how it was verified. Never merge.

**Record the contract.** `/dayshift:review` runs in a fresh session and can only
check what it can find, so the contract has to travel with the change:

- **Commit message, always.** The first commit of the build ends with a section
  that starts with the line `Contract:` and holds the full text. If the contract
  is a file in the repo or an issue, the section can be its path or number
  instead: `Contract: docs/plans/retry.md`. Commit that file on the branch.
- **PR body, with `--pr`.** Put the same thing under a `## Contract` heading.

If the user changes the contract mid-build, record the full new text the same way
in the next commit. The latest one counts.

Report:

- what changed, in a sentence or two, with the commits and the branch
- where the contract is recorded
- the verifier command and its actual result
- review rounds, what was fixed, and what was rejected and why, or **not run**
- anything left undone, assumed, or noticed out of scope
