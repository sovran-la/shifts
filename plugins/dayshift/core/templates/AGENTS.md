# AGENTS.md

Instructions for coding agents working in this repo.

## What this is

<!-- One or two sentences: what the project does and who uses it. -->

## Verifier

One command, run from the repo root. Run it exactly as written on the final state
of every change. A change is done when it exits 0.

```sh
<format check> && <lint> && <typecheck> && <build> && <test>
```

Baseline: <passes, or which part fails today>

## Specs, plans, and todo

- **`docs/specs/` is truth.** `docs/specs/SPEC.md` indexes each area spec (`docs/specs/<area>.md`) describing caller-visible behavior. Update the affected spec when caller-visible behavior changes; if code and spec disagree, check `docs/todo/` instead of guessing.
- **`docs/plans/` is history.** Settled plans (`docs/plans/YYYY-MM-DD-<slug>.md`) record why a change happened, which specs it updated, and how it was tested.
- **`docs/todo/` is known work.** Bug reports (`<area>-<slug>.md`) and untested spec statements (`<area>-untested.md`) live here. Delete a bug todo or remove covered `-untested.md` items in the same change that resolves them.

## Layout

<!-- The few directories somebody needs to know about, one line each. -->

## Conventions

<!-- Only rules a tool does not enforce and a newcomer would get wrong. -->

## Boundaries

- Ask before a breaking change, a new dependency, or a data migration.
- Never commit credentials.
- Agents never merge. A person does.
