"""Scan live AWS resources into the same snapshot shape ``tfdrift.live`` consumes.

Collects the current state of every resource type tfdrift knows how to
classify (security groups, S3 buckets, IAM roles, EC2 instances, RDS
instances) via boto3 and normalizes each into a
``{"resource_type", "id", "attributes"}`` dict -- the exact shape
``tfdrift.live.parse_live`` already parses, so the diff engine and risk
classifier need no changes to work against real AWS data instead of a
hand-written fixture.

boto3 is an optional dependency (``pip install 'tfdrift[aws]'``); importing
this module without it installed still works, but calling ``scan()`` raises
``AwsScannerError`` with instructions.

Each ``scan_*`` function takes a boto3 ``Session`` (or any object exposing a
compatible ``.client(service_name)``) rather than constructing one itself,
so tests can pass in a mock session without needing boto3 or real AWS
credentials at all.
"""

from __future__ import annotations

from typing import Any, Callable

try:
    import boto3
    from botocore.exceptions import ClientError
except ImportError:  # pragma: no cover - exercised when boto3 is not installed
    boto3 = None
    ClientError = Exception


class AwsScannerError(RuntimeError):
    """Raised when AWS scanning cannot proceed: missing boto3, bad credentials, or an API error."""


def _require_boto3() -> None:
    if boto3 is None:
        raise AwsScannerError(
            "boto3 is required for 'tfdrift scan'. Install it with: pip install 'tfdrift[aws]'"
        )


def _tags_from_list(tags: list[dict[str, str]]) -> dict[str, str]:
    return {t["Key"]: t["Value"] for t in tags if "Key" in t}


def _normalize_sg_rules(rules: list[dict[str, Any]]) -> list[dict[str, Any]]:
    normalized = [
        {
            "protocol": rule.get("IpProtocol"),
            "from_port": rule.get("FromPort"),
            "to_port": rule.get("ToPort"),
            "cidr_blocks": sorted(r["CidrIp"] for r in rule.get("IpRanges", []) if "CidrIp" in r),
        }
        for rule in rules
    ]
    return sorted(normalized, key=lambda r: (str(r["protocol"]), r["from_port"] or 0, r["to_port"] or 0))


def scan_security_groups(session: Any) -> list[dict[str, Any]]:
    """Collect ``aws_security_group`` resources: description, ingress/egress rules, tags."""

    ec2 = session.client("ec2")
    resources: list[dict[str, Any]] = []
    for page in ec2.get_paginator("describe_security_groups").paginate():
        for sg in page.get("SecurityGroups", []):
            resources.append(
                {
                    "resource_type": "aws_security_group",
                    "id": sg["GroupId"],
                    "attributes": {
                        "description": sg.get("Description", ""),
                        "ingress": _normalize_sg_rules(sg.get("IpPermissions", [])),
                        "egress": _normalize_sg_rules(sg.get("IpPermissionsEgress", [])),
                        "tags": _tags_from_list(sg.get("Tags", [])),
                    },
                }
            )
    return resources


def scan_s3_buckets(session: Any) -> list[dict[str, Any]]:
    """Collect ``aws_s3_bucket`` resources: ACL, policy, versioning status, tags.

    A bucket with no policy or no tag set raises a ``ClientError`` from the
    respective "get" call -- that's AWS's normal way of saying "not
    configured", not a failure, so it's treated as an empty/absent value
    rather than propagated.
    """

    s3 = session.client("s3")
    resources: list[dict[str, Any]] = []
    for bucket in s3.list_buckets().get("Buckets", []):
        name = bucket["Name"]
        attributes: dict[str, Any] = {}

        acl = s3.get_bucket_acl(Bucket=name)
        attributes["acl"] = sorted(
            f"{grant.get('Grantee', {}).get('URI', grant.get('Grantee', {}).get('ID', ''))}:{grant.get('Permission')}"
            for grant in acl.get("Grants", [])
        )

        try:
            attributes["policy"] = s3.get_bucket_policy(Bucket=name).get("Policy")
        except ClientError:
            attributes["policy"] = None

        versioning = s3.get_bucket_versioning(Bucket=name)
        attributes["versioning"] = versioning.get("Status", "Disabled")

        try:
            tagging = s3.get_bucket_tagging(Bucket=name)
            attributes["tags"] = _tags_from_list(tagging.get("TagSet", []))
        except ClientError:
            attributes["tags"] = {}

        resources.append({"resource_type": "aws_s3_bucket", "id": name, "attributes": attributes})
    return resources


