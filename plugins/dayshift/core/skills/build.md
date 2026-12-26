# Dayshift: build

Execute a settled plan with one writer, a deterministic verifier, and a
clean-context reviewer.

Flags:

- *(default, T1)*: settled plan, spec updates, verifier, paired review, local
  commits, nothing pushed.
- `--fast` *(T0)*: prototype escape hatch — skips specs, plans, and paired
  review so you can explore quickly.
- `--pr`: push the branch and open a PR when done.

## 1. Settle the plan

Read the touched code and `docs/specs/` first.

- **In `--fast` (T0):** skip `docs/plans/` and `docs/specs/` updates. Confirm
  the goal in one line if ambiguous, then jump straight to Step 2.
- **Given a settled plan in `docs/plans/` (or a decided issue) with
  `Open questions: None.`:** check it against the code and touched area specs.
  If it holds, go straight to Step 2 without asking the user to re-approve.
- **Given a raw prompt:** surface the choices the code and specs force, each
  with a recommendation. Settle a short plan interactively and write
  `docs/plans/YYYY-MM-DD-<slug>.md` from `shifts-fetch template plan.md` when
  `docs/specs/` exists (or agree on a concise inline contract if the repo has
  no `docs/specs/`).
- **Given a large raw prompt** (several components, many forced choices, or a
  data migration): recommend `/dayshift:plan` and stop unless the user asks to
  proceed here.

Write no code while a question is open. If an unsettled choice appears
mid-build, stop and ask.

## 2. Set up git

- On a feature branch: stay on it.
- On `main` or `master`: create `dayshift/<slug>` first.
- Leave unrelated uncommitted changes alone and never commit them. If they
  overlap the work, ask.

Record the current commit SHA as the base.

## 3. Build, commit order, and review

Get each seat's instructions from `shifts-fetch agent <seat>`, or use the
registered subagent with that name. Use the first arrangement your runtime
supports:

- **A. Nested agents:** dispatch one `builder` (`shifts-fetch agent builder`)
  with the settled plan/contract, touched specs, branch, base, verifier command,
  and mode. It runs its own paired reviewer.
- **B. Agents, not nested:** follow the `builder` seat yourself and dispatch
  the reviewer from this session.
- **C. No agents:** follow the `builder` seat yourself through the verifier and
  commits, then stop. Report review as **not run** and ask the user to run
  `/dayshift:review` in a fresh session. Never review your own edits here.

### Default T1 loop

1. **Pair early:** start one `reviewer` (`shifts-fetch agent reviewer`) from
   the settled plan, touched `docs/specs/`, and `REVIEW.md` while the build
   begins. Use `reviewer-deep` (`shifts-fetch agent reviewer-deep`) for
   concurrency, persistence, auth, security, or paths marked high risk in
   `REVIEW.md`.
2. **Build and commit in clean order:**
   - **Plan commit:** commit `docs/plans/YYYY-MM-DD-<slug>.md` (when present).
   - **Spec diff commit (if any):** commit updates to `docs/specs/<area>.md`
     and `docs/specs/SPEC.md`.
   - **Code + tests commit(s):** implement the change and tests, deleting any
     resolved `docs/todo/<area>-<slug>.md` and removing newly covered items from
     `docs/todo/<area>-untested.md` (deleting the file when empty).
3. **Out-of-scope bugs:** if you discover a real bug outside the plan's scope,
   do not silently fix or ignore it — record it in `docs/todo/<area>-<slug>.md`
   from `shifts-fetch template todo.md` and note it in your report.
4. **Verify first:** run the verifier command in `AGENTS.md` verbatim and get
   it to exit 0 before sending anything to the reviewer. If failures predate
   your base commit, name them and do not fix them as a side effect.
5. **Review round:** send the reviewer only the commit SHA, the base SHA, and
   the verifier output — no rationale. Fix valid Blocking findings with tests;
   reject invalid ones with evidence. Stop when a round brings no new Blocking
   finding, after at most 3 rounds. If round 3 still has a Blocking finding,
   stop and bring the open issue, attempts, and decision needed to the user.

### Prototype `--fast` (T0)

Build, run the verifier if one is recorded, and commit locally. Skip specs,
plans, and paired review. On finish, explicitly remind the user that specs,
plans, and review were skipped (and warn if the diff touched a high-risk area,
recommending `/dayshift:plan` and `/dayshift:review` before shipping).

## 4. Finish

Push and open a PR only with `--pr`. The PR body states what changed, why, how
it was verified, and includes `## Contract`. Never merge, and never add AI
attribution, `Co-Authored-By` trailers, or session links to commits or PRs.

**Record the contract** so a fresh `/dayshift:review` session can always find it:

- **Commit message, always:** end the first commit of the build with a section
  starting with `Contract:` holding the plan path (`Contract: docs/plans/...`),
  issue number, or inline contract text. If the plan changes mid-build, record
  the updated contract in the next commit.
- **PR body, with `--pr`:** include the same under `## Contract`.

Report:

- What changed, commits, and branch
- Plan, spec, and `docs/todo/` updates made (or skipped under `--fast`)
- Where the contract is recorded
- The verifier command and its actual result
- Review rounds, fixes, rejections with reasons — or **not run** / **skipped via `--fast`**
- Anything left undone, assumed, or filed in `docs/todo/`
