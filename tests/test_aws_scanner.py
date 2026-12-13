"""Tests for tfdrift.aws_scanner.

None of these tests talk to real AWS. Each AWS client is faked by hand to
mimic the real boto3 response shapes the real services return (paginators
that yield page dicts, 'not configured' errors raised as ClientError, tag
lists shaped as [{"Key": ..., "Value": ...}, ...]), since aws_scanner.py is
explicitly designed to accept any object exposing a boto3-compatible
'.client(service_name)' so it can be unit tested this way.
"""

from __future__ import annotations

import pytest

from tfdrift import aws_scanner
from tfdrift.aws_scanner import AwsScannerError, scan


class FakeClientError(Exception):
    """Stand-in for botocore.exceptions.ClientError, used via monkeypatched aws_scanner.ClientError."""


@pytest.fixture(autouse=True)
def fake_client_error(monkeypatch):
    # Bind aws_scanner's except clauses to our fake error type so these tests
    # never require botocore to be installed or behave correctly either way.
    monkeypatch.setattr(aws_scanner, "ClientError", FakeClientError)
    return FakeClientError


class FakePaginator:
    def __init__(self, pages, calls):
        self._pages = pages
        self._calls = calls

    def paginate(self, **kwargs):
        self._calls.append(kwargs)
        return iter(self._pages)


class FakeEc2Client:
    def __init__(self, sg_pages=None, instance_pages=None):
        self.sg_pages = sg_pages or []
        self.instance_pages = instance_pages or []
        self.paginate_calls: dict[str, list] = {"describe_security_groups": [], "describe_instances": []}

    def get_paginator(self, op_name):
        if op_name == "describe_security_groups":
            return FakePaginator(self.sg_pages, self.paginate_calls["describe_security_groups"])
        if op_name == "describe_instances":
            return FakePaginator(self.instance_pages, self.paginate_calls["describe_instances"])
        raise AssertionError(f"unexpected paginator requested: {op_name}")


class FakeS3Client:
    def __init__(self, buckets, acl_by_name, policy_by_name, versioning_by_name, tags_by_name):
        self.buckets = buckets
        self.acl_by_name = acl_by_name
        self.policy_by_name = policy_by_name
        self.versioning_by_name = versioning_by_name
        self.tags_by_name = tags_by_name

    def list_buckets(self):
        return {"Buckets": [{"Name": name} for name in self.buckets]}

    def get_bucket_acl(self, Bucket):
        return self.acl_by_name[Bucket]

    def get_bucket_policy(self, Bucket):
        policy = self.policy_by_name.get(Bucket)
        if policy is None:
            raise FakeClientError("NoSuchBucketPolicy")
        return {"Policy": policy}

    def get_bucket_versioning(self, Bucket):
        return self.versioning_by_name.get(Bucket, {})

    def get_bucket_tagging(self, Bucket):
        tags = self.tags_by_name.get(Bucket)
        if tags is None:
            raise FakeClientError("NoSuchTagSet")
        return {"TagSet": tags}


class FakeIamClient:
    def __init__(self, role_pages, attached_by_role, inline_names_by_role, inline_docs_by_role, tags_by_role):
        self.role_pages = role_pages
        self.attached_by_role = attached_by_role
        self.inline_names_by_role = inline_names_by_role
        self.inline_docs_by_role = inline_docs_by_role
        self.tags_by_role = tags_by_role

    def get_paginator(self, op_name):
        assert op_name == "list_roles"
        return FakePaginator(self.role_pages, [])

    def list_attached_role_policies(self, RoleName):
        return {"AttachedPolicies": self.attached_by_role.get(RoleName, [])}

    def list_role_policies(self, RoleName):
        return {"PolicyNames": self.inline_names_by_role.get(RoleName, [])}

    def get_role_policy(self, RoleName, PolicyName):
        return {"PolicyDocument": self.inline_docs_by_role[(RoleName, PolicyName)]}

    def list_role_tags(self, RoleName):
        return {"Tags": self.tags_by_role.get(RoleName, [])}


class FakeRdsClient:
    def __init__(self, db_pages):
        self.db_pages = db_pages

    def get_paginator(self, op_name):
        assert op_name == "describe_db_instances"
        return FakePaginator(self.db_pages, [])


class FakeSession:
    def __init__(self, clients):
        self._clients = clients
        self.requested_services: list[str] = []

    def client(self, service_name):
        self.requested_services.append(service_name)
        return self._clients[service_name]


