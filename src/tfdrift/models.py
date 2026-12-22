"""Core data types shared across the Terraform state parser, diff engine, and reporters."""

from __future__ import annotations

from dataclasses import dataclass, field
from enum import Enum
from typing import Any


class RiskLevel(str, Enum):
    """Severity of a single piece of drift, lowest to highest."""

    LOW = "LOW"
    MEDIUM = "MEDIUM"
    HIGH = "HIGH"

    @property
    def rank(self) -> int:
        return {RiskLevel.LOW: 0, RiskLevel.MEDIUM: 1, RiskLevel.HIGH: 2}[self]

    def _coerce(self, other: object) -> "RiskLevel | None":
        if isinstance(other, RiskLevel):
            return other
        if isinstance(other, str):
            try:
                return RiskLevel(other)
            except ValueError:
                return None
        return None

    def __lt__(self, other: object) -> bool:
        coerced = self._coerce(other)
        if coerced is None:
            return NotImplemented
        return self.rank < coerced.rank

    def __le__(self, other: object) -> bool:
        coerced = self._coerce(other)
        if coerced is None:
            return NotImplemented
        return self.rank <= coerced.rank

    def __gt__(self, other: object) -> bool:
        coerced = self._coerce(other)
        if coerced is None:
            return NotImplemented
        return self.rank > coerced.rank

    def __ge__(self, other: object) -> bool:
        coerced = self._coerce(other)
        if coerced is None:
            return NotImplemented
        return self.rank >= coerced.rank


class DriftType(str, Enum):
    """How a resource's live state diverges from Terraform state."""

    MODIFIED = "MODIFIED"
    UNMANAGED = "UNMANAGED"
    MISSING = "MISSING"


@dataclass(frozen=True)
class Resource:
    """A single resource instance, normalized from either Terraform state or a live snapshot.

    ``resource_id`` is the cloud-provider identifier (e.g. an ARN or security
    group id) used to match a Terraform-managed resource to its live
    counterpart. ``address`` is the Terraform resource address
    (``aws_security_group.web``) when known, or empty for live-only resources.
    """

    resource_type: str
    resource_id: str
    address: str = ""
    attributes: dict[str, Any] = field(default_factory=dict)

    def get(self, key: str) -> Any:
        return self.attributes.get(key)


@dataclass(frozen=True)
class Drift:
    """A single detected difference between Terraform state and live AWS state."""

    resource_type: str
    resource_id: str
    drift_type: DriftType
    risk: RiskLevel
    message: str
    address: str = ""
    field_name: str | None = None
    terraform_value: Any = None
    live_value: Any = None

    def to_dict(self) -> dict[str, Any]:
        return {
            "resource_type": self.resource_type,
            "resource_id": self.resource_id,
            "address": self.address,
            "drift_type": self.drift_type.value,
            "risk": self.risk.value,
            "field": self.field_name,
            "terraform_value": self.terraform_value,
            "live_value": self.live_value,
            "message": self.message,
        }
