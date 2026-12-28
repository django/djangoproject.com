#!/usr/bin/env python3
"""
Limit open pull requests from new contributors.

A pull request is closed when its author:

* has fewer than MIN_COMMITS commits on main,
* already has another open pull request created within LOOKBACK_DAYS, and
* is neither a bot nor someone with triage, write, maintain or admin
  permissions on the repository.

This mirrors the limit used on django/django.

Required environment variables:
    GITHUB_TOKEN  GitHub API token
    PR_NUMBER     Pull request number
    PR_REPO       Repository in "owner/repo" format

Optional environment variables:
    AUTOCLOSE     Set to "true" to comment and close (default: log only)
"""

import logging
import os
import sys
from datetime import UTC, datetime, timedelta

from pr_checks.github import (
    close_pr,
    get_bot_comment_ids,
    get_commit_count,
    github_request,
    github_results,
    has_exempt_permissions,
    is_bot,
    post_comment,
    setup_logging,
)

MIN_COMMITS = 5
LOOKBACK_DAYS = 180  # Approximately six months.
COMMENT_MARKER = "<!-- djangoproject-pr-limit -->"

logger = logging.getLogger(__name__)


def get_other_open_prs(pr_number, author, repo, token, cutoff):
    """Return the author's other open PRs created on or after cutoff."""
    matches = []
    for item in github_results(
        "/issues",
        repo,
        token,
        params={
            "creator": author,
            "state": "open",
            "sort": "created",
            "direction": "desc",
        },
    ):
        if datetime.fromisoformat(item["created_at"]) < cutoff:
            break
        # This repository also uses GitHub issues: only count pull requests.
        if "pull_request" in item and item["number"] != pr_number:
            matches.append(item["number"])
    return matches


def get_closing_message(other_pr_numbers):
    other_prs = ", ".join(f"#{number}" for number in sorted(other_pr_numbers))
    return (
        f"{COMMENT_MARKER}\n\n"
        "Thank you for contributing to djangoproject.com!\n\n"
        f"Since you have fewer than {MIN_COMMITS} commits on the `main` branch "
        "and already have an open pull request created within the past "
        f"{LOOKBACK_DAYS} days ({other_prs}), please finish or close that pull "
        "request before opening another. We are closing this pull request "
        "because you have reached this limit.\n\n"
        "Please focus on your existing pull request and any outstanding review "
        "feedback. If you would rather work on this change, close your existing "
        "pull request and leave a comment here asking for this one to be "
        "reopened."
    )


def main(repo, token, pr_number, autoclose=False, now=None):
    pr_number = int(pr_number)
    now = now or datetime.now(UTC)
    pr = github_request("GET", f"/pulls/{pr_number}", token, repo)
    if pr["state"] != "open":
        logger.info("PR #%s is already closed -- skipping.", pr_number)
        return 0

    author = pr["user"]["login"]
    if is_bot(pr["user"]):
        logger.info("PR #%s was opened by a bot -- skipping.", pr_number)
        return 0
    if has_exempt_permissions(author, repo, token):
        logger.info("PR #%s author has exempt repository permissions.", pr_number)
        return 0
    if get_commit_count(author, repo, token, max_count=MIN_COMMITS) >= MIN_COMMITS:
        logger.info("PR #%s author meets the commit threshold.", pr_number)
        return 0

    cutoff = now - timedelta(days=LOOKBACK_DAYS)
    others = get_other_open_prs(pr_number, author, repo, token, cutoff)
    if not others:
        logger.info("PR #%s author has no other recent open PRs.", pr_number)
        return 0

    logger.info(
        "PR #%s exceeds the limit; other recent open PRs: %s.",
        pr_number,
        ", ".join(f"#{number}" for number in others),
    )
    if not autoclose:
        logger.info("AUTOCLOSE is disabled -- would close PR #%s.", pr_number)
        return 0

    # Do not comment if the PR was closed while the checks were running.
    pr = github_request("GET", f"/pulls/{pr_number}", token, repo)
    if pr["state"] != "open":
        return 0
    # Post the explanation first: if commenting fails, the PR stays open.
    if not get_bot_comment_ids(pr_number, repo, token, COMMENT_MARKER):
        post_comment(pr_number, repo, token, get_closing_message(others))
    close_pr(pr_number, repo, token)
    logger.info("Closed PR #%s because its author has reached the limit.", pr_number)
    return 0


if __name__ == "__main__":
    setup_logging()
    sys.exit(
        main(
            repo=os.environ["PR_REPO"],
            token=os.environ["GITHUB_TOKEN"],
            pr_number=os.environ["PR_NUMBER"],
            autoclose=os.environ.get("AUTOCLOSE", "").lower() == "true",
        )
    )
