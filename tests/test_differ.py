from tfdrift.differ import compute_drift
from tfdrift.models import DriftType, Resource, RiskLevel


def _resource(resource_type, resource_id, address="", **attributes):
    return Resource(resource_type=resource_type, resource_id=resource_id, address=address, attributes=attributes)


def test_no_drift_when_resources_match():
    tf = [_resource("aws_instance", "i-1", "aws_instance.app", instance_type="t3.medium")]
    live = [_resource("aws_instance", "i-1", instance_type="t3.medium")]
    assert compute_drift(tf, live) == []


def test_modified_drift_for_changed_attribute():
    tf = [_resource("aws_instance", "i-1", "aws_instance.app", instance_type="t3.medium", ami="ami-old")]
    live = [_resource("aws_instance", "i-1", instance_type="t3.large", ami="ami-old")]

    drifts = compute_drift(tf, live)

    assert len(drifts) == 1
    drift = drifts[0]
    assert drift.drift_type is DriftType.MODIFIED
    assert drift.field_name == "instance_type"
    assert drift.terraform_value == "t3.medium"
    assert drift.live_value == "t3.large"
    assert drift.risk is RiskLevel.MEDIUM
    assert drift.address == "aws_instance.app"


def test_modified_drift_ignores_fields_present_on_only_one_side():
    tf = [_resource("aws_instance", "i-1", only_in_tf="x", shared="same")]
    live = [_resource("aws_instance", "i-1", only_in_live="y", shared="same")]
    assert compute_drift(tf, live) == []


def test_modified_drift_reports_multiple_fields_sorted_by_name():
    tf = [_resource("aws_db_instance", "db-1", backup_retention_period=7, instance_class="db.t3.medium")]
    live = [_resource("aws_db_instance", "db-1", backup_retention_period=3, instance_class="db.t3.large")]

    drifts = compute_drift(tf, live)

    assert [d.field_name for d in drifts] == ["backup_retention_period", "instance_class"]


def test_unmanaged_drift_for_live_only_resource():
    tf: list[Resource] = []
    live = [_resource("aws_security_group", "sg-rogue", name="manual-sg")]

    drifts = compute_drift(tf, live)

    assert len(drifts) == 1
    drift = drifts[0]
    assert drift.drift_type is DriftType.UNMANAGED
    assert drift.resource_id == "sg-rogue"
    assert drift.risk is RiskLevel.HIGH
    assert drift.address == ""
    assert drift.field_name is None


def test_missing_drift_for_terraform_only_resource():
    tf = [_resource("aws_db_instance", "db-1", "aws_db_instance.primary", instance_class="db.t3.medium")]
    live: list[Resource] = []

    drifts = compute_drift(tf, live)

    assert len(drifts) == 1
    drift = drifts[0]
    assert drift.drift_type is DriftType.MISSING
    assert drift.resource_id == "db-1"
    assert drift.risk is RiskLevel.HIGH
    assert drift.address == "aws_db_instance.primary"


def test_mixed_drift_against_bundled_example_fixtures(examples_dir):
    from tfdrift.live import parse_live_file
    from tfdrift.state_parser import parse_state_file

    tf_resources = parse_state_file(examples_dir / "terraform.tfstate")
    live_resources = parse_live_file(examples_dir / "live_resources.json")

    drifts = compute_drift(tf_resources, live_resources)
    by_type = {d.drift_type for d in drifts}

    assert len(drifts) == 5
    assert by_type == {DriftType.MODIFIED, DriftType.UNMANAGED, DriftType.MISSING}


def test_matching_fixture_has_zero_drift(examples_dir):
    from tfdrift.live import parse_live_file
    from tfdrift.state_parser import parse_state_file

    tf_resources = parse_state_file(examples_dir / "terraform.tfstate")
    live_resources = parse_live_file(examples_dir / "live_resources_matching.json")

    assert compute_drift(tf_resources, live_resources) == []


def test_risk_overrides_are_applied_to_modified_drift():
    tf = [_resource("aws_security_group", "sg-1", ingress=["old"])]
    live = [_resource("aws_security_group", "sg-1", ingress=["new"])]

    default_drifts = compute_drift(tf, live)
    assert default_drifts[0].risk is RiskLevel.HIGH

    overridden = compute_drift(tf, live, risk_overrides={"aws_security_group": {"ingress": RiskLevel.LOW}})
    assert overridden[0].risk is RiskLevel.LOW