# --- scan_security_groups -------------------------------------------------


def test_scan_security_groups_normalizes_rules_and_tags():
    ec2 = FakeEc2Client(
        sg_pages=[
            {
                "SecurityGroups": [
                    {
                        "GroupId": "sg-1",
                        "Description": "web sg",
                        "IpPermissions": [
                            {
                                "IpProtocol": "tcp",
                                "FromPort": 443,
                                "ToPort": 443,
                                "IpRanges": [{"CidrIp": "0.0.0.0/0"}],
                            },
                            {
                                "IpProtocol": "tcp",
                                "FromPort": 80,
                                "ToPort": 80,
                                "IpRanges": [{"CidrIp": "10.0.0.0/8"}, {"CidrIp": "0.0.0.0/0"}],
                            },
                        ],
                        "IpPermissionsEgress": [
                            {"IpProtocol": "-1", "FromPort": None, "ToPort": None, "IpRanges": [{"CidrIp": "0.0.0.0/0"}]}
                        ],
                        "Tags": [{"Key": "Environment", "Value": "prod"}],
                    }
                ]
            }
        ]
    )
    resources = aws_scanner.scan_security_groups(FakeSession({"ec2": ec2}))

    assert len(resources) == 1
    sg = resources[0]
    assert sg["resource_type"] == "aws_security_group"
    assert sg["id"] == "sg-1"
    assert sg["attributes"]["description"] == "web sg"
    # sorted by (protocol, from_port, to_port): the port-80 rule must come
    # before the port-443 rule even though the API returned them in the
    # opposite order, and CIDRs within a rule must be sorted too.
    assert sg["attributes"]["ingress"] == [
        {"protocol": "tcp", "from_port": 80, "to_port": 80, "cidr_blocks": ["0.0.0.0/0", "10.0.0.0/8"]},
        {"protocol": "tcp", "from_port": 443, "to_port": 443, "cidr_blocks": ["0.0.0.0/0"]},
    ]
    # from_port/to_port are passed through as-is (None here), only the sort
    # key substitutes 0 for None so "any port" rules sort first.
    assert sg["attributes"]["egress"] == [
        {"protocol": "-1", "from_port": None, "to_port": None, "cidr_blocks": ["0.0.0.0/0"]}
    ]
    assert sg["attributes"]["tags"] == {"Environment": "prod"}


def test_scan_security_groups_handles_multiple_pages_and_missing_fields():
    ec2 = FakeEc2Client(
        sg_pages=[
            {"SecurityGroups": [{"GroupId": "sg-1"}]},
            {"SecurityGroups": [{"GroupId": "sg-2"}]},
        ]
    )
    resources = aws_scanner.scan_security_groups(FakeSession({"ec2": ec2}))

    assert [r["id"] for r in resources] == ["sg-1", "sg-2"]
    assert resources[0]["attributes"]["description"] == ""
    assert resources[0]["attributes"]["ingress"] == []
    assert resources[0]["attributes"]["tags"] == {}


# --- scan_s3_buckets -------------------------------------------------------


def test_scan_s3_buckets_normal_bucket_with_policy_and_tags():
    s3 = FakeS3Client(
        buckets=["acme-prod-data-bucket"],
        acl_by_name={
            "acme-prod-data-bucket": {
                "Grants": [
                    {"Grantee": {"ID": "owner123"}, "Permission": "FULL_CONTROL"},
                    {"Grantee": {"URI": "http://acs.amazonaws.com/groups/global/AllUsers"}, "Permission": "READ"},
                ]
            }
        },
        policy_by_name={"acme-prod-data-bucket": '{"Statement": []}'},
        versioning_by_name={"acme-prod-data-bucket": {"Status": "Enabled"}},
        tags_by_name={"acme-prod-data-bucket": [{"Key": "Environment", "Value": "production"}]},
    )
    resources = aws_scanner.scan_s3_buckets(FakeSession({"s3": s3}))

    assert len(resources) == 1
    bucket = resources[0]
    assert bucket["resource_type"] == "aws_s3_bucket"
    assert bucket["id"] == "acme-prod-data-bucket"
    assert bucket["attributes"]["policy"] == '{"Statement": []}'
    assert bucket["attributes"]["versioning"] == "Enabled"
    assert bucket["attributes"]["tags"] == {"Environment": "production"}
    # ACL entries normalized to "<grantee>:<permission>" and sorted
    assert bucket["attributes"]["acl"] == [
        "http://acs.amazonaws.com/groups/global/AllUsers:READ",
        "owner123:FULL_CONTROL",
    ]


