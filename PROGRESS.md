# PROGRESS

## Vision

A scheduled job that compares live AWS resource state against Terraform state, classifies drift by risk, and opens a GitHub issue or posts a Slack report summarizing what changed outside of Terraform.

Terraform `plan` only reveals drift when and where someone runs it. Most drift (a console click, an emergency `aws` CLI fix, a role deleted by a cleanup script) happens between runs and goes unnoticed until it causes an incident. tfdrift closes that gap by running independently on a schedule, diffing the last-known Terraform state against reality, and surfacing only the differences that matter, ranked by risk.

## Architecture

```
Terraform state file  ──┐
 (.tfstate JSON, v4)     ├──▶  differ.compute_drift()  ──▶  risk.classify()  ──▶  reporters
Live AWS snapshot    ──┘            │                                              │
 (JSON)                             ▼                                              ▼
                              [Drift, Drift, ...]                     GitHub issue / Slack message
                              grouped by RiskLevel                     / console report
```

Modules (`src/tfdrift/`):

- `models.py` — `Resource`, `Drift`, `RiskLevel`, `DriftType`: the shared vocabulary every other module speaks.
- `state_parser.py` — parses Terraform state (format version 4) into `Resource` objects, keyed by cloud resource ID.
- `live.py` — parses a live AWS resource snapshot (JSON) into the same `Resource` shape. The snapshot is the contract point where Phase 2's AWS scanner plugs in without the diff engine changing.
- `differ.py` — matches Terraform and live resources by ID and emits `MODIFIED` / `UNMANAGED` / `MISSING` drift.
- `risk.py` — classifies each drift finding as `LOW`/`MEDIUM`/`HIGH` based on resource type and changed field, with built-in tables for security groups, S3 buckets, IAM roles, EC2 instances, and RDS instances.
- `config.py` — loads optional JSON risk-override files that layer on top of `risk.py`'s defaults.
- `aws_scanner.py` — boto3-based collectors for `aws_security_group`, `aws_s3_bucket`, `aws_iam_role`, `aws_instance`, `aws_db_instance` that emit the same live-snapshot shape `live.py` already consumes. boto3 is an optional dependency (`pip install 'tfdrift[aws]'`); importing this module without it installed still works, only calling `scan()` requires it.
- `cli.py` — `tfdrift parse`, `tfdrift diff`, `tfdrift scan`, and `tfdrift report` commands; `diff`/`report` exit non-zero when drift at or above `--fail-on` is found, so either can gate a pipeline. `diff`/`report`'s livefile argument accepts `-` to read from stdin, so `tfdrift scan | tfdrift diff state.tfstate -` works without an intermediate file.
- `reporters/` — `format.py` (shared Markdown/Slack-mrkdwn formatting, grouped by risk level the same way `cli._print_drift_report` does), `github.py` (opens/updates a GitHub issue via the REST API over `urllib`, found by a stable label so repeated runs update instead of duplicate), `slack.py` (POSTs a formatted summary to a Slack incoming webhook, also over `urllib`). Neither reporter module requires a third-party HTTP library.

Design decisions worth remembering:

- Matching is by cloud resource ID, not Terraform address, because a live-only (unmanaged) resource has no Terraform address at all.
- The live snapshot format is a plain JSON contract (`{"resources": [{"resource_type", "id", "attributes"}]}`) decoupled from how it's produced. Phase 1 snapshots are hand-written/scripted fixtures; Phase 2 generates them from boto3 calls. Nothing downstream needs to know which.
- Attribute diffing compares whatever fields exist in both the Terraform and live attribute dicts, rather than a hardcoded per-type field list — so any resource type gets *some* drift detection (default `MEDIUM` risk) even before `risk.py` has tuned rules for it.
- Each `aws_scanner.scan_*` function takes a boto3 `Session` (or any object exposing a compatible `.client(service_name)`) as a parameter rather than constructing its own, so it can be unit tested with a mock session, without real AWS credentials or even boto3 installed.
- The GitHub reporter finds its target issue by a stable label (default `tfdrift-report`), not by title text or a hidden body marker, because a label survives the issue being renamed or reworded and is a single indexed filter (`GET /issues?labels=...`) rather than a client-side scan.
- Both reporters use `urllib` directly instead of `requests`/`httpx` so `pip install tfdrift` (no extras) is enough to use `tfdrift report` with Slack and/or GitHub — no new required dependency, matching how `aws_scanner` keeps boto3 optional.

## Build Plan

