# AGENTS.md

Instructions for coding agents working in this repo.

## What this is

<!-- One or two sentences: what the project does and who uses it. -->

## Verifier

Deterministic checks. Run all of them on the final state of every change. A
change is not done until they pass.

| Check | Command | Baseline |
|---|---|---|
| Format | `<command>` | <pass, fail, or none> |
| Lint | `<command>` | <pass, fail, or none> |
| Typecheck | `<command>` | <pass, fail, or none> |
| Build | `<command>` | <pass, fail, or none> |
| Test | `<command>` | <pass, fail, or none> |

## Layout

<!-- The few directories somebody needs to know about, one line each. -->

## Conventions

<!-- Only rules a tool does not enforce and a newcomer would get wrong. -->

## Boundaries

- Ask before a breaking change, a new dependency, or a data migration.
- Never commit credentials.
- Agents never merge. A person does.