def test_scan_s3_buckets_treats_missing_policy_and_tags_as_absent_not_an_error():
    s3 = FakeS3Client(
        buckets=["no-extras-bucket"],
        acl_by_name={"no-extras-bucket": {"Grants": []}},
        policy_by_name={},  # no policy configured -> ClientError from get_bucket_policy
        versioning_by_name={},  # no Status key -> defaults to Disabled
        tags_by_name={},  # no tag set configured -> ClientError from get_bucket_tagging
    )
    resources = aws_scanner.scan_s3_buckets(FakeSession({"s3": s3}))

    bucket = resources[0]
    assert bucket["attributes"]["policy"] is None
    assert bucket["attributes"]["versioning"] == "Disabled"
    assert bucket["attributes"]["tags"] == {}


# --- scan_iam_roles ---------------------------------------------------------


def test_scan_iam_roles_collects_policies_and_tags():
    iam = FakeIamClient(
        role_pages=[
            {
                "Roles": [
                    {
                        "RoleName": "deploy-role",
                        "Arn": "arn:aws:iam::123456789012:role/deploy-role",
                        "Description": "CI deploy role",
                        "AssumeRolePolicyDocument": {"Version": "2012-10-17"},
                    }
                ]
            }
        ],
        attached_by_role={"deploy-role": [{"PolicyArn": "arn:aws:iam::aws:policy/PowerUserAccess"}]},
        inline_names_by_role={"deploy-role": ["deploy-inline"]},
        inline_docs_by_role={("deploy-role", "deploy-inline"): {"Statement": []}},
        tags_by_role={"deploy-role": [{"Key": "Team", "Value": "infra"}]},
    )
    resources = aws_scanner.scan_iam_roles(FakeSession({"iam": iam}))

    assert len(resources) == 1
    role = resources[0]
    assert role["resource_type"] == "aws_iam_role"
    assert role["id"] == "deploy-role"
    assert role["attributes"]["description"] == "CI deploy role"
    assert role["attributes"]["assume_role_policy"] == {"Version": "2012-10-17"}
    assert role["attributes"]["managed_policy_arns"] == ["arn:aws:iam::aws:policy/PowerUserAccess"]
    assert role["attributes"]["inline_policy"] == {"deploy-inline": {"Statement": []}}
    assert role["attributes"]["tags"] == {"Team": "infra"}


def test_scan_iam_roles_with_no_attached_or_inline_policies():
    iam = FakeIamClient(
        role_pages=[{"Roles": [{"RoleName": "empty-role", "Arn": "arn:aws:iam::123:role/empty-role"}]}],
        attached_by_role={},
        inline_names_by_role={},
        inline_docs_by_role={},
        tags_by_role={},
    )
    resources = aws_scanner.scan_iam_roles(FakeSession({"iam": iam}))

    role = resources[0]
    assert role["attributes"]["managed_policy_arns"] == []
    assert role["attributes"]["inline_policy"] == {}
    assert role["attributes"]["tags"] == {}
    assert role["attributes"]["description"] == ""


# --- scan_ec2_instances ------------------------------------------------------


def test_scan_ec2_instances_filters_state_and_normalizes_attributes():
    ec2 = FakeEc2Client(
        instance_pages=[
            {
                "Reservations": [
                    {
                        "Instances": [
                            {
                                "InstanceId": "i-1",
                                "InstanceType": "t3.micro",
                                "ImageId": "ami-123",
                                "SecurityGroups": [{"GroupId": "sg-2"}, {"GroupId": "sg-1"}],
                                "Tags": [{"Key": "Name", "Value": "web-1"}],
                            }
                        ]
                    },
                    {"Instances": [{"InstanceId": "i-2", "InstanceType": "t3.small"}]},
                ]
            }
        ]
    )
    resources = aws_scanner.scan_ec2_instances(FakeSession({"ec2": ec2}))

    assert {r["id"] for r in resources} == {"i-1", "i-2"}
    i1 = next(r for r in resources if r["id"] == "i-1")
    assert i1["attributes"]["instance_type"] == "t3.micro"
    assert i1["attributes"]["ami"] == "ami-123"
    assert i1["attributes"]["vpc_security_group_ids"] == ["sg-1", "sg-2"]
    assert i1["attributes"]["tags"] == {"Name": "web-1"}

    # describe_instances must be filtered to exclude terminated instances
    calls = ec2.paginate_calls["describe_instances"]
    assert len(calls) == 1
    (filters_kwargs,) = calls
    filters = {f["Name"]: f["Values"] for f in filters_kwargs["Filters"]}
    assert filters["instance-state-name"] == ["pending", "running", "stopping", "stopped"]
    assert "terminated" not in filters["instance-state-name"]


