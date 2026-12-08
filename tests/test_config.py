import json

import pytest

from tfdrift.config import ConfigError, load_risk_overrides
from tfdrift.models import RiskLevel


def test_load_risk_overrides_returns_empty_dict_for_none_path():
    assert load_risk_overrides(None) == {}


def test_load_risk_overrides_against_bundled_example(examples_dir):
    overrides = load_risk_overrides(examples_dir / "risk_overrides.json")
    assert overrides == {"aws_security_group": {"ingress": RiskLevel.MEDIUM}}


def test_load_risk_overrides_file_not_found(tmp_path):
    with pytest.raises(ConfigError, match="not found"):
        load_risk_overrides(tmp_path / "missing.json")


def test_load_risk_overrides_invalid_json(tmp_path):
    bad = tmp_path / "bad.json"
    bad.write_text("{not json")
    with pytest.raises(ConfigError, match="not valid JSON"):
        load_risk_overrides(bad)


def test_load_risk_overrides_rejects_non_object_risk_overrides(tmp_path):
    cfg = tmp_path / "cfg.json"
    cfg.write_text(json.dumps({"risk_overrides": ["not", "an", "object"]}))
    with pytest.raises(ConfigError, match="must be an object mapping resource type"):
        load_risk_overrides(cfg)


def test_load_risk_overrides_rejects_non_object_field_map(tmp_path):
    cfg = tmp_path / "cfg.json"
    cfg.write_text(json.dumps({"risk_overrides": {"aws_security_group": "HIGH"}}))
    with pytest.raises(ConfigError, match="must be an object mapping field to risk level"):
        load_risk_overrides(cfg)


def test_load_risk_overrides_rejects_invalid_risk_level(tmp_path):
    cfg = tmp_path / "cfg.json"
    cfg.write_text(json.dumps({"risk_overrides": {"aws_security_group": {"ingress": "SUPER_HIGH"}}}))
    with pytest.raises(ConfigError, match="Invalid risk level"):
        load_risk_overrides(cfg)


def test_load_risk_overrides_is_case_insensitive_for_risk_level(tmp_path):
    cfg = tmp_path / "cfg.json"
    cfg.write_text(json.dumps({"risk_overrides": {"aws_security_group": {"ingress": "medium"}}}))
    overrides = load_risk_overrides(cfg)
    assert overrides == {"aws_security_group": {"ingress": RiskLevel.MEDIUM}}


def test_load_risk_overrides_defaults_missing_risk_overrides_key_to_empty(tmp_path):
    cfg = tmp_path / "cfg.json"
    cfg.write_text(json.dumps({}))
    assert load_risk_overrides(cfg) == {}


def test_load_risk_overrides_accepts_path_as_string(examples_dir):
    overrides = load_risk_overrides(str(examples_dir / "risk_overrides.json"))
    assert overrides == {"aws_security_group": {"ingress": RiskLevel.MEDIUM}}
