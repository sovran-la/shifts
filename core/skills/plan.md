# Dayshift: plan

Turn an idea into a settled contract, together with the user. They own the
decisions. Your job is to find every decision the code forces, put it in front of
them clearly, and write down what they chose. Do not write implementation code.

## 1. Read first

Read the code the idea touches before you ask anything. A question the code can
answer is not a question for the user.

When the surface is wide, split it by area and send one read-only `reader` per
area, in parallel, each with one specific question. Get the instructions from
`shifts-fetch agent reader`, or use the registered `reader` subagent. When you
cannot spawn agents, read the areas yourself, one at a time.

Look for the component that owns the behavior, every caller, the invariants that
must survive, how it is tested, and what already does part of the job.

## 2. Surface the real choices

A real choice is one where the options lead to different behavior, different
compatibility, or a different cost to undo. Look for them in:

- behavior on empty, invalid, duplicate, or concurrent input
- what existing callers and stored data see afterwards
- failure: retry, surface, or degrade
- what is deliberately out of scope
- how anyone will know it works

For each one give the options, what each costs, and your recommendation with a
reason taken from the code. Ask related choices together. Settle ordinary
details yourself and list them under **Assumptions**, where the user can object.

If the idea has a flaw, say so and show why. If a smaller change would do the
job, offer it.

## 3. Iterate

Keep a visible **Open questions** list. After each answer, strike what it
settles and add what it raises. An answer that contradicts the code goes back to
the user with the evidence.

Do not close a question by guessing or by going quiet about it. If the user
defers one, move it out of scope or keep the plan open. "You decide" is an
answer: take your recommendation and record it.

The plan is settled when **Open questions** is empty and the user has approved
it. Nothing else settles it.

## 4. Write the contract

Keep it to about a page. It has to stand alone, because whoever builds it will
not have seen this conversation.

```markdown
# <Title>

**Goal:** what changes for whom, in one or two sentences.

## Behavior
1. Numbered, testable statements, including the error cases.

## Scope
- In: components and files expected to change
- Out: what is deliberately left alone

## Decisions
- <choice>: <what was chosen>, because <why>

## Assumptions
- <detail settled without asking>

## Done when
- The check or test that proves each behavior
- The verifier command in `AGENTS.md` exits 0

## Risk
Normal, or high: concurrency, persistence, auth, or security. Say why.

## Open questions
None.
```

If the work is too big for one reviewable change, split it into contracts that
each land on their own, and give the order.

## 5. Hand off

Show the contract and ask where it should live: a file in the repo, a GitHub
issue, or this conversation. Recommend one of the first two when the build or the
review will happen in another session, because neither can see this one. Write it
there word for word, not as a summary. A contract that stays in the conversation
is recorded by `/dayshift:build` in its commit message.

Then name the next step:

- `/dayshift:build` to execute it now
- the `nightshift` label on its issue, to execute it overnight

A plan with an open question is ready for neither.
