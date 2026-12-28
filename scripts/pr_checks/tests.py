"""
Tests for the pull request checks.

Run with: python -m unittest discover --start-directory scripts --pattern tests.py
"""

import urllib.error
from datetime import UTC, datetime, timedelta
from unittest import TestCase, mock

from pr_checks import github, pr_limit, pr_quality

REPO = "django/djangoproject.com"
TOKEN = "token"
NOW = datetime(2026, 12, 11, 12, 0, tzinfo=UTC)

TEMPLATE = """\
#### AI Assistance Disclosure (REQUIRED)

<!-- Select exactly ONE of the following: -->

- [{no_ai}] **No AI tools were used** in preparing this PR.
- [{ai}] **If AI tools were used**, I have disclosed which ones and fully \
reviewed and verified their output.

<!-- If AI tools were used, provide which tools were used below. -->
"""


def make_body(no_ai=" ", ai=" ", extra=""):
    return extra + "\n\n" + TEMPLATE.format(no_ai=no_ai, ai=ai)


def make_pr(number=10, body=None, login="newcomer", user_type="User", age=None):
    created_at = NOW - (age if age is not None else timedelta(hours=1))
    return {
        "number": number,
        "state": "open",
        "body": body if body is not None else make_body(no_ai="x"),
        "user": {"login": login, "type": user_type},
        "created_at": created_at.isoformat().replace("+00:00", "Z"),
    }


def http_error(code):
    return urllib.error.HTTPError("url", code, "error", {}, None)


class FakeGitHub:
    """Stand-in for github_request that records writes."""

    def __init__(
        self,
        pr,
        open_prs=None,
        issues=None,
        role=None,
        commits=0,
        comments=None,
    ):
        self.pr = pr
        self.open_prs = open_prs if open_prs is not None else [pr]
        self.issues = issues or []
        self.role = role
        self.commits = commits
        self.comments = comments or []
        self.writes = []

    def __call__(self, method, path, token, repo, data=None, params=None):
        if method != "GET":
            self.writes.append((method, path, data))
            return {}
        if path.startswith("/collaborators/"):
            if self.role is None:
                raise http_error(404)
            return {"role_name": self.role}
        if path == "/commits":
            return [{}] * min(self.commits, params["per_page"])
        if path == "/pulls":
            return self.open_prs if params.get("page", 1) == 1 else []
        if path.startswith("/pulls/"):
            return self.pr
        if path == "/issues":
            return self.issues if params.get("page", 1) == 1 else []
        if path.endswith("/comments"):
            return self.comments if params.get("page", 1) == 1 else []
        raise AssertionError(f"Unexpected request: {method} {path}")

    @property
    def closed(self):
        return any(
            method == "PATCH" and data == {"state": "closed"}
            for method, _, data in self.writes
        )

    def posted(self):
        return [data["body"] for method, path, data in self.writes if method == "POST"]


def bot_comment(comment_id, marker):
    return {
        "id": comment_id,
        "body": f"{marker}\n\ntext",
        "user": {"login": github.BOT_LOGIN},
    }


class HasExemptPermissionsTests(TestCase):
    def test_roles(self):
        for role, expected in [
            ("read", False),
            ("triage", True),
            ("write", True),
            ("maintain", True),
            ("admin", True),
        ]:
            with (
                self.subTest(role=role),
                mock.patch.object(github, "github_request", FakeGitHub({}, role=role)),
            ):
                self.assertIs(
                    github.has_exempt_permissions("user", REPO, TOKEN), expected
                )

    def test_not_a_collaborator(self):
        with mock.patch.object(github, "github_request", FakeGitHub({})):
            self.assertIs(github.has_exempt_permissions("user", REPO, TOKEN), False)

    def test_other_errors_are_raised(self):
        with (
            mock.patch.object(github, "github_request", side_effect=http_error(500)),
            self.assertRaises(urllib.error.HTTPError),
        ):
            github.has_exempt_permissions("user", REPO, TOKEN)