def scan_iam_roles(session: Any) -> list[dict[str, Any]]:
    """Collect ``aws_iam_role`` resources: assume-role policy, attached/inline policies, tags."""

    iam = session.client("iam")
    resources: list[dict[str, Any]] = []
    for page in iam.get_paginator("list_roles").paginate():
        for role in page.get("Roles", []):
            name = role["RoleName"]
            attached = iam.list_attached_role_policies(RoleName=name).get("AttachedPolicies", [])
            inline_names = iam.list_role_policies(RoleName=name).get("PolicyNames", [])
            inline_policies = {
                policy_name: iam.get_role_policy(RoleName=name, PolicyName=policy_name).get("PolicyDocument")
                for policy_name in inline_names
            }
            tags = iam.list_role_tags(RoleName=name).get("Tags", [])
            resources.append(
                {
                    "resource_type": "aws_iam_role",
                    "id": role["RoleName"],
                    "attributes": {
                        "description": role.get("Description", ""),
                        "assume_role_policy": role.get("AssumeRolePolicyDocument"),
                        "managed_policy_arns": sorted(p["PolicyArn"] for p in attached),
                        "inline_policy": inline_policies,
                        "tags": _tags_from_list(tags),
                    },
                }
            )
    return resources


def scan_ec2_instances(session: Any) -> list[dict[str, Any]]:
    """Collect ``aws_instance`` resources: instance type, AMI, security groups, tags.

    Terminated instances are excluded since Terraform has nothing left to
    compare them against.
    """

    ec2 = session.client("ec2")
    resources: list[dict[str, Any]] = []
    filters = [{"Name": "instance-state-name", "Values": ["pending", "running", "stopping", "stopped"]}]
    for page in ec2.get_paginator("describe_instances").paginate(Filters=filters):
        for reservation in page.get("Reservations", []):
            for instance in reservation.get("Instances", []):
                sg_ids = sorted(g["GroupId"] for g in instance.get("SecurityGroups", []))
                resources.append(
                    {
                        "resource_type": "aws_instance",
                        "id": instance["InstanceId"],
                        "attributes": {
                            "instance_type": instance.get("InstanceType"),
                            "ami": instance.get("ImageId"),
                            "vpc_security_group_ids": sg_ids,
                            "tags": _tags_from_list(instance.get("Tags", [])),
                        },
                    }
                )
    return resources


def scan_rds_instances(session: Any) -> list[dict[str, Any]]:
    """Collect ``aws_db_instance`` resources: instance class, public access, backups, tags."""

    rds = session.client("rds")
    resources: list[dict[str, Any]] = []
    for page in rds.get_paginator("describe_db_instances").paginate():
        for db in page.get("DBInstances", []):
            resources.append(
                {
                    "resource_type": "aws_db_instance",
                    "id": db["DBInstanceIdentifier"],
                    "attributes": {
                        "instance_class": db.get("DBInstanceClass"),
                        "publicly_accessible": db.get("PubliclyAccessible"),
                        "backup_retention_period": db.get("BackupRetentionPeriod"),
                        "tags": _tags_from_list(db.get("TagList", [])),
                    },
                }
            )
    return resources


SCANNERS: dict[str, Callable[[Any], list[dict[str, Any]]]] = {
    "aws_security_group": scan_security_groups,
    "aws_s3_bucket": scan_s3_buckets,
    "aws_iam_role": scan_iam_roles,
    "aws_instance": scan_ec2_instances,
    "aws_db_instance": scan_rds_instances,
}


def new_session(region: str | None = None, profile: str | None = None) -> Any:
    """Build a boto3 Session. Region/profile fall back to the usual boto3/env/config resolution."""

    _require_boto3()
    return boto3.Session(region_name=region, profile_name=profile)


def scan(
    resource_types: list[str] | None = None,
    region: str | None = None,
    profile: str | None = None,
    session: Any = None,
) -> dict[str, Any]:
    """Scan AWS and return a live-snapshot dict, ready for ``json.dump`` or ``tfdrift.live.parse_live``.

    ``resource_types`` limits which scanners run (default: all of them).
    ``session`` lets a caller (e.g. a test) supply its own session instead of
    one built from ``region``/``profile``.
    """

    if session is None:
        session = new_session(region=region, profile=profile)

    types = resource_types or list(SCANNERS)
    unknown = [t for t in types if t not in SCANNERS]
    if unknown:
        raise AwsScannerError(
            f"Unknown resource type(s): {', '.join(unknown)}. Known types: {', '.join(sorted(SCANNERS))}"
        )

    resources: list[dict[str, Any]] = []
    for resource_type in types:
        try:
            resources.extend(SCANNERS[resource_type](session))
        except AwsScannerError:
            raise
        except Exception as exc:  # boto3 ClientError, NoCredentialsError, network errors, ...
            raise AwsScannerError(f"Failed to scan {resource_type}: {exc}") from exc

    return {"resources": resources}
