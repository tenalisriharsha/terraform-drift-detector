from tfdrift.models import Drift, DriftType, Resource, RiskLevel


def test_risk_level_rank_order():
    assert RiskLevel.LOW.rank < RiskLevel.MEDIUM.rank < RiskLevel.HIGH.rank


def test_risk_level_ordering_operators():
    assert RiskLevel.LOW < RiskLevel.MEDIUM
    assert RiskLevel.MEDIUM < RiskLevel.HIGH
    assert not (RiskLevel.HIGH < RiskLevel.LOW)
    assert sorted([RiskLevel.HIGH, RiskLevel.LOW, RiskLevel.MEDIUM]) == [
        RiskLevel.LOW,
        RiskLevel.MEDIUM,
        RiskLevel.HIGH,
    ]


def test_risk_level_lt_rejects_non_risk_level():
    assert RiskLevel.LOW.__lt__("not a risk level") is NotImplemented


def test_risk_level_operator_against_plain_string_matching_a_member_uses_rank():
    assert not (RiskLevel.HIGH < "LOW")
    assert "LOW" < RiskLevel.HIGH
    assert RiskLevel.LOW < "MEDIUM"
    assert not ("HIGH" < RiskLevel.MEDIUM)


def test_sorted_mixed_risk_level_and_string_list_orders_by_rank():
    assert sorted([RiskLevel.HIGH, "LOW", RiskLevel.MEDIUM]) == [
        "LOW",
        RiskLevel.MEDIUM,
        RiskLevel.HIGH,
    ]


def test_risk_level_is_plain_string_value():
    assert RiskLevel.HIGH.value == "HIGH"
    assert RiskLevel.HIGH == "HIGH"


def test_resource_get_returns_attribute_or_none():
    r = Resource(resource_type="aws_instance", resource_id="i-1", attributes={"ami": "ami-1"})
    assert r.get("ami") == "ami-1"
    assert r.get("missing") is None


def test_resource_defaults_address_and_attributes():
    r = Resource(resource_type="aws_instance", resource_id="i-1")
    assert r.address == ""
    assert r.attributes == {}


def test_drift_to_dict_contains_all_fields():
    drift = Drift(
        resource_type="aws_instance",
        resource_id="i-1",
        address="aws_instance.app",
        drift_type=DriftType.MODIFIED,
        risk=RiskLevel.MEDIUM,
        message="'ami' differs",
        field_name="ami",
        terraform_value="ami-old",
        live_value="ami-new",
    )
    assert drift.to_dict() == {
        "resource_type": "aws_instance",
        "resource_id": "i-1",
        "address": "aws_instance.app",
        "drift_type": "MODIFIED",
        "risk": "MEDIUM",
        "field": "ami",
        "terraform_value": "ami-old",
        "live_value": "ami-new",
        "message": "'ami' differs",
    }


def test_drift_to_dict_for_unmanaged_has_no_field_or_values():
    drift = Drift(
        resource_type="aws_security_group",
        resource_id="sg-1",
        drift_type=DriftType.UNMANAGED,
        risk=RiskLevel.HIGH,
        message="unmanaged",
    )
    data = drift.to_dict()
    assert data["field"] is None
    assert data["terraform_value"] is None
    assert data["live_value"] is None
    assert data["address"] == ""
