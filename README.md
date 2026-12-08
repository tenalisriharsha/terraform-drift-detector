# tfdrift

[![CI](https://github.com/tenalisriharsha/terraform-drift-detector/actions/workflows/ci.yml/badge.svg)](https://github.com/tenalisriharsha/terraform-drift-detector/actions/workflows/ci.yml)

**tfdrift** finds infrastructure that has quietly drifted away from your Terraform configuration — a security group rule opened by hand, an S3 bucket ACL flipped in the console, a role someone deleted outside of CI — and tells you which changes actually matter.

Terraform's own `plan` only sees drift at `apply` time, in whatever environment runs it. tfdrift is built to run on a schedule, compare live AWS resource state against the last-known Terraform state, and classify every difference as **HIGH**, **MEDIUM**, or **LOW** risk, so a one-line tag edit doesn't get the same attention as an ingress rule opened to `0.0.0.0/0`.

## Quick Start

```bash
git clone https://github.com/tenalisriharsha/terraform-drift-detector.git
cd terraform-drift-detector
python3 -m venv .venv && source .venv/bin/activate
pip install -e .

# Compare the bundled example Terraform state against a live snapshot
tfdrift diff examples/terraform.tfstate examples/live_resources.json
```

That command runs entirely offline against the two JSON files in `examples/` and prints a risk-grouped drift report. No AWS credentials are needed to try it.

## Preview

![parse command output](docs/screenshots/01-parse.png)
![diff report with drift](docs/screenshots/02-diff-report.png)
![diff report as JSON](docs/screenshots/03-diff-json.png)
![clean diff, no drift](docs/screenshots/04-diff-clean.png)
![diff with a risk-override config applied](docs/screenshots/05-config-override.png)

## How it works

```
Terraform state file  ──┐
 (.tfstate JSON)         ├──▶  differ  ──▶  risk classifier  ──▶  drift report
Live AWS snapshot    ──┘
 (JSON)
```

1. **State parser** (`tfdrift.state_parser`) reads a Terraform state file (format version 4) and normalizes every managed resource instance into a `Resource(resource_type, resource_id, address, attributes)`.
2. **Live snapshot parser** (`tfdrift.live`) reads a JSON snapshot of what actually exists in AWS right now, in the same normalized shape. Today that snapshot is a hand-written or scripted file; an AWS scanner that produces it directly via boto3 is planned (see `PROGRESS.md`).
3. **Diff engine** (`tfdrift.differ`) matches resources between the two by their cloud resource ID and produces one of three findings per difference:
   - `MODIFIED` — the resource exists in both, but an attribute differs.
   - `UNMANAGED` — the resource exists in AWS but isn't in Terraform state at all.
   - `MISSING` — the resource is in Terraform state but no longer exists in AWS.
4. **Risk classifier** (`tfdrift.risk`) assigns `LOW`/`MEDIUM`/`HIGH` to each finding based on the resource type and, for `MODIFIED` findings, which field changed (e.g. a security group `ingress` change is `HIGH`; a `tags` change is `LOW`). Risk rules can be overridden per field with a JSON config file.

## Usage

### `tfdrift parse <statefile>`

List the managed resources tfdrift can see in a Terraform state file.

```bash
tfdrift parse examples/terraform.tfstate
tfdrift parse examples/terraform.tfstate --json
```

### `tfdrift diff <statefile> <livefile>`

Compare Terraform state against a live resource snapshot and print a drift report grouped by risk level.

```bash
tfdrift diff examples/terraform.tfstate examples/live_resources.json
tfdrift diff examples/terraform.tfstate examples/live_resources.json --json
tfdrift diff examples/terraform.tfstate examples/live_resources.json --config myconfig.json
tfdrift diff examples/terraform.tfstate examples/live_resources.json --fail-on HIGH
```

Exit status is `1` if any drift at or above `--fail-on` (default `LOW`, i.e. any drift at all) was found, and `0` otherwise — so `diff` can gate a CI job without parsing its output.

### Risk override config

```json
{
  "risk_overrides": {
    "aws_security_group": { "description": "LOW" }
  }
}
```

### Live snapshot format

```json
{
  "resources": [
    { "resource_type": "aws_security_group", "id": "sg-0123abc", "attributes": { "...": "..." } }
  ]
}
```

## Supported resource types

`aws_security_group`, `aws_s3_bucket`, `aws_iam_role`, `aws_instance`, `aws_db_instance`. Any other resource type is still diffed field-by-field with a default `MEDIUM` risk; the table above just lists the types with tuned, type-specific risk rules.

## Status

Phase 1 (project scaffold, state parsing, drift diff engine, risk classification, CLI) is complete. AWS live scanning, Slack/GitHub reporters, and scheduled execution are planned next — see [PROGRESS.md](PROGRESS.md) for the full build plan and current state.

## License

MIT — see [LICENSE](LICENSE).
