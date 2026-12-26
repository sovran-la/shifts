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

## Layout

<!-- The few directories somebody needs to know about, one line each. -->

## Conventions

<!-- Only rules a tool does not enforce and a newcomer would get wrong. -->

## Boundaries

- Ask before a breaking change, a new dependency, or a data migration.
- Never commit credentials.
- Agents never merge. A person does.
