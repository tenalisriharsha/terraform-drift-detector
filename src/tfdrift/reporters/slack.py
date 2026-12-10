"""Post a drift report to a Slack incoming webhook.

Uses ``urllib`` directly (no extra dependency) to ``POST`` a JSON payload
to a Slack "Incoming Webhook" URL, which is the standard way to post into
a channel without a full bot/app integration.
"""

from __future__ import annotations

import json
import urllib.error
import urllib.request

from ..models import Drift
from .format import format_slack_text


class SlackReporterError(RuntimeError):
    """Raised when posting the drift report to Slack failed."""


def post_drift_report(webhook_url: str, drifts: list[Drift]) -> None:
    """POST a formatted drift summary to a Slack incoming webhook URL."""
    payload = json.dumps({"text": format_slack_text(drifts)}).encode()
    request = urllib.request.Request(
        webhook_url,
        data=payload,
        method="POST",
        headers={"Content-Type": "application/json"},
    )
    try:
        with urllib.request.urlopen(request) as response:
            if response.status >= 300:
                raise SlackReporterError(f"Slack webhook returned status {response.status}")
    except urllib.error.HTTPError as exc:
        detail = exc.read().decode(errors="replace")
        raise SlackReporterError(f"Slack webhook failed: {exc.code} {detail}") from exc
    except urllib.error.URLError as exc:
        raise SlackReporterError(f"Slack webhook failed: {exc.reason}") from exc
