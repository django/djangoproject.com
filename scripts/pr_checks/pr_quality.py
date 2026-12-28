#!/usr/bin/env python3
"""
Check that pull requests follow the pull request template.

Two problems are detected:

* The "AI Assistance Disclosure" section of the template is missing, or does
  not have exactly one of its two boxes ticked.
* The pull request references a GitHub issue (for example "Fixes #123") that
  an older open pull request already references.

When a problem is found, a comment explains it. If the problem is still there
once the pull request is older than AUTOCLOSE_GRACE_PERIOD, the pull request
is closed. When the problems are fixed, the comment is removed. Bots and users
with triage, write, maintain or admin permissions are exempt.

Required environment variables:
    GITHUB_TOKEN  GitHub API token
    PR_REPO       Repository in "owner/repo" format
    PR_NUMBER     Pull request number (unless RECHECK is "true")

Optional environment variables:
    RECHECK       Set to "true" to check every open pull request
    AUTOCLOSE     Set to "true" to close failing pull requests after the
                  grace period (default: comment only)
"""

import logging
import os
import re
import sys
from datetime import UTC, datetime, timedelta

from pr_checks.github import (
    close_pr,
    delete_comment,
    get_bot_comment_ids,
    github_request,
    github_results,
    has_exempt_permissions,
    is_bot,
    post_comment,
    setup_logging,
    update_comment,
)

AUTOCLOSE_GRACE_PERIOD = timedelta(days=1)
WARNING_MARKER = "<!-- djangoproject-pr-quality -->"
CLOSING_MARKER = "<!-- djangoproject-pr-quality-closed -->"

NO_AI_OPTION = "No AI tools were used"
AI_USED_OPTION = "If AI tools were used"
CHECKBOX_RE = re.compile(r"^\s*[-*]\s*\[(?P<mark>[ xX])\]\s*(?P<label>.*)$")
HTML_COMMENT_RE = re.compile(r"<!--.*?-->", re.DOTALL)
# "Fixes #12", "closes: #12", "Refs #12", ...
ISSUE_REFERENCE_RE = re.compile(
    r"\b(?:close[sd]?|fix(?:e[sd])?|resolve[sd]?|refs?)\b\s*:?\s*#(\d+)",
    re.IGNORECASE,
)

MISSING_DISCLOSURE = (
    "The **AI Assistance Disclosure** section of the pull request template is "
    "missing. Please edit the description to restore it and tick exactly one "
    "box."
)
WRONG_DISCLOSURE_COUNT = (
    "Please tick **exactly one** box in the **AI Assistance Disclosure** "
    "section of the pull request description ({count} ticked)."
)
DUPLICATE_PR = (
    "#{issue} already has an open pull request ({others}). Please help review "
    "or improve that pull request instead of opening a new one for the same "
    "issue."
)

logger = logging.getLogger(__name__)


def strip_html_comments(text):
    return HTML_COMMENT_RE.sub("", text or "")


def check_ai_disclosure(body):
    """Return an error message, or None if the disclosure is filled in."""
    ticked = 0
    found = False
    for line in strip_html_comments(body).splitlines():
        match = CHECKBOX_RE.match(line)
        if not match:
            continue
        label = match["label"]
        if NO_AI_OPTION in label or AI_USED_OPTION in label:
            found = True
            ticked += match["mark"] != " "
    if not found:
        return MISSING_DISCLOSURE
    if ticked != 1:
        return WRONG_DISCLOSURE_COUNT.format(count=ticked)
    return None


def get_referenced_issues(body):
    return {int(n) for n in ISSUE_REFERENCE_RE.findall(strip_html_comments(body))}


def check_duplicates(pr, open_prs):
    """Return error messages for issues that an older open PR already targets."""
    errors = []
    for issue in sorted(get_referenced_issues(pr["body"])):
        others = sorted(
            other["number"]
            for other in open_prs
            if other["number"] < pr["number"]
            and other["number"] != issue
            and not is_bot(other["user"])
            and issue in get_referenced_issues(other["body"])
        )
        if others:
            errors.append(
                DUPLICATE_PR.format(
                    issue=issue, others=", ".join(f"#{n}" for n in others)
                )
            )
    return errors


def get_errors(pr, open_prs):
    errors = []
    if disclosure_error := check_ai_disclosure(pr["body"]):
        errors.append(disclosure_error)
    errors.extend(check_duplicates(pr, open_prs))
    return errors


def get_warning_message(errors):
    problems = "\n".join(f"- {error}" for error in errors)
    hours = int(AUTOCLOSE_GRACE_PERIOD.total_seconds() // 3600)
    return (
        f"{WARNING_MARKER}\n\n"
        "Thank you for contributing to djangoproject.com! This pull request "
        f"needs attention:\n\n{problems}\n\n"
        f"Pull requests that still have these problems {hours} hours after "
        "they were opened are closed automatically. This comment is removed "
        "once the problems are fixed."
    )


def get_closing_message(errors):
    problems = "\n".join(f"- {error}" for error in errors)
    return (
        f"{CLOSING_MARKER}\n\n"
        "This pull request was closed automatically because it still has "
        f"these problems:\n\n{problems}\n\n"
        "Once they are fixed, leave a comment asking for it to be reopened."
    )


def check_pr(pr, open_prs, repo, token, autoclose, now):
    number = pr["number"]
    if pr["state"] != "open":
        logger.info("PR #%s is already closed -- skipping.", number)
        return
    if is_bot(pr["user"]):
        logger.info("PR #%s was opened by a bot -- skipping.", number)
        return
    if has_exempt_permissions(pr["user"]["login"], repo, token):
        logger.info("PR #%s author has exempt repository permissions.", number)
        return

    errors = get_errors(pr, open_prs)
    warning_ids = get_bot_comment_ids(number, repo, token, WARNING_MARKER)
    if not errors:
        logger.info("PR #%s passes the quality checks.", number)
        for comment_id in warning_ids:
            delete_comment(comment_id, repo, token)
        return

    for error in errors:
        logger.info("PR #%s: %s", number, error)
    age = now - datetime.fromisoformat(pr["created_at"])
    if autoclose and age >= AUTOCLOSE_GRACE_PERIOD:
        if not get_bot_comment_ids(number, repo, token, CLOSING_MARKER):
            post_comment(number, repo, token, get_closing_message(errors))
        close_pr(number, repo, token)
        logger.info("Closed PR #%s after the grace period.", number)
        return

    message = get_warning_message(errors)
    if warning_ids:
        update_comment(warning_ids[0], repo, token, message)
    else:
        post_comment(number, repo, token, message)


def main(repo, token, pr_number=None, recheck=False, autoclose=False, now=None):
    now = now or datetime.now(UTC)
    open_prs = list(github_results("/pulls", repo, token, params={"state": "open"}))
    if recheck:
        targets = open_prs
    else:
        targets = [github_request("GET", f"/pulls/{int(pr_number)}", token, repo)]
    for pr in targets:
        check_pr(pr, open_prs, repo, token, autoclose, now)
    return 0


if __name__ == "__main__":
    setup_logging()
    sys.exit(
        main(
            repo=os.environ["PR_REPO"],
            token=os.environ["GITHUB_TOKEN"],
            pr_number=os.environ.get("PR_NUMBER"),
            recheck=os.environ.get("RECHECK", "").lower() == "true",
            autoclose=os.environ.get("AUTOCLOSE", "").lower() == "true",
        )
    )
