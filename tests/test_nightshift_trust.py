"""Who may approve an issue, and what an edit after the label does."""

import unittest
from unittest import mock

from nightshift_case import MAINTAINER, STRANGER, NightshiftCase, issue
from shifts_lib import ShiftsError
from shifts_lib import nightshift_trust as trust
from shifts_lib.nightshift_gh import GitHub

BEFORE, LABELED, AFTER = (f"2026-01-01T{hour}:00:00Z" for hour in ("09", "10", "11"))
WRITER = {"__typename": "User", "login": "writer"}


def edits(*pairs, total=None):
    return {"totalCount": total or len(pairs), "nodes": [{"editedAt": at, "editor": who} for at, who in pairs]}


def renames(*pairs):
    return {"totalCount": len(pairs), "nodes": [{"createdAt": at, "actor": who} for at, who in pairs]}


def labeled(*events):
    return {"nodes": [{"createdAt": at, "label": {"name": name}, "actor": who} for at, name, who in events]}


class Trust(NightshiftCase):
    def inspect(self, value, **state):
        self.github({1: value}, **state)
        github = GitHub(self.repo)
        github.default_branch()
        return trust.inspect(github, 1)

    def test_text_a_maintainer_approved(self):
        for name, changes in {
            "never edited": {},
            "edited by its author before the label": {"userContentEdits": edits((BEFORE, STRANGER))},
            "edited later by someone who can push": {"userContentEdits": edits((AFTER, WRITER), (BEFORE, STRANGER))},
            "renamed before the label": {"renamed": renames((BEFORE, STRANGER))},
            "approved again after an edit": {
                "userContentEdits": edits((LABELED, STRANGER)),
                "labeled": labeled((BEFORE, "nightshift", MAINTAINER), (AFTER, "nightshift", MAINTAINER)),
            },
            "other labels do not matter": {
                "labeled": labeled((LABELED, "nightshift", MAINTAINER), (AFTER, "bug", STRANGER))
            },
            "many old edits": {"userContentEdits": edits((BEFORE, STRANGER), total=500)},
        }.items():
            with self.subTest(name):
                verdict = self.inspect(issue(**changes))
                self.assertEqual((verdict.problem, verdict.gone), ("", ""))
                self.assertEqual((verdict.issue["body"], verdict.issue["number"]), ("Please fix it.", 1))

    def test_text_nobody_approved(self):
        bot = {"__typename": "Bot", "login": "maintainer"}
        for name, changes, message in (
            ("edited after", {"userContentEdits": edits((AFTER, STRANGER))}, "description was edited by `stranger`"),
            ("edited in the same second", {"userContentEdits": edits((LABELED, STRANGER))}, "edited by `stranger`"),
            ("hidden under a later edit", {
                "userContentEdits": edits((AFTER, WRITER), (AFTER, STRANGER))
            }, "edited by `stranger`"),
            ("edited by a deleted account", {"userContentEdits": edits((AFTER, None))}, "a deleted account"),
            ("renamed after", {"renamed": renames((AFTER, STRANGER))}, "title was edited by `stranger`"),
            ("more edits than we can see", {"userContentEdits": edits((AFTER, WRITER), total=101)}, "too many times"),
            ("labeled by a stranger", {"labeled": labeled((LABELED, "nightshift", STRANGER))}, "does not have write"),
            ("last labeled by a stranger", {
                "labeled": labeled((LABELED, "nightshift", MAINTAINER), (AFTER, "nightshift", STRANGER))
            }, "added by `stranger`"),
            ("labeled by a bot with a person's name", {"labeled": labeled((LABELED, "nightshift", bot))}, "added by"),
            ("labeled by nobody", {"labeled": labeled()}, "could not find who added"),
            ("labeled by an unknown", {
                "labeled": labeled((LABELED, "nightshift", {"__typename": "User", "login": "ghost"}))
            }, "added by `ghost`"),
        ):
            with self.subTest(name):
                verdict = self.inspect(issue(**changes))
                self.assertIn(message, verdict.problem)
                self.assertEqual(verdict.issue, {})

    def test_issues_that_left_the_queue(self):
        self.assertIn("closed", self.inspect(issue(state="CLOSED")).gone)
        self.assertIn("unlabeled", self.inspect(issue(labels=["nightshift-pr"])).gone)
        self.assertIn("needs-decision", self.inspect(issue(labels=["nightshift", "needs-decision"])).gone)

    def test_only_comments_from_people_who_can_push_are_passed_on(self):
        def comment(who, association, body):
            return {"body": body, "createdAt": AFTER, "authorAssociation": association, "author": who}

        nodes = [
            comment(WRITER, "COLLABORATOR", "Do A."),
            comment(STRANGER, "NONE", "Do B."),
            comment(STRANGER, "MEMBER", "Do C."),  # in the org, but cannot push here
            comment(None, "NONE", "Do D."),
        ]
        found = self.inspect(issue(comments={"totalCount": 7, "nodes": nodes})).issue
        self.assertEqual([comment["body"] for comment in found["comments"]], ["Do A."])
        self.assertEqual(found["comments_left_out"], 6)

    def test_not_knowing_is_an_error_not_an_answer(self):
        with self.assertRaisesRegex(ShiftsError, "HTTP 500"):
            self.inspect(issue(), fail=["api repos/{owner}/{repo}/collaborators"])
        self.assertFalse(GitHub(self.repo).can_write("../../x"))

    def test_a_run_hands_an_edited_issue_back_and_never_builds_it(self):
        self.github({1: issue(userContentEdits=edits((AFTER, STRANGER)))})
        report = self.nightshift()
        self.assertEqual((self.jobs(), self.now["opened"]), ([], {}))
        self.assertEqual(self.labels(1), ["needs-decision"])
        self.assertIn("edited by `stranger`", self.now["comments"][0][1])
        self.assertIn("edited by `stranger`", self.section(report, "Needs your decision"))

    def test_a_run_does_not_build_what_it_cannot_check(self):
        self.github({1: issue()}, fail=["api graphql"])
        self.assertIn("labeled `nightshift-stuck` (re-add `nightshift` to retry). gh api graphql: HTTP 500", self.nightshift())
        self.assertEqual((self.jobs(), self.labels(1)), ([], ["nightshift-stuck"]))

    def test_an_issue_github_does_not_return(self):
        with mock.patch.object(GitHub, "json", return_value={"data": {"repository": {"issue": None}}}):
            github = GitHub(self.repo)
            github.name = "octo/repo"
            with self.assertRaisesRegex(ShiftsError, "returned nothing for issue #1"):
                trust.inspect(github, 1)


if __name__ == "__main__":
    unittest.main()
