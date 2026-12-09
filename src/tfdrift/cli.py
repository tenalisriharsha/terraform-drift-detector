"""Command-line interface for tfdrift.

Commands
--------
``tfdrift parse STATEFILE``
    Parse a Terraform state file and list the managed resources tfdrift
    can see.

``tfdrift diff STATEFILE LIVEFILE``
    Compare Terraform state against a live AWS resource snapshot and print
    a drift report grouped by risk level. LIVEFILE may be ``-`` to read the
    snapshot from stdin, e.g. piped straight from ``tfdrift scan``.

``tfdrift scan``
    Scan live AWS resources into a snapshot JSON document, printed to
    stdout (or written to ``--output``). Requires boto3
    (``pip install 'tfdrift[aws]'``) and AWS credentials (via profile, env
    vars, or an assumed role -- anything boto3 itself resolves).

``parse`` and ``diff`` accept ``--json`` for machine-readable output.
``diff`` exits with status 1 if any drift at or above ``--fail-on``
(default: LOW, i.e. any drift) was found, and 0 otherwise -- so it can gate
a CI job.
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from typing import Sequence

from . import __version__
from . import aws_scanner
from .config import ConfigError, load_risk_overrides
from .differ import compute_drift
from .live import LiveSnapshotError, parse_live, parse_live_file
from .models import Drift, Resource, RiskLevel
from .state_parser import StateParseError, parse_state_file


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="tfdrift", description=__doc__.splitlines()[0])
    parser.add_argument("--version", action="version", version=f"tfdrift {__version__}")

    subparsers = parser.add_subparsers(dest="command", required=True)

    parse_cmd = subparsers.add_parser("parse", help="Parse a Terraform state file and list its resources")
    parse_cmd.add_argument("statefile", help="Path to a Terraform state (.tfstate) JSON file")
    parse_cmd.add_argument("--json", action="store_true", help="Output JSON instead of a table")

    diff_cmd = subparsers.add_parser(
        "diff", help="Compare a Terraform state file against a live AWS resource snapshot"
    )
    diff_cmd.add_argument("statefile", help="Path to a Terraform state (.tfstate) JSON file")
    diff_cmd.add_argument(
        "livefile", help="Path to a live AWS resource snapshot JSON file, or '-' to read it from stdin"
    )
    diff_cmd.add_argument("--json", action="store_true", help="Output JSON instead of a human-readable report")
    diff_cmd.add_argument("--config", help="Path to a tfdrift config file with risk overrides")
    diff_cmd.add_argument(
        "--fail-on",
        choices=[level.value for level in RiskLevel],
        default=RiskLevel.LOW.value,
        help="Exit with status 1 if drift at or above this risk level is found (default: LOW, i.e. any drift)",
    )

    scan_cmd = subparsers.add_parser(
        "scan", help="Scan live AWS resources into a snapshot (requires boto3 and AWS credentials)"
    )
    scan_cmd.add_argument("--region", help="AWS region (defaults to boto3/environment configuration)")
    scan_cmd.add_argument("--profile", help="AWS named profile to use")
    scan_cmd.add_argument(
        "--resource-type",
        action="append",
        dest="resource_types",
        choices=sorted(aws_scanner.SCANNERS),
        help="Limit scanning to this resource type; repeatable. Default: scan all supported types.",
    )
    scan_cmd.add_argument("--output", help="Write the snapshot JSON to this file instead of stdout")

    return parser


def _print_resource_table(resources: list[Resource]) -> None:
    if not resources:
        print("No managed resources found.")
        return

    address_width = max(len("ADDRESS"), *(len(r.address) for r in resources))
    type_width = max(len("TYPE"), *(len(r.resource_type) for r in resources))
    print(f"{'ADDRESS':<{address_width}}  {'TYPE':<{type_width}}  ID")
    for r in resources:
        print(f"{r.address:<{address_width}}  {r.resource_type:<{type_width}}  {r.resource_id}")


def cmd_parse(args: argparse.Namespace) -> int:
    try:
        resources = parse_state_file(args.statefile)
    except StateParseError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2

    if args.json:
        print(json.dumps([r.__dict__ for r in resources], indent=2, default=str))
    else:
        _print_resource_table(resources)
        print(f"\n{len(resources)} managed resource(s)")

    return 0


def _print_drift_report(drifts: list[Drift]) -> None:
    if not drifts:
        print("No drift detected. Live AWS state matches Terraform state.")
        return

    by_risk: dict[RiskLevel, list[Drift]] = {level: [] for level in RiskLevel}
    for d in drifts:
        by_risk[d.risk].append(d)

    print(f"Drift detected: {len(drifts)} finding(s)\n")
    for level in (RiskLevel.HIGH, RiskLevel.MEDIUM, RiskLevel.LOW):
        findings = by_risk[level]
        if not findings:
            continue
        print(f"[{level.value}] ({len(findings)})")
        for d in findings:
            print(f"  - {d.message}")
        print()


def cmd_diff(args: argparse.Namespace) -> int:
    try:
        tf_resources = parse_state_file(args.statefile)
    except StateParseError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2

    try:
        if args.livefile == "-":
            try:
                raw = json.loads(sys.stdin.read())
            except json.JSONDecodeError as exc:
                raise LiveSnapshotError(f"stdin is not valid JSON: {exc}") from exc
            live_resources = parse_live(raw)
        else:
            live_resources = parse_live_file(args.livefile)
    except LiveSnapshotError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2

    try:
        risk_overrides = load_risk_overrides(args.config)
    except ConfigError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2

    drifts = compute_drift(tf_resources, live_resources, risk_overrides=risk_overrides)

    if args.json:
        print(json.dumps([d.to_dict() for d in drifts], indent=2, default=str))
    else:
        _print_drift_report(drifts)

    threshold = RiskLevel(args.fail_on)
    if any(d.risk.rank >= threshold.rank for d in drifts):
        return 1
    return 0


def cmd_scan(args: argparse.Namespace) -> int:
    try:
        snapshot = aws_scanner.scan(
            resource_types=args.resource_types, region=args.region, profile=args.profile
        )
    except aws_scanner.AwsScannerError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2

    output_json = json.dumps(snapshot, indent=2, default=str)
    if args.output:
        Path(args.output).write_text(output_json + "\n")
        print(f"Wrote {len(snapshot['resources'])} resource(s) to {args.output}", file=sys.stderr)
    else:
        print(output_json)

    return 0


def main(argv: Sequence[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)

    if args.command == "parse":
        return cmd_parse(args)
    if args.command == "diff":
        return cmd_diff(args)
    if args.command == "scan":
        return cmd_scan(args)

    parser.print_help()
    return 2


if __name__ == "__main__":
    sys.exit(main())
