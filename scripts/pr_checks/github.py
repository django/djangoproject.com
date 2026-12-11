"""Minimal GitHub REST API helpers shared by the pull request checks.

Only the standard library is used so the checks can run in GitHub Actions
without installing the project's dependencies.
"""

import json
import logging
import urllib.error
import urllib.parse
import urllib.request
from http import HTTPStatus

GITHUB_PER_PAGE = 100
URLOPEN_TIMEOUT_SECONDS = 15
BOT_LOGIN = "github-actions[bot]"

# Repository roles that are trusted and therefore exempt from the checks.
EXEMPT_ROLES = {"triage", "write", "maintain", "admin"}


def setup_logging():
    logging.basicConfig(level=logging.INFO, format="%(levelname)s: %(message)s")


def github_request(method, path, token, repo, data=None, params=None):
    """Make an authenticated GitHub API request and return the decoded JSON."""
    url = f"https://api.github.com/repos/{repo}{path}"
    if params:
        url = f"{url}?{urllib.parse.urlencode(params)}"
    headers = {
        "Authorization": f"Bearer {token}",
        "Accept": "application/vnd.github+json",
        "X-GitHub-Api-Version": "2022-11-28",
    }
    body = None
    if data is not None:
        body = json.dumps(data).encode()
        headers["Content-Type"] = "application/json"
    req = urllib.request.Request(url, data=body, headers=headers, method=method)
    with urllib.request.urlopen(req, timeout=URLOPEN_TIMEOUT_SECONDS) as response:
        if response.status != HTTPStatus.NO_CONTENT:
            return json.loads(response.read())


def github_results(path, repo, token, params=None):
    """Yield every result from a paginated GitHub list endpoint."""
    params = dict(params or {})
    page = 1
    while True:
        results = github_request(
            "GET",
            path,
            token,
            repo,
            params={**params, "per_page": GITHUB_PER_PAGE, "page": page},
        )
        yield from results
        if len(results) < GITHUB_PER_PAGE:
            return
        page += 1


def is_bot(user):
    """Return whether a GitHub user object is a bot (Dependabot, pre-commit.ci)."""
    return user.get("type") == "Bot" or user["login"].endswith("[bot]")


def has_exempt_permissions(login, repo, token):
    """Return whether the user has a trusted role on the repository."""
    try:
        permissions = github_request(
            "GET", f"/collaborators/{login}/permission", token, repo
        )
    except urllib.error.HTTPError as exc:
        code = exc.code
        exc.close()
        if code == HTTPStatus.NOT_FOUND:
            # GitHub may answer 404 for a user who is not a collaborator.
            return False
        raise
    return permissions["role_name"] in EXEMPT_ROLES


def get_commit_count(login, repo, token, max_count, branch="main"):
    """Return how many commits the user authored on branch, up to max_count."""
    commits = github_request(
        "GET",
        "/commits",
        token,
        repo,
        params={"author": login, "per_page": max_count, "sha": branch},
    )
    return len(commits)


def get_bot_comment_ids(number, repo, token, marker):
    """Return the ids of this workflow's comments that contain marker."""
    return [
        comment["id"]
        for comment in github_results(f"/issues/{number}/comments", repo, token)
        if marker in (comment["body"] or "") and comment["user"]["login"] == BOT_LOGIN
    ]


def post_comment(number, repo, token, body):
    github_request("POST", f"/issues/{number}/comments", token, repo, {"body": body})


def update_comment(comment_id, repo, token, body):
    github_request(
        "PATCH", f"/issues/comments/{comment_id}", token, repo, {"body": body}
    )


def delete_comment(comment_id, repo, token):
    github_request("DELETE", f"/issues/comments/{comment_id}", token, repo)


def close_pr(number, repo, token):
    github_request("PATCH", f"/pulls/{number}", token, repo, {"state": "closed"})
