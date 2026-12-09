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
- `cli.py` — `tfdrift parse`, `tfdrift diff`, and `tfdrift scan` commands; `diff` exits non-zero when drift at or above `--fail-on` is found, so it can gate a pipeline. `diff`'s livefile argument accepts `-` to read from stdin, so `tfdrift scan | tfdrift diff state.tfstate -` works without an intermediate file.
- `reporters/` (Phase 3) — will hold the Slack and GitHub issue formatters/senders.

Design decisions worth remembering:

- Matching is by cloud resource ID, not Terraform address, because a live-only (unmanaged) resource has no Terraform address at all.
- The live snapshot format is a plain JSON contract (`{"resources": [{"resource_type", "id", "attributes"}]}`) decoupled from how it's produced. Phase 1 snapshots are hand-written/scripted fixtures; Phase 2 generates them from boto3 calls. Nothing downstream needs to know which.
- Attribute diffing compares whatever fields exist in both the Terraform and live attribute dicts, rather than a hardcoded per-type field list — so any resource type gets *some* drift detection (default `MEDIUM` risk) even before `risk.py` has tuned rules for it.
- Each `aws_scanner.scan_*` function takes a boto3 `Session` (or any object exposing a compatible `.client(service_name)`) as a parameter rather than constructing its own, so it can be unit tested with a mock session, without real AWS credentials or even boto3 installed.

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

### Phase 3 — Reporters & delivery
- [ ] `tfdrift.reporters.github`: open/update a GitHub issue summarizing current drift, grouped by risk, idempotent across runs (update instead of duplicate).
- [ ] `tfdrift.reporters.slack`: post a formatted drift summary to a Slack webhook.
- [ ] `tfdrift report` CLI command wiring `diff` output into one or more reporters, selectable via config.
- [ ] Markdown report formatter shared by both reporters.

### Phase 4 — Scheduling & polish
- [ ] GitHub Actions scheduled workflow (`cron`) running `tfdrift scan` + `tfdrift report` against real AWS credentials via OIDC.
- [ ] Drift history / dedup so unchanged findings don't reopen issues or re-post every run.
- [ ] Broader resource type coverage and documentation pass.

## Resume point

Start Phase 3 by creating `src/tfdrift/reporters/` with a `github.py` (open/update a GitHub issue via the REST API, keyed so repeated runs update the same issue instead of opening duplicates — e.g. a stable title or a hidden marker in the issue body to find it again) and a `slack.py` (POST a formatted summary to a Slack incoming webhook URL). Both should consume the same `list[Drift]` that `differ.compute_drift()` already produces — reuse `Drift.to_dict()` / `risk` grouping rather than inventing a new intermediate shape. Add a shared Markdown formatter (e.g. `reporters/format.py`) that both reporters call, grouped by risk level the same way `cli._print_drift_report` already does. Then wire a `tfdrift report` CLI command that runs `diff` and sends the result to one or more reporters selected via flags/config (e.g. `--github-issue owner/repo`, `--slack-webhook-url`, or both), without requiring either secret to be present if its reporter isn't selected.

STATUS: IN_PROGRESS