class PRLimitTests(TestCase):
    def run_check(self, fake, autoclose=True):
        with (
            mock.patch.object(github, "github_request", fake),
            mock.patch.object(pr_limit, "github_request", fake),
        ):
            pr_limit.main(REPO, TOKEN, fake.pr["number"], autoclose=autoclose, now=NOW)
        return fake

    def other_pr(self, number=5, age=timedelta(days=10)):
        item = make_pr(number=number, age=age)
        item["pull_request"] = {}
        return item

    def test_closes_second_pr_from_new_contributor(self):
        fake = self.run_check(
            FakeGitHub(make_pr(), issues=[make_pr(), self.other_pr()])
        )
        self.assertTrue(fake.closed)
        (message,) = fake.posted()
        self.assertIn(pr_limit.COMMENT_MARKER, message)
        self.assertIn("#5", message)

    def test_first_pr_is_allowed(self):
        fake = self.run_check(FakeGitHub(make_pr(), issues=[make_pr()]))
        self.assertEqual(fake.writes, [])

    def test_issues_are_not_counted(self):
        issue = make_pr(number=5)  # No "pull_request" key: a GitHub issue.
        fake = self.run_check(FakeGitHub(make_pr(), issues=[make_pr(), issue]))
        self.assertEqual(fake.writes, [])

    def test_old_prs_are_not_counted(self):
        old = self.other_pr(age=timedelta(days=pr_limit.LOOKBACK_DAYS + 1))
        fake = self.run_check(FakeGitHub(make_pr(), issues=[make_pr(), old]))
        self.assertEqual(fake.writes, [])

    def test_experienced_contributor(self):
        fake = self.run_check(
            FakeGitHub(
                make_pr(),
                issues=[make_pr(), self.other_pr()],
                commits=pr_limit.MIN_COMMITS,
            )
        )
        self.assertEqual(fake.writes, [])

    def test_exempt_role(self):
        fake = self.run_check(
            FakeGitHub(make_pr(), issues=[make_pr(), self.other_pr()], role="triage")
        )
        self.assertEqual(fake.writes, [])

    def test_bots_are_exempt(self):
        pr = make_pr(login="dependabot[bot]", user_type="Bot")
        fake = self.run_check(FakeGitHub(pr, issues=[pr, self.other_pr()]))
        self.assertEqual(fake.writes, [])

    def test_autoclose_disabled(self):
        fake = self.run_check(
            FakeGitHub(make_pr(), issues=[make_pr(), self.other_pr()]),
            autoclose=False,
        )
        self.assertEqual(fake.writes, [])

    def test_does_not_comment_twice(self):
        fake = self.run_check(
            FakeGitHub(
                make_pr(),
                issues=[make_pr(), self.other_pr()],
                comments=[bot_comment(1, pr_limit.COMMENT_MARKER)],
            )
        )
        self.assertTrue(fake.closed)
        self.assertEqual(fake.posted(), [])


class AIDisclosureTests(TestCase):
    def test_one_box_ticked(self):
        self.assertIsNone(pr_quality.check_ai_disclosure(make_body(no_ai="x")))
        self.assertIsNone(pr_quality.check_ai_disclosure(make_body(ai="X")))

    def test_no_box_ticked(self):
        self.assertEqual(
            pr_quality.check_ai_disclosure(make_body()),
            pr_quality.WRONG_DISCLOSURE_COUNT.format(count=0),
        )

    def test_both_boxes_ticked(self):
        self.assertEqual(
            pr_quality.check_ai_disclosure(make_body(no_ai="x", ai="x")),
            pr_quality.WRONG_DISCLOSURE_COUNT.format(count=2),
        )

    def test_template_removed(self):
        for body in [None, "", "Fixed a typo."]:
            with self.subTest(body=body):
                self.assertEqual(
                    pr_quality.check_ai_disclosure(body),
                    pr_quality.MISSING_DISCLOSURE,
                )

    def test_boxes_in_html_comments_are_ignored(self):
        body = "<!-- - [x] **No AI tools were used** -->"
        self.assertEqual(
            pr_quality.check_ai_disclosure(body), pr_quality.MISSING_DISCLOSURE
        )


