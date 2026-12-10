import urllib.request

import pytest

from tfdrift.models import Drift, DriftType, RiskLevel
from tfdrift.reporters import slack
from tfdrift.reporters.format import format_slack_text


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


def test_post_drift_report_sends_expected_payload_to_webhook_url(http_stub_server):
    base_url, received = http_stub_server([(200, "ok")])
    drifts = _make_drifts()

    slack.post_drift_report(f"{base_url}/services/T000/B000/XXXX", drifts)

    assert len(received) == 1
    request = received[0]
    assert request["method"] == "POST"
    assert request["path"] == "/services/T000/B000/XXXX"
    assert request["headers"]["Content-Type"] == "application/json"
    assert request["body"] == {"text": format_slack_text(drifts)}


def test_post_drift_report_with_no_drift_sends_clean_message(http_stub_server):
    base_url, received = http_stub_server([(200, "ok")])

    slack.post_drift_report(base_url, [])

    assert received[0]["body"] == {
        "text": "No drift detected. Live AWS state matches Terraform state."
    }


def test_post_drift_report_raises_on_http_error_status(http_stub_server):
    base_url, _ = http_stub_server([(500, {"error": "internal_error"})])

    with pytest.raises(slack.SlackReporterError, match="500"):
        slack.post_drift_report(base_url, _make_drifts())


def test_post_drift_report_raises_on_invalid_webhook_status(http_stub_server):
    base_url, _ = http_stub_server([(404, "no_service")])

    with pytest.raises(slack.SlackReporterError, match="404"):
        slack.post_drift_report(base_url, _make_drifts())


def test_post_drift_report_raises_when_server_unreachable():
    # Nothing is listening on this port; connecting must fail immediately
    # rather than hanging, and the failure must surface as our own error type.
    with pytest.raises(slack.SlackReporterError):
        slack.post_drift_report("http://127.0.0.1:1", _make_drifts())


def test_post_drift_report_raises_when_response_status_is_non_error_redirect(monkeypatch):
    """Defensive branch: a 2xx/3xx response urllib itself doesn't turn into
    an HTTPError (unlike 4xx/5xx) but that is still >= 300 must still be
    reported as a failure, per the explicit status check in post_drift_report."""

    class _FakeResponse:
        status = 304

        def __enter__(self):
            return self

        def __exit__(self, *exc_info):
            return False

    monkeypatch.setattr(urllib.request, "urlopen", lambda request: _FakeResponse())

    with pytest.raises(slack.SlackReporterError, match="304"):
        slack.post_drift_report("http://example.invalid/webhook", _make_drifts())