# --- scan_rds_instances -------------------------------------------------------


def test_scan_rds_instances_normalizes_attributes():
    rds = FakeRdsClient(
        db_pages=[
            {
                "DBInstances": [
                    {
                        "DBInstanceIdentifier": "prod-db",
                        "DBInstanceArn": "arn:aws:rds:us-east-1:123:db:prod-db",
                        "DBInstanceClass": "db.t3.medium",
                        "PubliclyAccessible": False,
                        "BackupRetentionPeriod": 7,
                        "TagList": [{"Key": "Environment", "Value": "production"}],
                    }
                ]
            }
        ]
    )
    resources = aws_scanner.scan_rds_instances(FakeSession({"rds": rds}))

    assert len(resources) == 1
    db = resources[0]
    assert db["resource_type"] == "aws_db_instance"
    assert db["id"] == "prod-db"
    assert db["attributes"] == {
        "instance_class": "db.t3.medium",
        "publicly_accessible": False,
        "backup_retention_period": 7,
        "tags": {"Environment": "production"},
    }


# --- scanned ids must match Terraform state ids (issue #4) ------------------


def test_scanned_iam_role_and_rds_instance_ids_match_terraform_state_and_cause_no_drift(examples_dir):
    """A scanned IAM role/RDS instance that otherwise matches
    examples/terraform.tfstate exactly must produce zero drift findings for
    that resource, not a spurious MISSING+UNMANAGED pair.

    Terraform state stores the role name / DB instance identifier as 'id'
    for these two resource types (see examples/terraform.tfstate), not the
    ARN, so the scanner's live id must match that rather than the ARN.

    The assume-role-policy attribute is passed through pre-formatted as the
    same JSON string stored in terraform.tfstate, since the real dict-vs-
    JSON-string shape mismatch for that field is unrelated to issue #4 and
    would otherwise mask the id-matching bug under test with an unrelated
    MODIFIED drift.
    """

    from tfdrift.differ import compute_drift
    from tfdrift.live import parse_live
    from tfdrift.state_parser import parse_state_file

    iam = FakeIamClient(
        role_pages=[
            {
                "Roles": [
                    {
                        "RoleName": "deploy-role",
                        "Arn": "arn:aws:iam::123456789012:role/deploy-role",
                        "AssumeRolePolicyDocument": (
                            '{"Version":"2012-10-17","Statement":[{"Effect":"Allow",'
                            '"Principal":{"Service":"ec2.amazonaws.com"},"Action":"sts:AssumeRole"}]}'
                        ),
                    }
                ]
            }
        ],
        attached_by_role={"deploy-role": [{"PolicyArn": "arn:aws:iam::aws:policy/AmazonS3ReadOnlyAccess"}]},
        inline_names_by_role={"deploy-role": []},
        inline_docs_by_role={},
        tags_by_role={"deploy-role": [{"Key": "Environment", "Value": "production"}]},
    )
    rds = FakeRdsClient(
        db_pages=[
            {
                "DBInstances": [
                    {
                        "DBInstanceIdentifier": "acme-prod-db",
                        "DBInstanceArn": "arn:aws:rds:us-east-1:123456789012:db:acme-prod-db",
                        "DBInstanceClass": "db.t3.medium",
                        "PubliclyAccessible": False,
                        "BackupRetentionPeriod": 7,
                        "TagList": [{"Key": "Environment", "Value": "production"}],
                    }
                ]
            }
        ]
    )
    session = FakeSession({"iam": iam, "rds": rds})

    scanned = aws_scanner.scan_iam_roles(session) + aws_scanner.scan_rds_instances(session)
    live_resources = parse_live({"resources": scanned})

    tf_resources = [
        r
        for r in parse_state_file(examples_dir / "terraform.tfstate")
        if r.resource_type in ("aws_iam_role", "aws_db_instance")
    ]

    drifts = compute_drift(tf_resources, live_resources)

    assert drifts == []


