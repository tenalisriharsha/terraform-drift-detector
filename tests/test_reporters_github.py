import pytest

from tfdrift.models import Drift, DriftType, RiskLevel
from tfdrift.reporters import github


def _make_drifts() -> list[Drift]:
    return [
        Drift(
            resource_type="aws_security_group",
            resource_id="sg-1",
            drift_type=DriftType.MODIFIED,
            risk=RiskLevel.HIGH,
            message="aws_security_group.web (sg-1): 'ingress' differs",
            address="aws_security_group.web",
            field_name="ingress",
        )
    ]


def test_upsert_creates_issue_when_none_exists(monkeypatch, http_stub_server):
    base_url, received = http_stub_server(
        [
            (200, []),
            (201, {"number": 42, "html_url": "https://github.com/owner/repo/issues/42"}),
        ]
    )
    monkeypatch.setattr(github, "API_ROOT", base_url)

    issue = github.upsert_drift_issue("owner/repo", _make_drifts(), token="tok-123")

    assert issue["tfdrift_action"] == "created"
    assert issue["number"] == 42
    assert len(received) == 2

    get_req, post_req = received
    assert get_req["method"] == "GET"
    assert get_req["path"].startswith("/repos/owner/repo/issues?")
    assert "labels=tfdrift-report" in get_req["path"]
    assert get_req["headers"]["Authorization"] == "Bearer tok-123"
    assert get_req["headers"]["Accept"] == "application/vnd.github+json"

    assert post_req["method"] == "POST"
    assert post_req["path"] == "/repos/owner/repo/issues"
    assert post_req["body"]["title"] == github.DEFAULT_TITLE
    assert post_req["body"]["labels"] == [github.DEFAULT_LABEL]
    assert "ingress" in post_req["body"]["body"]
    assert "**Drift detected: 1 finding(s)**" in post_req["body"]["body"]


def test_upsert_updates_existing_issue_found_by_label_instead_of_creating_duplicate(
    monkeypatch, http_stub_server
):
    base_url, received = http_stub_server(
        [
            (200, [{"number": 7, "html_url": "https://github.com/owner/repo/issues/7"}]),
            (200, {"number": 7, "html_url": "https://github.com/owner/repo/issues/7"}),
        ]
    )
    monkeypatch.setattr(github, "API_ROOT", base_url)

    issue = github.upsert_drift_issue("owner/repo", _make_drifts(), token="tok-123")

    assert issue["tfdrift_action"] == "updated"
    assert issue["number"] == 7
    assert len(received) == 2

    _, patch_req = received
    assert patch_req["method"] == "PATCH"
    assert patch_req["path"] == "/repos/owner/repo/issues/7"
    assert patch_req["body"]["state"] == "open"
    assert "title" not in patch_req["body"]
    assert "ingress" in patch_req["body"]["body"]


def test_upsert_with_no_drift_writes_clean_body(monkeypatch, http_stub_server):
    base_url, received = http_stub_server(
        [
            (200, []),
            (201, {"number": 1, "html_url": "https://github.com/owner/repo/issues/1"}),
        ]
    )
    monkeypatch.setattr(github, "API_ROOT", base_url)

    github.upsert_drift_issue("owner/repo", [], token="tok-123")

    _, post_req = received
    assert post_req["body"]["body"] == "No drift detected. Live AWS state matches Terraform state."


def test_upsert_uses_custom_label_for_lookup_and_creation(monkeypatch, http_stub_server):
    base_url, received = http_stub_server(
        [
            (200, []),
            (201, {"number": 1, "html_url": "https://github.com/owner/repo/issues/1"}),
        ]
    )
    monkeypatch.setattr(github, "API_ROOT", base_url)

    github.upsert_drift_issue("owner/repo", [], token="tok-123", label="infra-drift")

    get_req, post_req = received
    assert "labels=infra-drift" in get_req["path"]
    assert post_req["body"]["labels"] == ["infra-drift"]


def test_upsert_rejects_repo_not_in_owner_slash_repo_form():
    with pytest.raises(github.GithubReporterError, match="owner/repo"):
        github.upsert_drift_issue("not-a-valid-repo", [], token="tok-123")


@pytest.mark.parametrize("bad_repo", ["", "ownerrepo"])
def test_upsert_rejects_other_malformed_repo_strings(bad_repo):
    with pytest.raises(github.GithubReporterError):
        github.upsert_drift_issue(bad_repo, [], token="tok-123")


def test_upsert_raises_reporter_error_on_http_error_response(monkeypatch, http_stub_server):
    base_url, _ = http_stub_server([(404, {"message": "Not Found"})])
    monkeypatch.setattr(github, "API_ROOT", base_url)

    with pytest.raises(github.GithubReporterError, match="404"):
        github.upsert_drift_issue("owner/repo", [], token="tok-123")


def test_upsert_raises_reporter_error_when_server_unreachable(monkeypatch):
    # Nothing is listening on this port; connecting must fail immediately
    # with a connection-refused error rather than hanging.
    monkeypatch.setattr(github, "API_ROOT", "http://127.0.0.1:1")

    with pytest.raises(github.GithubReporterError):
        github.upsert_drift_issue("owner/repo", [], token="tok-123")
