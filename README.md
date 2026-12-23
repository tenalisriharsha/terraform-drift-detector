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

To compare against your own AWS account instead of the bundled example, install the `aws` extra and scan:

```bash
pip install -e '.[aws]'
tfdrift scan --region us-east-1 > live.json
tfdrift diff path/to/terraform.tfstate live.json
```

## Preview

![CLI help listing all commands](docs/screenshots/00-help.png)
![parse command output](docs/screenshots/01-parse.png)
![diff report with drift](docs/screenshots/02-diff-report.png)
![diff report as JSON](docs/screenshots/03-diff-json.png)
![clean diff, no drift](docs/screenshots/04-diff-clean.png)
![diff with a risk-override config applied](docs/screenshots/05-config-override.png)
![scan command failing without AWS credentials configured](docs/screenshots/06-scan-no-credentials.png)
![report command help listing GitHub/Slack flags](docs/screenshots/07-report-help.png)
![report command delivering a drift report to a Slack webhook](docs/screenshots/08-report-slack-delivered.png)
![report command failing fast when a GitHub token is missing](docs/screenshots/09-report-github-missing-token.png)
![report --history-file delivering on the first run](docs/screenshots/10-history-first-run.png)
![report --history-file skipping delivery for unchanged drift on the next run](docs/screenshots/11-history-dedup-skip.png)

## How it works

```
Terraform state file  ──┐
 (.tfstate JSON)         ├──▶  differ  ──▶  risk classifier  ──▶  drift report
Live AWS snapshot    ──┘
 (JSON)
```

1. **State parser** (`tfdrift.state_parser`) reads a Terraform state file (format version 4) and normalizes every managed resource instance into a `Resource(resource_type, resource_id, address, attributes)`.
2. **Live snapshot parser** (`tfdrift.live`) reads a JSON snapshot of what actually exists in AWS right now, in the same normalized shape. That snapshot can be a hand-written/scripted file, or produced directly from AWS by `tfdrift scan` (`tfdrift.aws_scanner`).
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

`livefile` can be `-` to read the snapshot from stdin, so `tfdrift scan` can pipe straight into `diff` without an intermediate file:

```bash
tfdrift scan | tfdrift diff examples/terraform.tfstate -
```

### `tfdrift scan`

Scan live AWS resources into a snapshot JSON document. Requires the `aws` extra (`pip install -e '.[aws]'`) and AWS credentials resolved the usual boto3 way (environment variables, a named profile, an instance role, or an assumed role configured in `~/.aws/config`).

```bash
tfdrift scan                                    # scan everything, print JSON to stdout
tfdrift scan --region us-west-2 --profile prod  # explicit region/profile
tfdrift scan --resource-type aws_security_group --resource-type aws_s3_bucket
tfdrift scan --output live.json                 # write to a file instead of stdout
```

Scanning covers the same five resource types `tfdrift.risk` has tuned rules for: `aws_security_group`, `aws_s3_bucket`, `aws_iam_role`, `aws_instance`, `aws_db_instance`. The IAM identity running `tfdrift scan` needs read-only permissions for each service being scanned (e.g. `ec2:Describe*`, `s3:GetBucket*`/`s3:ListAllMyBuckets`, `iam:ListRoles`/`iam:ListAttachedRolePolicies`/`iam:ListRolePolicies`/`iam:GetRolePolicy`/`iam:ListRoleTags`, `rds:DescribeDBInstances`).

### `tfdrift report <statefile> <livefile>`

Run the same comparison as `diff`, print the report, and optionally deliver it to a GitHub issue and/or a Slack channel. Both deliveries are opt-in and independent — give either, both, or neither:

```bash
tfdrift report examples/terraform.tfstate examples/live_resources.json
tfdrift report examples/terraform.tfstate examples/live_resources.json \
  --github-issue myorg/myrepo --github-token "$GITHUB_TOKEN"
tfdrift report examples/terraform.tfstate examples/live_resources.json \
  --slack-webhook-url "$SLACK_WEBHOOK_URL"
```

- `--github-issue owner/repo` opens or updates a GitHub issue summarizing the current drift. Repeated runs update the same issue (found by the `tfdrift-report` label, configurable with `--github-label`) instead of opening duplicates. Needs a token with `repo` (or `issues:write`) scope, via `--github-token` or the `GITHUB_TOKEN` env var.
- `--slack-webhook-url URL` posts a formatted summary to a Slack [incoming webhook](https://api.slack.com/messaging/webhooks). The URL can also come from the `SLACK_WEBHOOK_URL` env var.
- `--history-file PATH` tracks which findings were already delivered, so a scheduled run doesn't reopen an issue or re-post to Slack for drift that hasn't changed since last time:

  ```bash
  tfdrift report examples/terraform.tfstate examples/live_resources.json \
    --history-file .tfdrift/history.json --slack-webhook-url "$SLACK_WEBHOOK_URL"
  ```

  The file is created on first use and rewritten after every run. A finding is "new" (and triggers delivery) the first time it's seen, and again if it disappears and later reappears, or if its value changes again after being reported — but a run where every finding already appears in the file skips GitHub/Slack delivery entirely (the console report is still printed in full, and the exit status still reflects `--fail-on` either way). Omit the flag to report in full every run, as before.
- Same `--config` and `--fail-on` flags as `diff`, and the same exit-status behavior (`1` if drift at or above `--fail-on` was found), so `report` can replace `diff` in a scheduled job without losing the CI-gating behavior.

### Running on a schedule

[`.github/workflows/drift-schedule.yml`](.github/workflows/drift-schedule.yml) is a template GitHub Actions workflow that runs `tfdrift scan | tfdrift report` hourly via `workflow_dispatch`/`cron`, authenticating to AWS over OIDC (no long-lived AWS keys in repo secrets) and committing the updated `--history-file` back to the repo so dedup persists between runs. Until the `AWS_DRIFT_ROLE_ARN` secret is set, each run skips the scan and says so. It needs a few things filled in for your own repo — see the comments at the top of the file: an IAM role ARN trusting GitHub's OIDC provider, the path to your real Terraform state (or a step to pull it from your backend), and optionally a Slack webhook secret.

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

Project scaffold, state parsing, the drift diff engine, risk classification, the full CLI (`parse`/`diff`/`scan`/`report`), the AWS live-resource scanner, the GitHub issue / Slack webhook reporters, drift-history dedup (`--history-file`), and a template scheduled GitHub Actions workflow are all complete. See [PROGRESS.md](PROGRESS.md) for the full build plan and current state.

## License

MIT — see [LICENSE](LICENSE).