### Phase 1 — Foundations (this session)
- [x] Project scaffold: `pyproject.toml` (src layout, `tfdrift` console script), `.gitignore`, `LICENSE`, CI workflow skeleton.
- [x] Core data models (`Resource`, `Drift`, `RiskLevel`, `DriftType`).
- [x] Terraform state parser (state format v4, managed resources only).
- [x] Live AWS snapshot parser (JSON contract, decoupled from how the snapshot is produced).
- [x] Drift diff engine (`MODIFIED` / `UNMANAGED` / `MISSING`).
- [x] Risk classification engine with built-in rules for security groups, S3 buckets, IAM roles, EC2 and RDS instances, plus JSON-based overrides.
- [x] CLI: `tfdrift parse`, `tfdrift diff` (`--json`, `--config`, `--fail-on`), `--version`.
- [x] Example fixtures (`examples/terraform.tfstate`, `examples/live_resources.json`, `examples/live_resources_matching.json`, `examples/risk_overrides.json`) covering every drift type plus a clean (no-drift) case.
- [x] Manually ran every CLI command/flag combination against the fixtures and confirmed output and exit codes match the README.

### Phase 2 — AWS live scanner (this session)
- [x] `tfdrift.aws_scanner`: boto3-based collectors for `aws_security_group`, `aws_s3_bucket`, `aws_iam_role`, `aws_instance`, `aws_db_instance` that emit the same live-snapshot JSON shape `tfdrift.live` already consumes.
- [x] `tfdrift scan` CLI command: scan AWS directly, printing the snapshot to stdout by default or writing it with `--output`. `tfdrift diff`'s `livefile` argument accepts `-` to read stdin, so `tfdrift scan | tfdrift diff state.tfstate -` pipes straight through.
- [x] AWS credential/region handling (`--profile`, `--region`, env vars, assumed roles) delegated to boto3's own `Session` resolution; pagination via `get_paginator` for every list/describe call so accounts with many resources are handled correctly.
- [x] boto3 made an optional dependency (`pip install 'tfdrift[aws]'`) so `parse`/`diff` keep working with no AWS SDK installed; `tfdrift scan` without it prints a clear install hint instead of an import traceback.
- [x] Manually ran `tfdrift scan` for real (with and without boto3 installed, with credentials deliberately unset) and confirmed the error paths and exit codes match the README; confirmed `tfdrift scan | tfdrift diff ... -` works against the bundled example state.
- [ ] Expand resource type coverage as scanners are added (e.g. `aws_lambda_function`, `aws_cloudfront_distribution`) — left for a future session since it's additive, not blocking.

### Phase 3 — Reporters & delivery (this session)
- [x] `tfdrift.reporters.format`: shared Markdown (GitHub) and Slack-mrkdwn formatters, grouped by risk level (HIGH first), reusing `Drift`/`RiskLevel` directly rather than a new intermediate shape.
- [x] `tfdrift.reporters.github`: open/update a GitHub issue summarizing current drift, idempotent across runs (found by a stable label, updated instead of duplicated).
- [x] `tfdrift.reporters.slack`: post a formatted drift summary to a Slack incoming webhook.
- [x] `tfdrift report` CLI command: runs the same diff as `diff`, prints the report, and optionally delivers it via `--github-issue owner/repo` (+ `--github-token`/`GITHUB_TOKEN`, `--github-label`) and/or `--slack-webhook-url` (+ `SLACK_WEBHOOK_URL`); either, both, or neither may be given, and the same `--config`/`--fail-on` exit-status gating as `diff` applies.
- [x] Manually ran `tfdrift report` for real: the no-reporter dry run, the credential-missing error path for `--github-issue` (real exit code 2), and a real HTTP POST to a local Slack-webhook stub (confirmed the exact JSON payload received). Verified the GitHub reporter's create-then-update flow for real against a local stub GitHub-API server: first run creates the issue, second run updates the same issue number instead of creating a duplicate.

### Phase 4 — Scheduling & polish
- [ ] GitHub Actions scheduled workflow (`cron`) running `tfdrift scan` + `tfdrift report` against real AWS credentials via OIDC.
- [ ] Drift history / dedup so unchanged findings don't reopen issues or re-post every run.
- [ ] Broader resource type coverage and documentation pass.

## Resume point

Start Phase 4: a GitHub Actions scheduled workflow (`.github/workflows/`) that runs `tfdrift scan | tfdrift report state.tfstate - --github-issue ... --slack-webhook-url ...` on a cron schedule against real AWS credentials via OIDC (no long-lived AWS keys in repo secrets). Also pick up drift history/dedup (so `tfdrift report` doesn't reopen/re-post findings that haven't changed since the last run — likely a small state file of previously-seen `Drift` fingerprints written next to where the workflow runs) and broader `aws_scanner` resource-type coverage (e.g. `aws_lambda_function`, `aws_cloudfront_distribution`), both noted as additive/non-blocking in Phase 2 and still true. The reporters (`tfdrift.reporters.github`/`.slack`/`.format`) and the `tfdrift report` CLI command are done and manually verified against local stub servers (see Phase 3 below) — Phase 4 only needs to wire them into a schedule and add the dedup layer on top, not change their public behavior.

STATUS: IN_PROGRESS