# --- scan() orchestration -----------------------------------------------------


def _all_fake_clients():
    return {
        "ec2": FakeEc2Client(
            sg_pages=[{"SecurityGroups": [{"GroupId": "sg-1"}]}],
            instance_pages=[{"Reservations": [{"Instances": [{"InstanceId": "i-1"}]}]}],
        ),
        "s3": FakeS3Client(
            buckets=["bucket-1"],
            acl_by_name={"bucket-1": {"Grants": []}},
            policy_by_name={},
            versioning_by_name={},
            tags_by_name={},
        ),
        "iam": FakeIamClient(
            role_pages=[{"Roles": [{"RoleName": "r1", "Arn": "arn:aws:iam::123:role/r1"}]}],
            attached_by_role={},
            inline_names_by_role={},
            inline_docs_by_role={},
            tags_by_role={},
        ),
        "rds": FakeRdsClient(
            db_pages=[{"DBInstances": [{"DBInstanceIdentifier": "db1", "DBInstanceArn": "arn:db1"}]}]
        ),
    }


def test_scan_with_no_resource_types_scans_everything():
    session = FakeSession(_all_fake_clients())
    result = scan(session=session)

    assert set(session.requested_services) == {"ec2", "s3", "iam", "rds"}
    resource_types = {r["resource_type"] for r in result["resources"]}
    assert resource_types == {"aws_security_group", "aws_instance", "aws_s3_bucket", "aws_iam_role", "aws_db_instance"}


def test_scan_with_resource_types_only_scans_requested_types():
    session = FakeSession(_all_fake_clients())
    result = scan(resource_types=["aws_s3_bucket"], session=session)

    assert session.requested_services == ["s3"]
    assert [r["resource_type"] for r in result["resources"]] == ["aws_s3_bucket"]


def test_scan_rejects_unknown_resource_type():
    session = FakeSession(_all_fake_clients())
    with pytest.raises(AwsScannerError, match="Unknown resource type"):
        scan(resource_types=["aws_lambda_function"], session=session)
    # must not have touched any client before validating resource types
    assert session.requested_services == []


def test_scan_wraps_unexpected_scanner_exceptions_in_aws_scanner_error():
    class ExplodingEc2Client:
        def get_paginator(self, op_name):
            raise RuntimeError("network unreachable")

    session = FakeSession({"ec2": ExplodingEc2Client()})
    with pytest.raises(AwsScannerError, match=r"Failed to scan aws_security_group.*network unreachable"):
        scan(resource_types=["aws_security_group"], session=session)


def test_scan_does_not_double_wrap_aws_scanner_error_raised_by_a_scanner(monkeypatch):
    def exploding_scanner(_session):
        raise AwsScannerError("boto3 is required for 'tfdrift scan'. Install it with: pip install 'tfdrift[aws]'")

    monkeypatch.setitem(aws_scanner.SCANNERS, "aws_s3_bucket", exploding_scanner)
    session = FakeSession({})

    with pytest.raises(AwsScannerError, match=r"^boto3 is required"):
        scan(resource_types=["aws_s3_bucket"], session=session)


# --- boto3-not-installed / new_session -----------------------------------------


def test_require_boto3_raises_with_install_hint_when_boto3_missing(monkeypatch):
    monkeypatch.setattr(aws_scanner, "boto3", None)
    with pytest.raises(AwsScannerError, match="pip install 'tfdrift\\[aws\\]'"):
        aws_scanner.new_session()


def test_scan_without_a_session_raises_clear_error_when_boto3_missing(monkeypatch):
    monkeypatch.setattr(aws_scanner, "boto3", None)
    with pytest.raises(AwsScannerError, match="boto3 is required"):
        scan()


def test_new_session_passes_region_and_profile_through_to_boto3_session(monkeypatch):
    captured = {}

    class FakeBoto3Session:
        def __init__(self, region_name=None, profile_name=None):
            captured["region_name"] = region_name
            captured["profile_name"] = profile_name

    class FakeBoto3Module:
        Session = FakeBoto3Session

    monkeypatch.setattr(aws_scanner, "boto3", FakeBoto3Module)

    session = aws_scanner.new_session(region="us-west-2", profile="prod")

    assert isinstance(session, FakeBoto3Session)
    assert captured == {"region_name": "us-west-2", "profile_name": "prod"}
