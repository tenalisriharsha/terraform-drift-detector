import io
import json
import subprocess
import sys

import pytest

from tfdrift import __version__, aws_scanner
from tfdrift.aws_scanner import AwsScannerError
from tfdrift.cli import main


def test_parse_prints_table_and_resource_count(examples_dir, capsys):
    exit_code = main(["parse", str(examples_dir / "terraform.tfstate")])
    out = capsys.readouterr().out

    assert exit_code == 0
    assert "ADDRESS" in out
    assert "aws_security_group.web" in out
    assert "sg-0a1b2c3d4e5f67890" in out
    assert "5 managed resource(s)" in out


def test_parse_json_outputs_valid_json_list(examples_dir, capsys):
    exit_code = main(["parse", str(examples_dir / "terraform.tfstate"), "--json"])
    out = capsys.readouterr().out

    assert exit_code == 0
    data = json.loads(out)
    assert len(data) == 5
    assert {r["resource_id"] for r in data} == {
        "sg-0a1b2c3d4e5f67890",
        "acme-prod-data-bucket",
        "deploy-role",
        "i-0123456789abcdef0",
        "acme-prod-db",
    }


def test_parse_with_no_managed_resources_prints_friendly_message(tmp_path, capsys):
    state = tmp_path / "empty.tfstate"
    state.write_text(json.dumps({"version": 4, "resources": []}))

    exit_code = main(["parse", str(state)])
    out = capsys.readouterr().out

    assert exit_code == 0
    assert "No managed resources found." in out


def test_parse_missing_file_errors_with_exit_code_2(capsys):
    exit_code = main(["parse", "does/not/exist.tfstate"])
    captured = capsys.readouterr()

    assert exit_code == 2
    assert "error:" in captured.err
    assert "not found" in captured.err


def test_diff_with_matching_resources_reports_no_drift_and_exits_zero(examples_dir, capsys):
    exit_code = main(
        ["diff", str(examples_dir / "terraform.tfstate"), str(examples_dir / "live_resources_matching.json")]
    )
    out = capsys.readouterr().out

    assert exit_code == 0
    assert "No drift detected" in out


def test_diff_with_drift_groups_by_risk_and_exits_one(examples_dir, capsys):
    exit_code = main(["diff", str(examples_dir / "terraform.tfstate"), str(examples_dir / "live_resources.json")])
    out = capsys.readouterr().out

    assert exit_code == 1
    assert "Drift detected: 5 finding(s)" in out
    # HIGH section must be printed before MEDIUM and LOW, in that order
    assert out.index("[HIGH]") < out.index("[MEDIUM]") < out.index("[LOW]")
    assert "[HIGH] (3)" in out
    assert "[MEDIUM] (1)" in out
    assert "[LOW] (1)" in out


def test_diff_json_matches_drift_to_dict_shape(examples_dir, capsys):
    exit_code = main(
        ["diff", str(examples_dir / "terraform.tfstate"), str(examples_dir / "live_resources.json"), "--json"]
    )
    out = capsys.readouterr().out

    assert exit_code == 1
    data = json.loads(out)
    assert len(data) == 5
    for entry in data:
        assert set(entry) == {
            "resource_type",
            "resource_id",
            "address",
            "drift_type",
            "risk",
            "field",
            "terraform_value",
            "live_value",
            "message",
        }
    risks = {entry["risk"] for entry in data}
    assert risks == {"HIGH", "MEDIUM", "LOW"}


def test_diff_config_overrides_risk_level(examples_dir, capsys):
    exit_code = main(
        [
            "diff",
            str(examples_dir / "terraform.tfstate"),
            str(examples_dir / "live_resources.json"),
            "--config",
            str(examples_dir / "risk_overrides.json"),
            "--json",
        ]
    )
    out = capsys.readouterr().out
    data = json.loads(out)

    ingress_finding = next(d for d in data if d["field"] == "ingress")
    assert ingress_finding["risk"] == "MEDIUM"
    assert exit_code == 1


def test_diff_fail_on_gates_exit_code_by_threshold(tmp_path):
    # Only a LOW-risk 'tags' drift on an aws_db_instance: fail-on HIGH/MEDIUM
    # must pass (exit 0), fail-on LOW must fail the build (exit 1).
    state = tmp_path / "state.tfstate"
    state.write_text(
        json.dumps(
            {
                "version": 4,
                "resources": [
                    {
                        "mode": "managed",
                        "type": "aws_db_instance",
                        "name": "primary",
                        "instances": [{"attributes": {"id": "db-1", "tags": {"Environment": "prod"}}}],
                    }
                ],
            }
        )
    )
    live = tmp_path / "live.json"
    live.write_text(
        json.dumps(
            {
                "resources": [
                    {"resource_type": "aws_db_instance", "id": "db-1", "attributes": {"tags": {"Environment": "dev"}}}
                ]
            }
        )
    )

    assert main(["diff", str(state), str(live), "--fail-on", "MEDIUM"]) == 0
    assert main(["diff", str(state), str(live), "--fail-on", "HIGH"]) == 0
    assert main(["diff", str(state), str(live), "--fail-on", "LOW"]) == 1


