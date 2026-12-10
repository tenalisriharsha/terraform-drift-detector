from tfdrift.models import Drift, DriftType, RiskLevel
from tfdrift.reporters import format as fmt


def _drift(risk: RiskLevel, message: str) -> Drift:
    return Drift(
        resource_type="aws_security_group",
        resource_id="sg-1",
        drift_type=DriftType.MODIFIED,
        risk=risk,
        message=message,
    )


def test_group_by_risk_buckets_each_finding_under_its_own_level():
    drifts = [
        _drift(RiskLevel.LOW, "low one"),
        _drift(RiskLevel.HIGH, "high one"),
        _drift(RiskLevel.MEDIUM, "medium one"),
    ]

    by_risk = fmt.group_by_risk(drifts)

    assert by_risk[RiskLevel.HIGH] == [drifts[1]]
    assert by_risk[RiskLevel.MEDIUM] == [drifts[2]]
    assert by_risk[RiskLevel.LOW] == [drifts[0]]


def test_group_by_risk_preserves_input_order_within_a_bucket():
    drifts = [
        _drift(RiskLevel.HIGH, "first high"),
        _drift(RiskLevel.HIGH, "second high"),
    ]

    by_risk = fmt.group_by_risk(drifts)

    assert [d.message for d in by_risk[RiskLevel.HIGH]] == ["first high", "second high"]


def test_group_by_risk_includes_every_level_even_when_empty():
    by_risk = fmt.group_by_risk([])

    assert set(by_risk) == {RiskLevel.LOW, RiskLevel.MEDIUM, RiskLevel.HIGH}
    assert by_risk[RiskLevel.HIGH] == []


def test_format_markdown_with_no_drift_returns_clean_message():
    assert fmt.format_markdown([]) == "No drift detected. Live AWS state matches Terraform state."


def test_format_markdown_orders_high_before_medium_before_low():
    drifts = [
        _drift(RiskLevel.LOW, "a low finding"),
        _drift(RiskLevel.HIGH, "a high finding"),
        _drift(RiskLevel.MEDIUM, "a medium finding"),
    ]

    out = fmt.format_markdown(drifts)

    assert out.index("### HIGH") < out.index("### MEDIUM") < out.index("### LOW")
    assert "- a high finding" in out
    assert "- a medium finding" in out
    assert "- a low finding" in out


def test_format_markdown_header_counts_total_and_per_level():
    drifts = [
        _drift(RiskLevel.HIGH, "h1"),
        _drift(RiskLevel.HIGH, "h2"),
        _drift(RiskLevel.LOW, "l1"),
    ]

    out = fmt.format_markdown(drifts)

    assert "**Drift detected: 3 finding(s)**" in out
    assert "### HIGH (2)" in out
    assert "### LOW (1)" in out
    assert "### MEDIUM" not in out  # no MEDIUM findings, so no empty section


def test_format_markdown_has_no_trailing_blank_lines():
    out = fmt.format_markdown([_drift(RiskLevel.HIGH, "h1")])

    assert out.endswith("\n")
    assert not out.endswith("\n\n")


def test_format_slack_text_with_no_drift_returns_clean_message():
    assert fmt.format_slack_text([]) == "No drift detected. Live AWS state matches Terraform state."


def test_format_slack_text_uses_mrkdwn_bold_and_bullet_dots():
    drifts = [_drift(RiskLevel.HIGH, "an ingress rule opened")]

    out = fmt.format_slack_text(drifts)

    assert "*Drift detected: 1 finding(s)*" in out
    assert "*HIGH* (1)" in out
    assert "• an ingress rule opened" in out
    # Slack mrkdwn bold is single asterisks, never GitHub-style double asterisks.
    assert "**" not in out


def test_format_slack_text_orders_high_before_medium_before_low():
    drifts = [
        _drift(RiskLevel.LOW, "a low finding"),
        _drift(RiskLevel.MEDIUM, "a medium finding"),
        _drift(RiskLevel.HIGH, "a high finding"),
    ]

    out = fmt.format_slack_text(drifts)

    assert out.index("*HIGH*") < out.index("*MEDIUM*") < out.index("*LOW*")


def test_format_slack_text_has_no_trailing_blank_lines():
    out = fmt.format_slack_text([_drift(RiskLevel.HIGH, "h1")])

    assert not out.endswith("\n")
