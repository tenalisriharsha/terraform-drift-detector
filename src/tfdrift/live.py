"""Parse a live AWS resource snapshot into normalized Resources.

The snapshot format is the contract between this module and whatever
produces live resource data. Today that's a hand-written or scripted JSON
file; Phase 2 adds an AWS scanner (``tfdrift scan``) that calls boto3 and
writes this same format, so the diff engine never needs to change.

Format::

    {
      "resources": [
        {"resource_type": "aws_security_group", "id": "sg-0123abc", "attributes": {...}},
        ...
      ]
    }
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from .models import Resource


class LiveSnapshotError(ValueError):
    """Raised when a file is not a parseable live resource snapshot."""


def parse_live_file(path: str | Path) -> list[Resource]:
    path = Path(path)
    try:
        raw = json.loads(path.read_text())
    except FileNotFoundError:
        raise LiveSnapshotError(f"Live snapshot file not found: {path}") from None
    except json.JSONDecodeError as exc:
        raise LiveSnapshotError(f"{path} is not valid JSON: {exc}") from exc

    return parse_live(raw)


def parse_live(raw: dict[str, Any]) -> list[Resource]:
    if not isinstance(raw, dict) or "resources" not in raw:
        raise LiveSnapshotError("Input does not look like a live snapshot (missing 'resources' key)")

    resources: list[Resource] = []
    for entry in raw["resources"]:
        resource_id = entry.get("id")
        resource_type = entry.get("resource_type")
        if not resource_id or not resource_type:
            raise LiveSnapshotError(f"Live resource entry missing 'id' or 'resource_type': {entry!r}")

        resources.append(
            Resource(
                resource_type=resource_type,
                resource_id=str(resource_id),
                attributes=dict(entry.get("attributes") or {}),
            )
        )

    return resources
