"""GitHub for a nightshift run, through `gh` in the main checkout.

`gh` works out the repo and the login from there, so nothing here names either.
"""

from __future__ import annotations

import json
import re
from pathlib import Path

from shifts_lib import ShiftsError, proc

LIST_LIMIT = 1000  # `gh` lists 30 unless told otherwise
PR_FILES_LIMIT = 100
TIMEOUT = 120
QUEUE_LABEL = "nightshift"
DECISION_LABEL = "needs-decision"
PR_LABEL = "nightshift-pr"
STUCK_LABEL = "nightshift-stuck"
LABELS = {
    DECISION_LABEL: "Waiting for a decision before nightshift can run it",
    PR_LABEL: "Nightshift opened a PR for this",
    STUCK_LABEL: "Nightshift got stuck on this; fix the blocker and re-add nightshift to retry",
}
REQUEUE = f"To requeue: answer here, remove `{DECISION_LABEL}`, and add `{QUEUE_LABEL}`."

_CLOSES = re.compile(r"\b(?:close[sd]?|fix(?:e[sd])?|resolve[sd]?):?\s+#(\d+)\b", re.IGNORECASE)
_LOGIN = re.compile(r"[A-Za-z0-9_-]+")


class GitHub:
    def __init__(self, checkout: Path):
        self.checkout = checkout
        self.name = ""  # owner/name, once `repo` has run
        self._writers: dict[str, bool] = {}

    # --- plumbing

    def gh(self, *args: str) -> str:
        done = self._run(*args)
        if done.code or done.timed_out:
            raise ShiftsError(self._failure(args, done))
        return done.out

    def json(self, *args: str):
        text = self.gh(*args)
        try:
            return json.loads(text)
        except ValueError as error:
            raise ShiftsError(f"gh {' '.join(args[:2])} did not return JSON") from error

    def _run(self, *args: str) -> proc.Done:
        return proc.run(["gh", *args], self.checkout, TIMEOUT)

    @staticmethod
    def _failure(args: tuple[str, ...], done: proc.Done) -> str:
        reason = "timed out" if done.timed_out else done.err.strip() or f"exited {done.code}"
        return f"gh {' '.join(args[:2])}: {reason}"

    # --- the repo

    def default_branch(self) -> str:
        """Learn the repo's name and return its default branch. Proves `gh` works."""
        info = self.json("repo", "view", "--json", "nameWithOwner,defaultBranchRef")
        self.name = info["nameWithOwner"]
        return info["defaultBranchRef"]["name"]

    def ensure_labels(self) -> None:
        listed = self.json("label", "list", "--limit", str(LIST_LIMIT), "--json", "name")
        existing = {label["name"].lower() for label in listed}
        for name, description in LABELS.items():
            if name not in existing:
                self.gh("label", "create", name, "--force", "--description", description)

    def can_write(self, login: str) -> bool:
        """Whether `login` may push here. The API reports maintain as write, triage as read."""
        if not _LOGIN.fullmatch(login):
            return False
        if login not in self._writers:
            done = self._run("api", f"repos/{{owner}}/{{repo}}/collaborators/{login}/permission", "--jq", ".permission")
            if done.code and "HTTP 404" not in done.err:
                raise ShiftsError(self._failure(("api", "permission"), done))
            self._writers[login] = done.code == 0 and done.out.strip() in ("admin", "write")
        return self._writers[login]

    # --- issues

    def queue(self) -> list[dict]:
        """Every open issue labeled `nightshift`, oldest first.

        Sorted here: `--search` would use an index that lags behind label changes.
        """
        fields = "number,title,url"
        issues = self.json(
            "issue", "list", "--label", QUEUE_LABEL, "--state", "open", "--limit", str(LIST_LIMIT), "--json", fields
        )
        return sorted(issues, key=lambda issue: issue["number"])

    def hand_back(self, number: int, body: str, file: Path) -> None:
        """Ask the question, then swap the labels.

        In that order: if the comment fails, the issue keeps its place in the queue
        instead of losing it without an explanation.
        """
        file.write_text(f"{body.strip()}\n\n{REQUEUE}\n", encoding="utf-8")
        self.gh("issue", "comment", str(number), "--body-file", str(file))
        self.swap_label(number, DECISION_LABEL)

    def swap_label(self, number: int, label: str) -> None:
        self.gh("issue", "edit", str(number), "--remove-label", QUEUE_LABEL, "--add-label", label)

    # --- pull requests

    def open_prs(self) -> list[dict]:
        fields = "number,title,url,headRefName,isDraft,body,closingIssuesReferences"
        return self.json("pr", "list", "--state", "open", "--limit", str(LIST_LIMIT), "--json", fields)

    def open_pr_files(self, limit: int = PR_FILES_LIMIT) -> dict[int, list]:
        """Fetch changed file lists for at most `limit` newest open PRs."""
        rows = self.json("pr", "list", "--state", "open", "--limit", str(limit), "--json", "number,files")
        return {row["number"]: row.get("files") or [] for row in rows if isinstance(row, dict) and "number" in row}

    def covering(self, prs: list[dict], number: int) -> dict | None:
        """The open PR that closes issue `number`, if there is one.

        GitHub only links a closing keyword when the PR targets the default branch,
        so the body is read as well.
        """
        for pr in prs:
            linked = {ref["url"].lower() for ref in pr.get("closingIssuesReferences") or []}
            named = {int(found) for found in _CLOSES.findall(pr.get("body") or "")}
            if number in named or any(url.endswith(f"/{self.name.lower()}/issues/{number}") for url in linked):
                return pr
        return None

    def create_draft(self, base: str, branch: str, title: str, body: Path) -> str:
        out = self.gh(
            "pr", "create", "--draft", "--base", base, "--head", branch, "--title", title, "--body-file", str(body)
        )
        found = re.findall(r"https://\S+/pull/\d+", out)
        if not found:
            raise ShiftsError("gh pr create did not print the PR's address")
        return found[-1]

    def edit_body(self, pr: str, body: Path) -> None:
        self.gh("pr", "edit", pr, "--body-file", str(body))

    def mark_ready(self, pr: str) -> None:
        self.gh("pr", "ready", pr)
