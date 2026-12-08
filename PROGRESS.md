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
- `cli.py` — `tfdrift parse` and `tfdrift diff` commands; `diff` exits non-zero when drift at or above `--fail-on` is found, so it can gate a pipeline.
- `reporters/` (Phase 3) — will hold the Slack and GitHub issue formatters/senders.

Design decisions worth remembering:

- Matching is by cloud resource ID, not Terraform address, because a live-only (unmanaged) resource has no Terraform address at all.
- The live snapshot format is a plain JSON contract (`{"resources": [{"resource_type", "id", "attributes"}]}`) decoupled from how it's produced. Phase 1 snapshots are hand-written/scripted fixtures; Phase 2 generates them from boto3 calls. Nothing downstream needs to know which.
- Attribute diffing compares whatever fields exist in both the Terraform and live attribute dicts, rather than a hardcoded per-type field list — so any resource type gets *some* drift detection (default `MEDIUM` risk) even before `risk.py` has tuned rules for it.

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

### Phase 2 — AWS live scanner (next session)
- [ ] `tfdrift.aws_scanner`: boto3-based collectors for `aws_security_group`, `aws_s3_bucket`, `aws_iam_role`, `aws_instance`, `aws_db_instance` that emit the same live-snapshot JSON shape `tfdrift.live` already consumes.
- [ ] `tfdrift scan` CLI command: scan AWS directly and either write a snapshot file or pipe straight into `diff`.
- [ ] AWS credential/region handling (profile, env vars, assumed role) and pagination for accounts with many resources.
- [ ] Expand resource type coverage as scanners are added (e.g. `aws_lambda_function`, `aws_cloudfront_distribution`).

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

Start Phase 2 by writing `src/tfdrift/aws_scanner.py`. The target output shape is already defined and tested end-to-end by `tfdrift.live.parse_live` — each scanner function just needs to return `list[dict]` matching the `{"resource_type", "id", "attributes"}` shape in `examples/live_resources.json`, so the existing `diff` command works against real AWS data with no changes to `differ.py` or `risk.py`.

STATUS: IN_PROGRESS