def test_diff_missing_statefile_errors_with_exit_code_2(examples_dir, capsys):
    exit_code = main(["diff", "does/not/exist.tfstate", str(examples_dir / "live_resources.json")])
    assert exit_code == 2
    assert "error:" in capsys.readouterr().err


def test_diff_missing_livefile_errors_with_exit_code_2(examples_dir, capsys):
    exit_code = main(["diff", str(examples_dir / "terraform.tfstate"), "does/not/exist.json"])
    assert exit_code == 2
    assert "error:" in capsys.readouterr().err


def test_diff_bad_config_errors_with_exit_code_2(examples_dir, tmp_path, capsys):
    bad_config = tmp_path / "bad_config.json"
    bad_config.write_text("not valid json")

    exit_code = main(
        [
            "diff",
            str(examples_dir / "terraform.tfstate"),
            str(examples_dir / "live_resources.json"),
            "--config",
            str(bad_config),
        ]
    )
    assert exit_code == 2
    assert "error:" in capsys.readouterr().err


def test_diff_rejects_unknown_fail_on_value(examples_dir, capsys):
    with pytest.raises(SystemExit) as exc_info:
        main(["diff", str(examples_dir / "terraform.tfstate"), str(examples_dir / "live_resources.json"), "--fail-on", "CRITICAL"])
    assert exc_info.value.code == 2


def test_version_flag_prints_version_and_exits_zero(capsys):
    with pytest.raises(SystemExit) as exc_info:
        main(["--version"])
    assert exc_info.value.code == 0
    assert f"tfdrift {__version__}" in capsys.readouterr().out


def test_no_command_is_a_usage_error():
    with pytest.raises(SystemExit) as exc_info:
        main([])
    assert exc_info.value.code == 2


def test_installed_console_script_matches_readme_quick_start(examples_dir):
    """End-to-end smoke test of the exact command from README's Quick Start,
    run as a real subprocess through the installed 'tfdrift' entry point
    rather than calling into the package directly."""

    result = subprocess.run(
        [sys.executable, "-m", "tfdrift", "diff", "examples/terraform.tfstate", "examples/live_resources.json"],
        cwd=str(examples_dir.parent),
        capture_output=True,
        text=True,
        timeout=30,
    )

    assert result.returncode == 1
    assert "Drift detected: 5 finding(s)" in result.stdout


# --- tfdrift scan ------------------------------------------------------------


def test_scan_prints_snapshot_json_to_stdout_by_default(monkeypatch, capsys):
    snapshot = {"resources": [{"resource_type": "aws_s3_bucket", "id": "b1", "attributes": {}}]}
    monkeypatch.setattr(aws_scanner, "scan", lambda **kwargs: snapshot)

    exit_code = main(["scan"])
    out = capsys.readouterr().out

    assert exit_code == 0
    assert json.loads(out) == snapshot


def test_scan_passes_region_profile_and_resource_types_through(monkeypatch, capsys):
    captured = {}

    def fake_scan(resource_types=None, region=None, profile=None):
        captured["resource_types"] = resource_types
        captured["region"] = region
        captured["profile"] = profile
        return {"resources": []}

    monkeypatch.setattr(aws_scanner, "scan", fake_scan)

    exit_code = main(
        [
            "scan",
            "--region",
            "us-west-2",
            "--profile",
            "prod",
            "--resource-type",
            "aws_security_group",
            "--resource-type",
            "aws_s3_bucket",
        ]
    )
    capsys.readouterr()

    assert exit_code == 0
    assert captured == {
        "resource_types": ["aws_security_group", "aws_s3_bucket"],
        "region": "us-west-2",
        "profile": "prod",
    }


def test_scan_output_flag_writes_file_and_prints_message_to_stderr(monkeypatch, tmp_path, capsys):
    snapshot = {
        "resources": [
            {"resource_type": "aws_s3_bucket", "id": "b1", "attributes": {}},
            {"resource_type": "aws_s3_bucket", "id": "b2", "attributes": {}},
        ]
    }
    monkeypatch.setattr(aws_scanner, "scan", lambda **kwargs: snapshot)
    out_file = tmp_path / "live.json"

    exit_code = main(["scan", "--output", str(out_file)])
    captured = capsys.readouterr()

    assert exit_code == 0
    assert captured.out == ""
    assert f"Wrote 2 resource(s) to {out_file}" in captured.err
    assert json.loads(out_file.read_text()) == snapshot


