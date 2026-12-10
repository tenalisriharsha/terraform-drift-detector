"""Open or update a GitHub issue summarizing the current drift report.

Talks to the GitHub REST API directly over ``urllib`` so no extra
dependency is required beyond the standard library. Repeated runs update
the same issue instead of opening duplicates: the open issue carrying a
stable label (default ``tfdrift-report``) is found and its body replaced,
rather than matching on title or a hidden marker, since a label survives
the user renaming or rewording the issue.
"""

from __future__ import annotations

import json
import urllib.error
import urllib.parse
import urllib.request
from typing import Any

from ..models import Drift
from .format import format_markdown

API_ROOT = "https://api.github.com"
DEFAULT_LABEL = "tfdrift-report"
DEFAULT_TITLE = "tfdrift: drift report"


class GithubReporterError(RuntimeError):
    """Raised when the GitHub issue could not be found, created, or updated."""


def _request(method: str, url: str, token: str, body: dict[str, Any] | None = None) -> Any:
    data = json.dumps(body).encode() if body is not None else None
    request = urllib.request.Request(
        url,
        data=data,
        method=method,
        headers={
            "Authorization": f"Bearer {token}",
            "Accept": "application/vnd.github+json",
            "Content-Type": "application/json",
        },
    )
    try:
        with urllib.request.urlopen(request) as response:
            return json.loads(response.read().decode())
    except urllib.error.HTTPError as exc:
        detail = exc.read().decode(errors="replace")
        raise GithubReporterError(f"GitHub API {method} {url} failed: {exc.code} {detail}") from exc
    except urllib.error.URLError as exc:
        raise GithubReporterError(f"GitHub API {method} {url} failed: {exc.reason}") from exc


def _find_existing_issue(repo: str, token: str, label: str) -> dict[str, Any] | None:
    query = urllib.parse.urlencode({"state": "open", "labels": label, "per_page": "1"})
    issues = _request("GET", f"{API_ROOT}/repos/{repo}/issues?{query}", token)
    return issues[0] if issues else None


def upsert_drift_issue(
    repo: str,
    drifts: list[Drift],
    *,
    token: str,
    label: str = DEFAULT_LABEL,
    title: str = DEFAULT_TITLE,
) -> dict[str, Any]:
    """Create or update the drift-report issue in ``repo`` (``"owner/repo"``).

    Returns the GitHub issue resource as returned by the API, with an
    added ``"tfdrift_action"`` key of ``"created"`` or ``"updated"``.
    """
    if not repo or "/" not in repo:
        raise GithubReporterError(f"repo must be in 'owner/repo' form, got {repo!r}")

    body = format_markdown(drifts)
    existing = _find_existing_issue(repo, token, label)

    if existing is None:
        issue = _request(
            "POST",
            f"{API_ROOT}/repos/{repo}/issues",
            token,
            {"title": title, "body": body, "labels": [label]},
        )
        issue["tfdrift_action"] = "created"
        return issue

    issue = _request(
        "PATCH",
        f"{API_ROOT}/repos/{repo}/issues/{existing['number']}",
        token,
        {"body": body, "state": "open"},
    )
    issue["tfdrift_action"] = "updated"
    return issue