class DuplicatePRTests(TestCase):
    def test_referenced_issues(self):
        body = "Fixes #12. closes: #13, Refs #14, see #15 <!-- fixes #16 -->"
        self.assertEqual(pr_quality.get_referenced_issues(body), {12, 13, 14})

    def test_older_pr_for_same_issue(self):
        older = make_pr(number=5, body=make_body(no_ai="x", extra="Fixes #3"))
        pr = make_pr(number=10, body=make_body(no_ai="x", extra="Refs #3"))
        errors = pr_quality.check_duplicates(pr, [older, pr])
        self.assertEqual(errors, [pr_quality.DUPLICATE_PR.format(issue=3, others="#5")])

    def test_newer_pr_is_not_a_duplicate_of_older(self):
        older = make_pr(number=5, body="Fixes #3")
        newer = make_pr(number=10, body="Fixes #3")
        self.assertEqual(pr_quality.check_duplicates(older, [older, newer]), [])

    def test_different_issues(self):
        older = make_pr(number=5, body="Fixes #3")
        pr = make_pr(number=10, body="Fixes #4")
        self.assertEqual(pr_quality.check_duplicates(pr, [older, pr]), [])

    def test_bot_prs_are_ignored(self):
        older = make_pr(number=5, body="Fixes #3", login="bot[bot]", user_type="Bot")
        pr = make_pr(number=10, body="Fixes #3")
        self.assertEqual(pr_quality.check_duplicates(pr, [older, pr]), [])


class PRQualityTests(TestCase):
    def run_check(self, fake, autoclose=True, recheck=False):
        with (
            mock.patch.object(github, "github_request", fake),
            mock.patch.object(pr_quality, "github_request", fake),
        ):
            pr_quality.main(
                REPO,
                TOKEN,
                pr_number=fake.pr["number"],
                recheck=recheck,
                autoclose=autoclose,
                now=NOW,
            )
        return fake

    def test_valid_pr(self):
        fake = self.run_check(FakeGitHub(make_pr()))
        self.assertEqual(fake.writes, [])

    def test_valid_pr_removes_old_warning(self):
        fake = self.run_check(
            FakeGitHub(make_pr(), comments=[bot_comment(7, pr_quality.WARNING_MARKER)])
        )
        self.assertEqual(fake.writes, [("DELETE", "/issues/comments/7", None)])

    def test_new_invalid_pr_gets_warning(self):
        fake = self.run_check(FakeGitHub(make_pr(body=make_body())))
        self.assertFalse(fake.closed)
        (message,) = fake.posted()
        self.assertIn(pr_quality.WARNING_MARKER, message)
        self.assertIn("exactly one", message)

    def test_existing_warning_is_updated(self):
        fake = self.run_check(
            FakeGitHub(
                make_pr(body=make_body()),
                comments=[bot_comment(7, pr_quality.WARNING_MARKER)],
            )
        )
        ((method, path, _),) = fake.writes
        self.assertEqual((method, path), ("PATCH", "/issues/comments/7"))

    def test_invalid_pr_closed_after_grace_period(self):
        pr = make_pr(body=make_body(), age=pr_quality.AUTOCLOSE_GRACE_PERIOD)
        fake = self.run_check(FakeGitHub(pr))
        self.assertTrue(fake.closed)
        (message,) = fake.posted()
        self.assertIn(pr_quality.CLOSING_MARKER, message)

    def test_autoclose_disabled(self):
        pr = make_pr(body=make_body(), age=timedelta(days=3))
        fake = self.run_check(FakeGitHub(pr), autoclose=False)
        self.assertFalse(fake.closed)
        (message,) = fake.posted()
        self.assertIn(pr_quality.WARNING_MARKER, message)

    def test_exempt_role(self):
        pr = make_pr(body="", age=timedelta(days=3))
        fake = self.run_check(FakeGitHub(pr, role="write"))
        self.assertEqual(fake.writes, [])

    def test_bots_are_exempt(self):
        pr = make_pr(body="", login="pre-commit-ci[bot]", user_type="Bot")
        fake = self.run_check(FakeGitHub(pr))
        self.assertEqual(fake.writes, [])

    def test_recheck_checks_every_open_pr(self):
        old_invalid = make_pr(number=3, body="", age=timedelta(days=2))
        valid = make_pr(number=4)
        fake = self.run_check(
            FakeGitHub(valid, open_prs=[old_invalid, valid]), recheck=True
        )
        self.assertEqual(
            [path for method, path, _ in fake.writes if method == "PATCH"],
            ["/pulls/3"],
        )
