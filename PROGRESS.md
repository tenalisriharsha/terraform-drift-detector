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
- `history.py` — fingerprints each `Drift` finding (resource, drift type, field, and both values, hashed with sha256) and persists the set seen on the previous run to a small JSON file, so `tfdrift report --history-file PATH` can skip GitHub/Slack delivery on runs where nothing is new or changed, without touching the console report or exit status.

Design decisions worth remembering:

- Matching is by cloud resource ID, not Terraform address, because a live-only (unmanaged) resource has no Terraform address at all.
- The live snapshot format is a plain JSON contract (`{"resources": [{"resource_type", "id", "attributes"}]}`) decoupled from how it's produced. Phase 1 snapshots are hand-written/scripted fixtures; Phase 2 generates them from boto3 calls. Nothing downstream needs to know which.
- Attribute diffing compares whatever fields exist in both the Terraform and live attribute dicts, rather than a hardcoded per-type field list — so any resource type gets *some* drift detection (default `MEDIUM` risk) even before `risk.py` has tuned rules for it.
- Each `aws_scanner.scan_*` function takes a boto3 `Session` (or any object exposing a compatible `.client(service_name)`) as a parameter rather than constructing its own, so it can be unit tested with a mock session, without real AWS credentials or even boto3 installed.
- The GitHub reporter finds its target issue by a stable label (default `tfdrift-report`), not by title text or a hidden body marker, because a label survives the issue being renamed or reworded and is a single indexed filter (`GET /issues?labels=...`) rather than a client-side scan.
- Both reporters use `urllib` directly instead of `requests`/`httpx` so `pip install tfdrift` (no extras) is enough to use `tfdrift report` with Slack and/or GitHub — no new required dependency, matching how `aws_scanner` keeps boto3 optional.
- A drift fingerprint is derived from the finding's identity *and* its current values (not just resource+field), so a finding that's resolved and later recurs, or whose value changes again after being reported, is treated as new rather than permanently suppressed. History is rebuilt from the current drift set on every run (not merged additively), so resolved findings fall out of the file on their own.
- `--history-file` only gates *delivery* (GitHub issue / Slack post), never the console report or `--fail-on` exit status — a scheduled job still fails loudly on HIGH drift even on a run where delivery was skipped as a duplicate.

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

### Phase 4 — Scheduling & polish (this session)
- [x] `tfdrift.history`: fingerprints each `Drift` finding (sha256 over resource/drift-type/field/both values) and persists the previous run's fingerprint set to a JSON file.
- [x] `tfdrift report --history-file PATH`: when given, loads that file, skips GitHub issue / Slack delivery entirely on runs where every current finding was already recorded, and rewrites the file from the current drift set after every run (console report and `--fail-on` exit status are unaffected either way).
- [x] GitHub Actions scheduled workflow (`.github/workflows/drift-schedule.yml`) running `tfdrift scan | tfdrift report ... --history-file .tfdrift/history.json --github-issue ...` hourly (and on `workflow_dispatch`) against real AWS credentials via OIDC (`aws-actions/configure-aws-credentials`, no long-lived AWS keys in repo secrets), committing the updated history file back so dedup persists across runs. It's a template: the comments at the top of the file spell out what a user needs to fill in (an OIDC-trusted IAM role ARN, a real Terraform state path/fetch step, optional Slack webhook secret) since this repo has no real Terraform-managed AWS account of its own to point it at.
- [x] Manually ran `tfdrift report --history-file` for real three times in a row against the bundled fixtures (with a local Slack-webhook stub listening): first run delivers and records; second run (identical drift) skips delivery and says why; switching to the clean fixture empties the history file; switching back to the drifted fixture treats every finding as new again and delivers.
- [ ] Broader resource type coverage (e.g. `aws_lambda_function`, `aws_cloudfront_distribution`) — still left for a future session since it's additive, not blocking (same note as Phase 2).

## Resume point

Phase 4 is done: drift-history dedup (`tfdrift.history`, `tfdrift report --history-file`) and a template scheduled GitHub Actions workflow (`.github/workflows/drift-schedule.yml`) are both implemented and manually verified against the bundled fixtures. The only remaining item across the whole build plan is the additive one carried since Phase 2 — broader `aws_scanner` resource-type coverage beyond the current five types (`aws_security_group`, `aws_s3_bucket`, `aws_iam_role`, `aws_instance`, `aws_db_instance`), e.g. `aws_lambda_function` or `aws_cloudfront_distribution`. A future session can pick that up by adding a new `scan_*` function + risk rules + fixtures following the existing pattern in `aws_scanner.py`/`risk.py`; nothing else in the architecture needs to change for it.

STATUS: COMPLETE
