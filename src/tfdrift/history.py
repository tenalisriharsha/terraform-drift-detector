"""Drift history for deduplicating repeated reports across scheduled runs.

Without history, a scheduled ``tfdrift report`` run would reopen a closed
GitHub issue or re-post to Slack every single run, even when nothing has
changed since the last one. This module fingerprints each ``Drift`` finding
and persists the fingerprints seen on the previous run to a small JSON file,
so the CLI can tell "new or changed since last time" apart from "already
reported, still true."

A fingerprint is derived from everything that defines what the finding
*is* (resource, drift type, field) and what it currently says
(Terraform/live values) -- so a finding that disappears and later
reappears with the same values is treated as new again (it was removed
from history when it stopped showing up), and a finding whose value
changes again after being reported is also treated as new.
"""

from __future__ import annotations

import hashlib
import json
from datetime import datetime, timezone
from pathlib import Path

from .models import Drift


class HistoryError(RuntimeError):
    """Raised when a history file exists but cannot be read as valid tfdrift history."""


def fingerprint(drift: Drift) -> str:
    """A stable identifier for a drift finding, stable across runs and process restarts."""

    payload = {
        "resource_type": drift.resource_type,
        "resource_id": drift.resource_id,
        "drift_type": drift.drift_type.value,
        "field": drift.field_name,
        "terraform_value": drift.terraform_value,
        "live_value": drift.live_value,
    }
    encoded = json.dumps(payload, sort_keys=True, default=str).encode()
    return hashlib.sha256(encoded).hexdigest()


def load_history(path: str | Path) -> dict[str, str]:
    """Load previously-seen fingerprints (fingerprint -> first-seen ISO timestamp).

    Returns {} if the file doesn't exist yet (e.g. the first scheduled run).
    """

    file = Path(path)
    if not file.exists():
        return {}

    try:
        raw = json.loads(file.read_text())
    except json.JSONDecodeError as exc:
        raise HistoryError(f"History file {path} is not valid JSON: {exc}") from exc

    fingerprints = raw.get("fingerprints", {})
    if not isinstance(fingerprints, dict):
        raise HistoryError(f"History file {path} has a malformed 'fingerprints' field")
    return fingerprints


def filter_new(drifts: list[Drift], history: dict[str, str]) -> list[Drift]:
    """Return only the drifts not present in ``history`` -- new or changed since last run."""

    return [d for d in drifts if fingerprint(d) not in history]


def save_history(path: str | Path, drifts: list[Drift], history: dict[str, str]) -> None:
    """Persist the current drift set as the new history baseline.

    Findings no longer present in ``drifts`` (resolved since the last run)
    are dropped, so if the same drift reappears later it is treated as new
    again rather than silently staying suppressed forever.
    """

    now = datetime.now(timezone.utc).isoformat()
    fingerprints = {fingerprint(d): history.get(fingerprint(d), now) for d in drifts}
    file = Path(path)
    file.parent.mkdir(parents=True, exist_ok=True)
    file.write_text(json.dumps({"fingerprints": fingerprints}, indent=2, sort_keys=True) + "\n")
