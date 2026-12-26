"""Whether an issue still says what a maintainer approved.

Anyone can open an issue on a public repo, and can edit it after somebody labels
it. The label approves the text as it was at that moment. So the label has to come
from someone who can push, and nobody else may have changed the text since.

The text checked here is the text the workers get. They never fetch it again, so
an edit made during the run cannot reach them.
"""

from __future__ import annotations

from dataclasses import dataclass, field

from shifts_lib import ShiftsError
from shifts_lib.nightshift_gh import DECISION_LABEL, QUEUE_LABEL, GitHub

QUERY = """
query($owner: String!, $repo: String!, $number: Int!) {
  repository(owner: $owner, name: $repo) {
    issue(number: $number) {
      number title url state body
      labels(first: 100) { nodes { name } }
      userContentEdits(first: 100) { totalCount nodes { editedAt editor { __typename login } } }
      labeled: timelineItems(last: 100, itemTypes: [LABELED_EVENT]) {
        nodes { ... on LabeledEvent { createdAt label { name } actor { __typename login } } }
      }
      renamed: timelineItems(last: 100, itemTypes: [RENAMED_TITLE_EVENT]) {
        totalCount nodes { ... on RenamedTitleEvent { createdAt actor { __typename login } } }
      }
      comments(last: 100) {
        totalCount nodes { body createdAt authorAssociation author { __typename login } }
      }
    }
  }
}
"""


@dataclass(frozen=True)
class Verdict:
    """`gone` means skip it, `problem` means hand it back, neither means go."""

    issue: dict = field(default_factory=dict)
    gone: str = ""
    problem: str = ""


def inspect(github: GitHub, number: int) -> Verdict:
    """Read issue `number` and decide whether it may be worked on."""
    issue = _fetch(github, number)
    labels = {label["name"].lower() for label in issue["labels"]["nodes"]}
    if issue["state"] != "OPEN" or QUEUE_LABEL not in labels:
        return Verdict(gone="closed or unlabeled since the queue was read")
    if DECISION_LABEL in labels:
        return Verdict(gone=f"also labeled `{DECISION_LABEL}`")
    problem = _problem(github, issue)
    if problem:
        return Verdict(problem=problem)
    comments, ignored = _trusted_comments(github, issue["comments"])
    contract = {key: issue[key] for key in ("number", "title", "url", "body")}
    return Verdict({**contract, "comments": comments, "comments_left_out": ignored})


def _fetch(github: GitHub, number: int) -> dict:
    owner, repo = github.name.split("/")
    fields = ("-f", f"owner={owner}", "-f", f"repo={repo}", "-F", f"number={number}")
    data = github.json("api", "graphql", "-f", f"query={QUERY}", *fields)
    issue = ((data.get("data") or {}).get("repository") or {}).get("issue")
    if not issue:
        raise ShiftsError(f"GitHub returned nothing for issue #{number}")
    return issue


def _problem(github: GitHub, issue: dict) -> str:
    approvals = [event for event in issue["labeled"]["nodes"] if event["label"]["name"].lower() == QUEUE_LABEL]
    if not approvals:
        return f"Nightshift could not find who added the `{QUEUE_LABEL}` label."
    approval = max(approvals, key=lambda event: event["createdAt"])
    if not _is_writer(github, approval["actor"]):
        return (
            f"The `{QUEUE_LABEL}` label was added by {_who(approval['actor'])}, who does not have write access here. "
            "Someone who does has to read this issue and add the label."
        )

    since = approval["createdAt"]
    changes = [("description", node["editedAt"], node["editor"]) for node in issue["userContentEdits"]["nodes"]]
    changes += [("title", node["createdAt"], node["actor"]) for node in issue["renamed"]["nodes"]]
    # Timestamps have one-second steps. A tie could be either order, so it counts.
    for what, when, who in changes:
        if when >= since and not _is_writer(github, who):
            return (
                f"The {what} was edited by {_who(who)}, who does not have write access here, after the "
                f"`{QUEUE_LABEL}` label was added. The label approved the earlier text. "
                "Someone with write access has to read the current text and add the label again."
            )
    for key, stamp in (("userContentEdits", "editedAt"), ("renamed", "createdAt")):
        seen = [node[stamp] for node in issue[key]["nodes"]]
        if issue[key]["totalCount"] > len(seen) and min(seen, default=since) >= since:
            return "This issue was edited too many times since it was labeled for nightshift to check them all."
    return ""


def _trusted_comments(github: GitHub, comments: dict) -> tuple[list[dict], int]:
    """Comments by people who can push. Anyone else's cannot settle a decision."""
    kept = [
        {"author": node["author"]["login"], "at": node["createdAt"], "body": node["body"]}
        for node in comments["nodes"]
        # The association is only a filter. It spares a lookup for each passer-by.
        if node["authorAssociation"] in ("OWNER", "MEMBER", "COLLABORATOR") and _is_writer(github, node["author"])
    ]
    return kept, comments["totalCount"] - len(kept)


def _is_writer(github: GitHub, actor: dict | None) -> bool:
    # A bot can share a login with a person, so the account type matters.
    return bool(actor) and actor["__typename"] == "User" and github.can_write(actor["login"])


def _who(actor: dict | None) -> str:
    return f"`{actor['login']}`" if actor else "a deleted account"
