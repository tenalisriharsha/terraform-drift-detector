"""Parse a Terraform state file (state format version 4) into normalized Resources."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from .models import Resource

SUPPORTED_STATE_VERSION = 4

# Terraform instance attributes that are internal bookkeeping rather than
# resource configuration, and therefore excluded from drift comparisons.
_IGNORED_ATTRIBUTES = {"id", "arn", "timeouts", "tags_all"}


class StateParseError(ValueError):
    """Raised when a file is not a parseable Terraform state file."""


def parse_state_file(path: str | Path) -> list[Resource]:
    """Read a Terraform state JSON file and return its managed resources.

    Only ``mode: "managed"`` resources are returned; data sources are
    skipped since they do not represent infrastructure Terraform owns.
    """

    path = Path(path)
    try:
        raw = json.loads(path.read_text())
    except FileNotFoundError:
        raise StateParseError(f"Terraform state file not found: {path}") from None
    except json.JSONDecodeError as exc:
        raise StateParseError(f"{path} is not valid JSON: {exc}") from exc

    return parse_state(raw)


def parse_state(raw: dict[str, Any]) -> list[Resource]:
    """Parse an already-decoded Terraform state document into Resources."""

    if not isinstance(raw, dict) or "resources" not in raw:
        raise StateParseError("Input does not look like a Terraform state file (missing 'resources' key)")

    version = raw.get("version")
    if version != SUPPORTED_STATE_VERSION:
        raise StateParseError(
            f"Unsupported Terraform state version {version!r}; "
            f"tfdrift only supports version {SUPPORTED_STATE_VERSION}"
        )

    resources: list[Resource] = []
    for res in raw.get("resources", []):
        if res.get("mode") != "managed":
            continue

        resource_type = res.get("type", "")
        name = res.get("name", "")
        module = res.get("module")
        base_address = f"{module}.{resource_type}.{name}" if module else f"{resource_type}.{name}"

        for instance in res.get("instances", []):
            attributes = dict(instance.get("attributes") or {})
            resource_id = attributes.get("id")
            if not resource_id:
                # A resource instance with no id was never created
                # (e.g. plan-only state) and has nothing live to compare.
                continue

            index_key = instance.get("index_key")
            address = base_address if index_key is None else f"{base_address}[{index_key!r}]"

            config_attributes = {
                key: value for key, value in attributes.items() if key not in _IGNORED_ATTRIBUTES
            }

            resources.append(
                Resource(
                    resource_type=resource_type,
                    resource_id=str(resource_id),
                    address=address,
                    attributes=config_attributes,
                )
            )

    return resources
