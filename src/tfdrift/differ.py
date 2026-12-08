"""Compare Terraform-managed resources against a live AWS snapshot and produce Drift findings."""

from __future__ import annotations

from . import risk as risk_module
from .models import Drift, DriftType, Resource, RiskLevel


def compute_drift(
    tf_resources: list[Resource],
    live_resources: list[Resource],
    risk_overrides: dict[str, dict[str, RiskLevel]] | None = None,
) -> list[Drift]:
    """Diff Terraform state resources against live resources.

    Matching is by ``resource_id`` (the cloud provider identifier), not by
    Terraform address, since a live resource has no address of its own.

    Produces three kinds of drift:

    - MODIFIED: the resource exists in both, but one or more attribute
      values differ.
    - UNMANAGED: the resource exists live but is not in Terraform state.
    - MISSING: the resource is in Terraform state but does not exist live
      (deleted outside Terraform, or state is stale).
    """

    tf_by_id = {r.resource_id: r for r in tf_resources}
    live_by_id = {r.resource_id: r for r in live_resources}

    drifts: list[Drift] = []

    for resource_id, tf_resource in tf_by_id.items():
        live_resource = live_by_id.get(resource_id)
        if live_resource is None:
            risk = risk_module.classify(tf_resource.resource_type, DriftType.MISSING)
            drifts.append(
                Drift(
                    resource_type=tf_resource.resource_type,
                    resource_id=resource_id,
                    address=tf_resource.address,
                    drift_type=DriftType.MISSING,
                    risk=risk,
                    message=(
                        f"{tf_resource.address or tf_resource.resource_type} ({resource_id}) "
                        "is in Terraform state but was not found in AWS"
                    ),
                )
            )
            continue

        drifts.extend(_diff_attributes(tf_resource, live_resource, risk_overrides))

    for resource_id, live_resource in live_by_id.items():
        if resource_id in tf_by_id:
            continue
        risk = risk_module.classify(live_resource.resource_type, DriftType.UNMANAGED)
        drifts.append(
            Drift(
                resource_type=live_resource.resource_type,
                resource_id=resource_id,
                drift_type=DriftType.UNMANAGED,
                risk=risk,
                message=(
                    f"{live_resource.resource_type} ({resource_id}) exists in AWS "
                    "but is not managed by Terraform"
                ),
            )
        )

    return drifts


def _diff_attributes(
    tf_resource: Resource,
    live_resource: Resource,
    risk_overrides: dict[str, dict[str, RiskLevel]] | None,
) -> list[Drift]:
    drifts: list[Drift] = []
    shared_fields = sorted(set(tf_resource.attributes) & set(live_resource.attributes))

    for field_name in shared_fields:
        tf_value = tf_resource.attributes[field_name]
        live_value = live_resource.attributes[field_name]
        if tf_value == live_value:
            continue

        risk = risk_module.classify(
            tf_resource.resource_type, DriftType.MODIFIED, field_name, overrides=risk_overrides
        )
        drifts.append(
            Drift(
                resource_type=tf_resource.resource_type,
                resource_id=tf_resource.resource_id,
                address=tf_resource.address,
                drift_type=DriftType.MODIFIED,
                risk=risk,
                field_name=field_name,
                terraform_value=tf_value,
                live_value=live_value,
                message=(
                    f"{tf_resource.address or tf_resource.resource_type} "
                    f"({tf_resource.resource_id}): '{field_name}' differs "
                    f"(terraform={tf_value!r}, live={live_value!r})"
                ),
            )
        )

    return drifts
