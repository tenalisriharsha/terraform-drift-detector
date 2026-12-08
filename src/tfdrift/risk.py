"""Risk classification rules for drift findings.

Risk is decided by two inputs: the Terraform resource type, and either the
specific attribute that changed (for MODIFIED drift) or the kind of drift
itself (for UNMANAGED / MISSING drift, where there is no single changed
field). Callers can supply an ``overrides`` mapping to change the default
classification without touching this module, which is how ``tfdrift.config``
layers user-supplied risk rules on top of the built-in defaults.
"""

from __future__ import annotations

from .models import DriftType, RiskLevel

# Per-field risk for MODIFIED drift, keyed by resource type then attribute
# name. Fields not listed here fall back to DEFAULT_FIELD_RISK.
FIELD_RISK: dict[str, dict[str, RiskLevel]] = {
    "aws_security_group": {
        "ingress": RiskLevel.HIGH,
        "egress": RiskLevel.HIGH,
        "tags": RiskLevel.LOW,
        "description": RiskLevel.LOW,
    },
    "aws_s3_bucket": {
        "acl": RiskLevel.HIGH,
        "policy": RiskLevel.HIGH,
        "versioning": RiskLevel.MEDIUM,
        "tags": RiskLevel.LOW,
    },
    "aws_iam_role": {
        "assume_role_policy": RiskLevel.HIGH,
        "managed_policy_arns": RiskLevel.HIGH,
        "inline_policy": RiskLevel.HIGH,
        "tags": RiskLevel.LOW,
        "description": RiskLevel.LOW,
    },
    "aws_instance": {
        "instance_type": RiskLevel.MEDIUM,
        "ami": RiskLevel.MEDIUM,
        "vpc_security_group_ids": RiskLevel.HIGH,
        "tags": RiskLevel.LOW,
    },
    "aws_db_instance": {
        "instance_class": RiskLevel.MEDIUM,
        "publicly_accessible": RiskLevel.HIGH,
        "backup_retention_period": RiskLevel.MEDIUM,
        "tags": RiskLevel.LOW,
    },
}

DEFAULT_FIELD_RISK = RiskLevel.MEDIUM

# Risk for resources that exist live but are not in Terraform state at all
# (UNMANAGED), or that are in Terraform state but missing live (MISSING),
# keyed by resource type. Unlisted resource types fall back to the
# corresponding DEFAULT_*_RISK.
UNMANAGED_RISK: dict[str, RiskLevel] = {
    "aws_security_group": RiskLevel.HIGH,
    "aws_iam_role": RiskLevel.HIGH,
    "aws_s3_bucket": RiskLevel.MEDIUM,
    "aws_instance": RiskLevel.MEDIUM,
    "aws_db_instance": RiskLevel.MEDIUM,
}
DEFAULT_UNMANAGED_RISK = RiskLevel.MEDIUM

MISSING_RISK: dict[str, RiskLevel] = {
    "aws_security_group": RiskLevel.HIGH,
    "aws_iam_role": RiskLevel.HIGH,
    "aws_s3_bucket": RiskLevel.HIGH,
    "aws_instance": RiskLevel.MEDIUM,
    "aws_db_instance": RiskLevel.HIGH,
}
DEFAULT_MISSING_RISK = RiskLevel.MEDIUM


def classify(
    resource_type: str,
    drift_type: DriftType,
    field_name: str | None = None,
    overrides: dict[str, dict[str, RiskLevel]] | None = None,
) -> RiskLevel:
    """Return the risk level for one piece of drift.

    ``overrides`` has the same shape as ``FIELD_RISK`` and takes precedence
    over the built-in tables for MODIFIED drift; it has no effect on
    UNMANAGED/MISSING classification.
    """

    if drift_type is DriftType.MODIFIED:
        if field_name is None:
            raise ValueError("field_name is required to classify MODIFIED drift")
        if overrides and resource_type in overrides and field_name in overrides[resource_type]:
            return overrides[resource_type][field_name]
        return FIELD_RISK.get(resource_type, {}).get(field_name, DEFAULT_FIELD_RISK)

    if drift_type is DriftType.UNMANAGED:
        return UNMANAGED_RISK.get(resource_type, DEFAULT_UNMANAGED_RISK)

    if drift_type is DriftType.MISSING:
        return MISSING_RISK.get(resource_type, DEFAULT_MISSING_RISK)

    raise ValueError(f"Unknown drift_type: {drift_type!r}")
