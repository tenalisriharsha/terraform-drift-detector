"""Optional user configuration: risk-level overrides for specific resource/field pairs.

A config file lets a user tune classification without editing
``tfdrift.risk`` (for example, a team that tags everything by hand might
want ``tags`` changes on ``aws_security_group`` to stay LOW while they'd
otherwise default higher). The file is plain JSON::

    {
      "risk_overrides": {
        "aws_security_group": {"description": "MEDIUM"}
      }
    }
"""

from __future__ import annotations

import json
from pathlib import Path

from .models import RiskLevel

RiskOverrides = dict[str, dict[str, RiskLevel]]


class ConfigError(ValueError):
    """Raised when a config file is malformed."""


def load_risk_overrides(path: str | Path | None) -> RiskOverrides:
    """Load risk overrides from a JSON config file, or return {} if path is None."""

    if path is None:
        return {}

    path = Path(path)
    try:
        raw = json.loads(path.read_text())
    except FileNotFoundError:
        raise ConfigError(f"Config file not found: {path}") from None
    except json.JSONDecodeError as exc:
        raise ConfigError(f"{path} is not valid JSON: {exc}") from exc

    overrides_raw = raw.get("risk_overrides", {})
    if not isinstance(overrides_raw, dict):
        raise ConfigError("'risk_overrides' must be an object mapping resource type to field risks")

    overrides: RiskOverrides = {}
    for resource_type, fields in overrides_raw.items():
        if not isinstance(fields, dict):
            raise ConfigError(f"'risk_overrides.{resource_type}' must be an object mapping field to risk level")
        parsed_fields: dict[str, RiskLevel] = {}
        for field_name, level in fields.items():
            try:
                parsed_fields[field_name] = RiskLevel(str(level).upper())
            except ValueError:
                raise ConfigError(
                    f"Invalid risk level {level!r} for '{resource_type}.{field_name}'; "
                    f"expected one of {[r.value for r in RiskLevel]}"
                ) from None
        overrides[resource_type] = parsed_fields

    return overrides