def test_scan_output_flag_creates_missing_parent_directories(monkeypatch, tmp_path, capsys):
    snapshot = {
        "resources": [
            {"resource_type": "aws_s3_bucket", "id": "b1", "attributes": {}},
        ]
    }
    monkeypatch.setattr(aws_scanner, "scan", lambda **kwargs: snapshot)
    out_file = tmp_path / "reports" / "2026-01-01" / "live.json"
    assert not out_file.parent.exists()

    exit_code = main(["scan", "--output", str(out_file)])
    captured = capsys.readouterr()

    assert exit_code == 0
    assert captured.out == ""
    assert f"Wrote 1 resource(s) to {out_file}" in captured.err
    assert json.loads(out_file.read_text()) == snapshot


def test_scan_rejects_unknown_resource_type_flag(capsys):
    with pytest.raises(SystemExit) as exc_info:
        main(["scan", "--resource-type", "aws_lambda_function"])
    assert exc_info.value.code == 2


def test_scan_reports_aws_scanner_error_with_exit_code_2(monkeypatch, capsys):
    def fake_scan(**kwargs):
        raise AwsScannerError("boto3 is required for 'tfdrift scan'. Install it with: pip install 'tfdrift[aws]'")

    monkeypatch.setattr(aws_scanner, "scan", fake_scan)

    exit_code = main(["scan"])
    err = capsys.readouterr().err

    assert exit_code == 2
    assert "error:" in err
    assert "pip install 'tfdrift[aws]'" in err


class _FakePaginator:
    def __init__(self, pages):
        self._pages = pages

    def paginate(self, **kwargs):
        return iter(self._pages)


class _FakeEc2Client:
    def __init__(self, sg_pages):
        self._sg_pages = sg_pages

    def get_paginator(self, op_name):
        assert op_name == "describe_security_groups"
        return _FakePaginator(self._sg_pages)


class _FakeBoto3Session:
    def __init__(self, region_name=None, profile_name=None):
        self._clients = {
            "ec2": _FakeEc2Client(
                sg_pages=[
                    {
                        "SecurityGroups": [
                            {
                                "GroupId": "sg-0a1b2c3d4e5f67890",
                                "Description": "Allow HTTP/HTTPS from the internet",
                                "IpPermissions": [
                                    {"IpProtocol": "tcp", "FromPort": 80, "ToPort": 80, "IpRanges": [{"CidrIp": "0.0.0.0/0"}]},
                                    {"IpProtocol": "tcp", "FromPort": 443, "ToPort": 443, "IpRanges": [{"CidrIp": "0.0.0.0/0"}]},
                                    {"IpProtocol": "tcp", "FromPort": 22, "ToPort": 22, "IpRanges": [{"CidrIp": "0.0.0.0/0"}]},
                                ],
                                "IpPermissionsEgress": [
                                    {"IpProtocol": "-1", "FromPort": 0, "ToPort": 0, "IpRanges": [{"CidrIp": "0.0.0.0/0"}]}
                                ],
                                "Tags": [{"Key": "Environment", "Value": "production"}, {"Key": "ManagedBy", "Value": "terraform"}],
                            }
                        ]
                    }
                ]
            )
        }

    def client(self, service_name):
        return self._clients[service_name]


def test_scan_pipes_into_diff_end_to_end(monkeypatch, examples_dir, capsys):
    """Headline workflow from the README: 'tfdrift scan | tfdrift diff state -'.

    Runs the real cli/aws_scanner/live/differ/risk code paths end to end;
    only the external boto3 dependency is swapped for a fake that returns
    AWS-API-shaped data (the same seam aws_scanner.py's own docstring says
    it was designed for), matching the known drift already captured by the
    bundled live_resources.json fixture: a third ingress rule (port 22)
    opened outside of Terraform on the 'web' security group.
    """

    fake_boto3 = type("FakeBoto3Module", (), {"Session": _FakeBoto3Session})
    monkeypatch.setattr(aws_scanner, "boto3", fake_boto3)
    monkeypatch.setattr(aws_scanner, "ClientError", Exception)

    scan_exit = main(["scan", "--resource-type", "aws_security_group"])
    snapshot_json = capsys.readouterr().out
    assert scan_exit == 0

    snapshot = json.loads(snapshot_json)
    assert snapshot["resources"][0]["id"] == "sg-0a1b2c3d4e5f67890"

    monkeypatch.setattr(sys, "stdin", io.StringIO(snapshot_json))
    diff_exit = main(["diff", str(examples_dir / "terraform.tfstate"), "-"])
    out = capsys.readouterr().out

    assert diff_exit == 1
    assert "Drift detected" in out
    assert "'ingress' differs" in out
    assert "[HIGH]" in out
