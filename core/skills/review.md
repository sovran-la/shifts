# Dayshift: review

Get a clean-context review of the current branch or a PR. Fast is the default.
The review reports; it does not edit code.

The request may name a PR number, a branch, or a base, and may carry `--deep`.

## 1. Pin down the change

- **A PR:** use `gh pr view <n>` for its description, base, head, and linked
  issue, then `git fetch` its head. Review commits; do not check the branch out
  over the user's work.
- **A branch, or nothing named:** the current branch against its merge base with
  the default branch.

Resolve the base and head to full SHAs. If there is no diff, say so and stop. If
there are uncommitted changes, say that they are not covered.

Find the contract. Use the first of these that exists:

1. what the user named in the request
2. the `## Contract` section of the PR body
3. the latest `Contract:` section in the commits under review, which
   `/dayshift:build` writes: `git log --format=%B <base>..<head>`
4. the issue that the PR or the commits link

A recorded contract may be a path or an issue number. Read the file at the head
commit (`git show <head>:<path>`), or the issue. Quote the contract to the
reviewer in full, and say in the report where it came from. Do not rebuild one
from the diff: that only proves the code does what it does. If there is none, the
review covers correctness only, and the report says that.

## 2. Pick the depth

Use `reviewer`, the fast seat, unless one of these holds. Then use
`reviewer-deep`, and tell the user which one applied:

- the request says `--deep`
- a hunk touches concurrency: threads, locks, async ordering, shared state
- a hunk touches persistence: schemas, migrations, transactions, file formats,
  caches that outlive the process
- a hunk touches auth or security: permissions, sessions, secrets, crypto,
  untrusted input reaching a sensitive sink
- `REVIEW.md` lists the path as high risk

Judge by what the hunk does, not by its file name.

## 3. Run the verifier

Run the verifier command in `AGENTS.md`, exactly as written, against the head
commit. Use a temporary worktree
if the head is not what is checked out, and remove it afterwards. For a PR whose
CI has finished on that exact SHA, its results will do. For a PR from someone
you do not trust, use CI: its test suite is code that would run on this machine.

If a check fails, report that first. Go on to the review only if the user wants
it on a red build.

## 4. Review with clean context

Dispatch one reviewer with only the contract, the base and head SHAs, and the
verifier output. Get its instructions from `shifts-fetch agent <seat>`, or use
the registered subagent with that name. Pass on no opinion of the code and no
history from this conversation.

If you cannot spawn an agent, it depends on what this session has done:

- It wrote none of the change: follow the reviewer seat yourself.
- It wrote any of it: say that you cannot give a clean review here, and ask the
  user to run this in a fresh session. Never review your own work silently.

## 5. Report

Give the reviewer's block as it came back: verdict, Blocking findings, Minors.
Before you pass on a Blocking finding, open the file and line it cites. If the
code plainly contradicts it, keep the finding and add what you saw.

Do not write a report file unless the user asks. Do not post to the PR unless
the user asks. Offer to fix Blocking findings with `/dayshift:build`.
