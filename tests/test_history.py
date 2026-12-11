import json

import pytest

from tfdrift import history
from tfdrift.models import Drift, DriftType, RiskLevel


def _drift(
    *,
    resource_id: str = "sg-1",
    field_name: str = "ingress",
    terraform_value: object = "old",
    live_value: object = "new",
    risk: RiskLevel = RiskLevel.HIGH,
) -> Drift:
    return Drift(
        resource_type="aws_security_group",
        resource_id=resource_id,
        drift_type=DriftType.MODIFIED,
        risk=risk,
        message=f"aws_security_group.web ({resource_id}): '{field_name}' differs",
        address="aws_security_group.web",
        field_name=field_name,
        terraform_value=terraform_value,
        live_value=live_value,
    )


# --- fingerprint -------------------------------------------------------------


def test_fingerprint_is_deterministic_for_identical_findings():
    assert history.fingerprint(_drift()) == history.fingerprint(_drift())


def test_fingerprint_differs_when_field_differs():
    a = history.fingerprint(_drift(field_name="ingress"))
    b = history.fingerprint(_drift(field_name="egress"))
    assert a != b


def test_fingerprint_differs_when_resource_id_differs():
    a = history.fingerprint(_drift(resource_id="sg-1"))
    b = history.fingerprint(_drift(resource_id="sg-2"))
    assert a != b


def test_fingerprint_differs_when_value_changes():
    """A finding whose value changes again after being reported must be
    treated as new -- the fingerprint has to depend on the current values,
    not just resource+field identity."""
    a = history.fingerprint(_drift(live_value="new"))
    b = history.fingerprint(_drift(live_value="newer"))
    assert a != b


def test_fingerprint_ignores_risk_and_message():
    """Risk/message are derived, display-only fields -- changing them
    without the underlying values changing should not mint a new
    fingerprint."""
    a = _drift(risk=RiskLevel.HIGH)
    b = _drift(risk=RiskLevel.LOW)
    assert history.fingerprint(a) == history.fingerprint(b)


# --- load_history -------------------------------------------------------------


def test_load_history_returns_empty_dict_when_file_does_not_exist(tmp_path):
    assert history.load_history(tmp_path / "does-not-exist.json") == {}


def test_load_history_reads_back_saved_fingerprints(tmp_path):
    path = tmp_path / "history.json"
    drifts = [_drift()]
    history.save_history(path, drifts, {})

    loaded = history.load_history(path)

    assert set(loaded.keys()) == {history.fingerprint(drifts[0])}


def test_load_history_raises_on_invalid_json(tmp_path):
    path = tmp_path / "history.json"
    path.write_text("{not valid json")

    with pytest.raises(history.HistoryError):
        history.load_history(path)


def test_load_history_raises_when_fingerprints_field_is_not_a_dict(tmp_path):
    path = tmp_path / "history.json"
    path.write_text(json.dumps({"fingerprints": ["not", "a", "dict"]}))

    with pytest.raises(history.HistoryError):
        history.load_history(path)


def test_load_history_tolerates_missing_fingerprints_key(tmp_path):
    path = tmp_path / "history.json"
    path.write_text(json.dumps({}))

    assert history.load_history(path) == {}


# --- filter_new -------------------------------------------------------------


def test_filter_new_returns_everything_when_history_is_empty():
    drifts = [_drift(resource_id="sg-1"), _drift(resource_id="sg-2")]
    assert history.filter_new(drifts, {}) == drifts


def test_filter_new_drops_findings_already_in_history():
    drifts = [_drift(resource_id="sg-1"), _drift(resource_id="sg-2")]
    seen = {history.fingerprint(drifts[0]): "2024-01-01T00:00:00+00:00"}

    result = history.filter_new(drifts, seen)

    assert result == [drifts[1]]


def test_filter_new_treats_changed_value_as_new():
    original = _drift(live_value="public-read")
    seen = {history.fingerprint(original): "2024-01-01T00:00:00+00:00"}
    changed = _drift(live_value="authenticated-read")

    assert history.filter_new([changed], seen) == [changed]


def test_filter_new_returns_empty_list_when_no_drift():
    assert history.filter_new([], {"anything": "2024-01-01T00:00:00+00:00"}) == []


# --- save_history -------------------------------------------------------------


def test_save_history_writes_file_with_current_fingerprints(tmp_path):
    path = tmp_path / "history.json"
    drifts = [_drift(resource_id="sg-1"), _drift(resource_id="sg-2")]

    history.save_history(path, drifts, {})

    raw = json.loads(path.read_text())
    assert set(raw["fingerprints"].keys()) == {history.fingerprint(d) for d in drifts}


def test_save_history_drops_resolved_findings(tmp_path):
    """A finding no longer present in the current drift set must be
    dropped from history, so if it reappears later it's treated as new
    rather than permanently suppressed."""
    path = tmp_path / "history.json"
    resolved = _drift(resource_id="sg-1")
    still_present = _drift(resource_id="sg-2")
    seen = history.load_history(path)
    history.save_history(path, [resolved, still_present], seen)

    seen = history.load_history(path)
    history.save_history(path, [still_present], seen)

    raw = json.loads(path.read_text())
    assert set(raw["fingerprints"].keys()) == {history.fingerprint(still_present)}


def test_save_history_preserves_first_seen_timestamp_across_runs(tmp_path):
    path = tmp_path / "history.json"
    drift = _drift()

    seen = history.load_history(path)
    history.save_history(path, [drift], seen)
    first_seen = json.loads(path.read_text())["fingerprints"][history.fingerprint(drift)]

    seen = history.load_history(path)
    history.save_history(path, [drift], seen)
    second_run_seen = json.loads(path.read_text())["fingerprints"][history.fingerprint(drift)]

    assert first_seen == second_run_seen


def test_save_history_assigns_a_new_timestamp_to_new_findings(tmp_path):
    path = tmp_path / "history.json"
    history.save_history(path, [_drift(resource_id="sg-1")], {})

    raw = json.loads(path.read_text())
    timestamp = raw["fingerprints"][history.fingerprint(_drift(resource_id="sg-1"))]

    # Must be a real, parseable ISO-8601 timestamp, not a placeholder.
    from datetime import datetime

    datetime.fromisoformat(timestamp)


def test_save_history_with_no_drift_writes_empty_fingerprints(tmp_path):
    path = tmp_path / "history.json"
    history.save_history(path, [_drift()], {})

    history.save_history(path, [], history.load_history(path))

    raw = json.loads(path.read_text())
    assert raw["fingerprints"] == {}


def test_save_history_creates_parent_directories_that_do_not_exist_yet(tmp_path):
    """The scheduled-workflow template (.github/workflows/drift-schedule.yml)
    points --history-file at '.tfdrift/history.json', and documents
    '.tfdrift/ is git-ignored by default' -- meaning on a fresh checkout
    that directory does not exist yet. README.md and PROGRESS.md both
    promise the history file 'is created if it doesn't exist' on first use,
    so saving history must not depend on its parent directory already
    being present.
    """
    path = tmp_path / ".tfdrift" / "history.json"

    history.save_history(path, [_drift()], {})

    assert path.exists()
