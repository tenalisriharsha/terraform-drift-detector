import pytest

from tfdrift import risk
from tfdrift.models import DriftType, RiskLevel


@pytest.mark.parametrize(
    ("resource_type", "field_name", "expected"),
    [
        ("aws_security_group", "ingress", RiskLevel.HIGH),
        ("aws_security_group", "egress", RiskLevel.HIGH),
        ("aws_security_group", "tags", RiskLevel.LOW),
        ("aws_s3_bucket", "acl", RiskLevel.HIGH),
        ("aws_s3_bucket", "policy", RiskLevel.HIGH),
        ("aws_s3_bucket", "versioning", RiskLevel.MEDIUM),
        ("aws_iam_role", "assume_role_policy", RiskLevel.HIGH),
        ("aws_iam_role", "managed_policy_arns", RiskLevel.HIGH),
        ("aws_iam_role", "tags", RiskLevel.LOW),
        ("aws_instance", "vpc_security_group_ids", RiskLevel.HIGH),
        ("aws_instance", "instance_type", RiskLevel.MEDIUM),
        ("aws_instance", "tags", RiskLevel.LOW),
        ("aws_db_instance", "publicly_accessible", RiskLevel.HIGH),
        ("aws_db_instance", "instance_class", RiskLevel.MEDIUM),
        ("aws_db_instance", "tags", RiskLevel.LOW),
    ],
)
def test_classify_modified_uses_built_in_field_tables(resource_type, field_name, expected):
    assert risk.classify(resource_type, DriftType.MODIFIED, field_name) is expected


def test_classify_modified_falls_back_to_default_for_unlisted_field():
    assert risk.classify("aws_security_group", DriftType.MODIFIED, "some_new_field") is risk.DEFAULT_FIELD_RISK


def test_classify_modified_falls_back_to_default_for_unknown_resource_type():
    assert risk.classify("aws_lambda_function", DriftType.MODIFIED, "timeout") is risk.DEFAULT_FIELD_RISK


def test_classify_modified_requires_field_name():
    with pytest.raises(ValueError, match="field_name is required"):
        risk.classify("aws_instance", DriftType.MODIFIED)


@pytest.mark.parametrize(
    ("resource_type", "expected"),
    [
        ("aws_security_group", RiskLevel.HIGH),
        ("aws_iam_role", RiskLevel.HIGH),
        ("aws_s3_bucket", RiskLevel.MEDIUM),
        ("aws_instance", RiskLevel.MEDIUM),
        ("aws_db_instance", RiskLevel.MEDIUM),
    ],
)
def test_classify_unmanaged_uses_built_in_table(resource_type, expected):
    assert risk.classify(resource_type, DriftType.UNMANAGED) is expected


def test_classify_unmanaged_falls_back_to_default_for_unknown_resource_type():
    assert risk.classify("aws_lambda_function", DriftType.UNMANAGED) is risk.DEFAULT_UNMANAGED_RISK


@pytest.mark.parametrize(
    ("resource_type", "expected"),
    [
        ("aws_security_group", RiskLevel.HIGH),
        ("aws_iam_role", RiskLevel.HIGH),
        ("aws_s3_bucket", RiskLevel.HIGH),
        ("aws_instance", RiskLevel.MEDIUM),
        ("aws_db_instance", RiskLevel.HIGH),
    ],
)
def test_classify_missing_uses_built_in_table(resource_type, expected):
    assert risk.classify(resource_type, DriftType.MISSING) is expected


def test_classify_missing_falls_back_to_default_for_unknown_resource_type():
    assert risk.classify("aws_lambda_function", DriftType.MISSING) is risk.DEFAULT_MISSING_RISK


def test_classify_rejects_unknown_drift_type():
    with pytest.raises(ValueError, match="Unknown drift_type"):
        risk.classify("aws_instance", "not-a-real-drift-type")


def test_classify_overrides_take_precedence_over_built_in_table():
    overrides = {"aws_security_group": {"ingress": RiskLevel.LOW}}
    assert risk.classify("aws_security_group", DriftType.MODIFIED, "ingress", overrides=overrides) is RiskLevel.LOW


def test_classify_overrides_do_not_affect_unmanaged_or_missing():
    overrides = {"aws_security_group": {"ingress": RiskLevel.LOW}}
    assert risk.classify("aws_security_group", DriftType.UNMANAGED, overrides=overrides) is RiskLevel.HIGH
    assert risk.classify("aws_security_group", DriftType.MISSING, overrides=overrides) is RiskLevel.HIGH


def test_classify_overrides_only_apply_to_listed_field():
    overrides = {"aws_security_group": {"ingress": RiskLevel.LOW}}
    # 'egress' isn't in the override, so it must still use the built-in table.
    assert risk.classify("aws_security_group", DriftType.MODIFIED, "egress", overrides=overrides) is RiskLevel.HIGH
