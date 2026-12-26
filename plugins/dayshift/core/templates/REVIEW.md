# REVIEW.md

The standard every change is reviewed against, whoever wrote it.

## Blocking

A finding blocks only when it names all three:

- **Trigger:** the concrete input or state that fails.
- **Path:** how a real caller reaches it.
- **Consequence:** a crash, wrong output, data loss, a security hole, or a
  broken statement in the plan or spec.

Also blocking when `docs/specs/` is in use:

- Caller-visible behavior changes without a matching update to `docs/specs/`.
- Code that contradicts its settled plan (`docs/plans/`) or area spec.
- A resolved `docs/todo/` bug file or covered `-untested.md` statement left behind.

Anything else is a Minor: one line, never blocking, never worth another round.

## Out of scope

- Whatever the verifier in `AGENTS.md` enforces.
- Style, taste, and hypothetical future callers.
- Problems that predate the change. Mention one only if the change makes it worse.

## High risk

Concurrency, persistence, auth, and security changes get a deep review. In this
repo that also covers:

<!-- Paths or subsystems, one per line. Delete this if there are none. -->

## Repo rules

<!-- Concrete pitfalls learned from this repo's history, one per line. Delete this if there are none. -->

## Resolving findings

Fix a Blocking finding with a test, or reject it with evidence. The author
answers every one. Stop when a round brings no new Blocking finding.
