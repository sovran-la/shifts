# Tracker: GitHub Issues

The queue is the repo's open issues with the `nightshift` label. The `nightshift`
command reads it and changes the labels. This is what it does and why, so that a
job can rely on it.

## Labels

| Label | Meaning | Who sets it |
|---|---|---|
| `nightshift` | Approved to run unattended | A person with write access |
| `needs-decision` | Waiting for a person to decide something | Nightshift |
| `nightshift-pr` | Nightshift opened a PR for it | Nightshift |
| `nightshift-stuck` | Nightshift got stuck without opening a PR | Nightshift |

Opening a PR swaps `nightshift` for `nightshift-pr`. If that PR is closed without
merging, the issue stays out of the queue until a person adds `nightshift` again.
If an issue gets stuck without opening a PR, Nightshift swaps `nightshift` for
`nightshift-stuck` so future runs do not retry it automatically; re-add
`nightshift` once the blocker is fixed. Nightshift never adds `nightshift` to
anything.

## What the label approves

Anyone can write an issue on a public repo, and can edit it later. The label
approves the text as it was at that moment. An issue is worked on only when:

- the person who last added `nightshift` has write access to the repo
- nobody without write access has edited the title or description since then

Otherwise it goes back with `needs-decision` and a comment that says why. Adding
the label again approves the current text.

The issue file holds `number`, `title`, `url`, `body`, `comments`, and
`comments_left_out`. Only comments from people with write access are in it, because
nobody else can settle a decision. `comments_left_out` counts the rest.

## Asking for a decision

A `reason` is posted as a comment, and then the labels are swapped. Keep it short,
and make it answerable in one line:

```markdown
**Decision needed:** <the exact question>

- **A:** <option and what it means>
- **B:** <option and what it means>

<What in the code forces the choice, with path:line. A recommendation, if the
code supports one.>
```

The command adds the line that explains how to requeue the issue.
