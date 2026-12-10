"""Drift-report text formatting shared by the GitHub and Slack reporters.

Both reporters consume the same ``list[Drift]`` that ``differ.compute_drift()``
produces and group it by risk level the same way ``cli._print_drift_report``
does, so the three surfaces (console, GitHub issue, Slack message) never
disagree about what was found.
"""

from __future__ import annotations

from ..models import Drift, RiskLevel

_RISK_ORDER = (RiskLevel.HIGH, RiskLevel.MEDIUM, RiskLevel.LOW)

_NO_DRIFT_MESSAGE = "No drift detected. Live AWS state matches Terraform state."


def group_by_risk(drifts: list[Drift]) -> dict[RiskLevel, list[Drift]]:
    """Bucket drift findings by risk level, preserving input order within each bucket."""
    by_risk: dict[RiskLevel, list[Drift]] = {level: [] for level in RiskLevel}
    for d in drifts:
        by_risk[d.risk].append(d)
    return by_risk


def format_markdown(drifts: list[Drift]) -> str:
    """Render drift findings as GitHub-flavored Markdown, HIGH risk first."""
    if not drifts:
        return _NO_DRIFT_MESSAGE

    by_risk = group_by_risk(drifts)
    lines = [f"**Drift detected: {len(drifts)} finding(s)**", ""]
    for level in _RISK_ORDER:
        findings = by_risk[level]
        if not findings:
            continue
        lines.append(f"### {level.value} ({len(findings)})")
        for d in findings:
            lines.append(f"- {d.message}")
        lines.append("")
    return "\n".join(lines).rstrip() + "\n"


def format_slack_text(drifts: list[Drift]) -> str:
    """Render drift findings as Slack mrkdwn text (single-asterisk bold, bullet dots)."""
    if not drifts:
        return _NO_DRIFT_MESSAGE

    by_risk = group_by_risk(drifts)
    lines = [f"*Drift detected: {len(drifts)} finding(s)*", ""]
    for level in _RISK_ORDER:
        findings = by_risk[level]
        if not findings:
            continue
        lines.append(f"*{level.value}* ({len(findings)})")
        for d in findings:
            lines.append(f"• {d.message}")
        lines.append("")
    return "\n".join(lines).rstrip()
