# Nightshift

Work through the queue while nobody is watching. Build what is settled, hand back
what is not, and leave a report worth reading in the morning.

Four rules hold for the whole run:

- **Never guess.** An issue with an open question gets a comment and no code.
- **Never merge.** Finished work is a ready PR. A person merges it.
- **Never discard work.** No branch deletion, no force-push.
- **Never wait on a person.** Nobody can answer a prompt. If a command is denied,
  record it and move on.

## Settings

| Setting | Default | Meaning |
|---|---|---|
| `limit` | 3 | Workers running at once |
| `max` | 5 | Issues built in this run |
| `base` | The repo's default branch | Branch that work starts from and targets |
| `state-dir` | `<main-checkout>.nightshift/` | Lock, worktrees, and reports |

The state directory sits next to the main checkout, never inside it, and nothing
in it is committed. The main checkout is the first entry in
`git worktree list --porcelain`. Do not edit files or switch branches there.

Run every agent in the foreground. An unattended session ends with its turn and
takes background agents with it. To run several at once, start them in one
message and wait for all of them.

## 1. Preflight

Any failure here stops the run. If you hold the lock, go to step 5 and report
what a person has to fix. If you do not, change nothing: the state directory
belongs to another run, so your final message is the only report.

1. **Tools.** `gh auth status` passes and the repo has a GitHub remote.
2. **Lock.** Create the state directory if needed, then take the lock in one
   atomic step. `noclobber` makes the shell refuse a file that already exists:

   ```sh
   run_id=$(date +%Y%m%d-%H%M%S)
   (set -o noclobber; echo "$run_id" > "<state-dir>/run.lock") 2>/dev/null \
     || echo "locked by: $(cat "<state-dir>/run.lock")"
   ```

   If it is taken, stop, and report its contents and age. Never remove a lock
   you did not create, however old: its owner may be alive.
3. **Base.** `git fetch origin <base>`, and record the SHA of `origin/<base>`.
4. **Baseline.** Create a detached worktree at that SHA in
   `<state-dir>/runs/<run-id>/base`, and run the verifier from `AGENTS.md`
   there. If it is red, or there is no verifier, abort the run: no worker could
   tell its own breakage from what was already broken.
5. **Earlier work.** List open drafts whose branch starts with `nightshift/`:

   ```sh
   gh pr list --state open --json number,title,headRefName,isDraft,url,body
   ```

   Carry them into the report as still waiting. Do not touch them, and do not
   rebuild their issues.

## 2. Classify

Read the queue, oldest first, using the tracker rules below. For each issue, read
it with its comments, and then read the code it touches. Judge it against the
code, not on how confident the issue sounds.

**Ready** means all of these hold:

- the wanted behavior is stated, or the code leaves only one sensible reading
- you can name the check that will prove it is done
- it breaks no existing caller, stored data, or public interface, unless the
  issue explicitly authorises that break
- it fits in one reviewable PR

**Needs a decision** is everything else: ambiguous, underspecified, breaking, or
too big. Post the exact question and swap the labels as the tracker describes.
Write no code for it, not even a draft to show the options.

If you are unsure which it is, it needs a decision. A question costs a minute in
the morning. A wrong guess costs a review and a revert.

Stop once `max` issues are ready. Later issues stay queued for the next run.

## 3. Batch

Name the code area each ready issue will change. Two issues share an area when
they could touch the same files, or when one relies on what the other changes.

Build batches of at most `limit` issues with no two in the same area. An area has
one writer at a time, and a second issue in it waits for a later batch.
Finish a batch before you start the next.

For each issue, create the worktree from the recorded base SHA:

```sh
git worktree add -b "nightshift/<date>-<slug>" \
  "<state-dir>/runs/<run-id>/<slug>" "<base-sha>"
```

If the branch exists, add a suffix. Never reset or reuse it.

## 4. Run one worker per issue

Get each seat's instructions from `shifts-fetch agent <seat>`, or use the
registered subagent with that name. Dispatch one `builder` per issue with the
contract, its worktree, the base, the verifier commands, and the steps below. The
steps replace the review loop in the builder's own instructions.

If agents cannot start agents of their own, the builder stops after step 1. You
run steps 2 and 3 from this session, and send accepted findings back to it. If
you cannot start agents at all, build one issue at a time yourself and leave each
PR a draft marked **review: not run**.

1. **Build and verify.** Implement with tests, get the full verifier green, and
   commit. Push the branch, then open a draft with
   `gh pr create --draft --base <base>`. Work that never went green still gets
   pushed as a draft, with the failure in its body.
2. **Review once.** Send a clean `reviewer` the contract, the SHA, the base, and
   the verifier output. Use `reviewer-deep` if the diff touches concurrency,
   persistence, auth, or security.
3. **Re-check blockers.** Send the Blocking findings, and nothing else about the
   review, to a second fresh `reviewer`. Its job is to refute each one against
   the code. A finding it cannot confirm becomes a Minor.
4. **Resolve once.** Fix each confirmed blocker with a test, or reject it with
   evidence in the PR. Run the full verifier again, commit, and push. There is no
   second round. A blocker still standing leaves the PR a draft.
5. **Wait for CI.** Check in short polls, for up to 30 minutes in total. Never
   use a command that blocks for the whole wait:

   ```sh
   gh pr checks <pr> --json name,bucket,link
   ```

   Results count only for the SHA you pushed last. On a failure, read the log
   and make one attempt at a fix: verify, push, and wait once more. A second
   failure or a timeout leaves the PR a draft. If the repo has no CI, say so and
   rely on the verifier.
6. **Finish.** Run `gh pr ready <pr>` only if the verifier is green on the final
   commit, no blocker stands, and CI passed. Otherwise leave the draft and write
   the reason in its body. Never merge, and never turn on auto-merge.

If a worker finds a question the issue does not settle, it stops. Hand the issue
back with a comment and a label swap, and mention any commits it already made.

One stuck worker does not stop the others. Record why, and carry on.

## 5. Clean up and report

Do this however the run went, including after an abort, as long as you hold the
lock.

1. Remove each worktree this run created if `git status --porcelain` is empty
   there and its commits are pushed. Use `git worktree remove` without `--force`.
   Keep any other worktree and list it. Never delete a branch.
2. If `<state-dir>/report.md` exists, move it to
   `<state-dir>/reports/report-<run-id>.md`.
3. Write the new `<state-dir>/report.md`, and print the same text as your final
   message.
4. Remove `run.lock` last, and only if it still holds your run id.

```markdown
# Nightshift <run-id>

<One line: N ready, N drafts, N need a decision, N still queued.>

## Ready to merge
- #<issue> <title> - <PR url>. <What changed.> Review: <result>. CI: <result>.

## Stuck drafts
- #<issue> <title> - <PR url>. <Why it stopped, and what would unblock it.>

## Needs your decision
- #<issue> <title> - <the exact question>

## Not run
- #<issue> <title> - <skipped or still queued, and why>

## Run notes
Base <branch> @ <sha>, baseline verifier result, earlier drafts still open,
worktrees kept and why, commands denied, anything else that went wrong.
```

Leave out an empty section. If nothing got done, say that first, and say why.
