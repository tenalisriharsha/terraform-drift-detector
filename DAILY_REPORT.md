# Daily Report — tfdrift

Summary of what was built across the project's build sessions, the final state of the test suite, known limitations, and ideas for future work. Phase-by-phase history with more detail lives in [PROGRESS.md](PROGRESS.md); this file is the one-time wrap-up.

## What was built

**Phase 1 — Foundations.** Project scaffold (`pyproject.toml`, src layout, console script, CI), the core data model (`Resource`, `Drift`, `RiskLevel`, `DriftType`), a Terraform state parser (state format v4), a live-AWS-snapshot JSON parser decoupled from how the snapshot is produced, a diff engine that matches resources by cloud ID and classifies differences as `MODIFIED`/`UNMANAGED`/`MISSING`, a risk classifier with built-in rules for security groups/S3/IAM roles/EC2/RDS plus JSON risk-override files, and the `tfdrift parse`/`tfdrift diff` CLI commands.

**Phase 2 — AWS live scanner.** `tfdrift.aws_scanner`: boto3-based collectors for the same five resource types, each taking an injectable session so they're testable without real credentials. boto3 was made an optional dependency (`pip install 'tfdrift[aws]'`) so the rest of the tool keeps working without it. Added `tfdrift scan`, with pagination, region/profile handling, and a clear error when boto3 isn't installed. `diff`'s `livefile` argument accepts `-` so `tfdrift scan | tfdrift diff state.tfstate -` works.

**Phase 3 — Reporters & delivery.** Shared Markdown/Slack-mrkdwn formatting (`tfdrift.reporters.format`), a GitHub issue reporter that finds its target by a stable label so repeated runs update instead of duplicate (`tfdrift.reporters.github`), a Slack incoming-webhook reporter (`tfdrift.reporters.slack`), both using only `urllib` so no new required dependency, and the `tfdrift report` command tying diff + both reporters together behind independent opt-in flags.

**Phase 4 — Scheduling & polish.** `tfdrift.history` fingerprints each drift finding (resource, drift type, field, and both values) and persists the previous run's fingerprint set to a JSON file; `tfdrift report --history-file PATH` uses it to skip GitHub/Slack delivery on runs where nothing is new or changed, without affecting the console report or `--fail-on` exit status. Added a template GitHub Actions scheduled workflow (`.github/workflows/drift-schedule.yml`) that runs `tfdrift scan | tfdrift report` hourly against AWS credentials obtained via OIDC, with the history file committed back between runs.

## Test results

162 tests passing (`pytest -q`), covering every module: state/live parsing, the diff engine, risk classification and config overrides, the AWS scanner (via injected mock sessions, no real AWS calls), both reporters (via local stub HTTP servers, no real network calls in CI), and every CLI command end-to-end. Verified independently in a fresh clone + fresh virtualenv following the README's quick start word for word, and with `pip install -e '.[dev]'` followed by the full suite.

Beyond the automated suite, every CLI command and flag combination was run for real at least once during development: `scan` with and without boto3 installed and with credentials deliberately unset, `report`'s GitHub create-then-update flow against a local stub GitHub API, a real HTTP POST to a local Slack-webhook stub, and the `--history-file` dedup flow run three times in a row (first run delivers, second run skips, clearing drift empties history, drift reappearing is treated as new again).

## Known limitations

- Scanning covers five resource types (`aws_security_group`, `aws_s3_bucket`, `aws_iam_role`, `aws_instance`, `aws_db_instance`) — any other Terraform resource type still gets generic field-by-field diffing at a default `MEDIUM` risk, but without a tuned risk table or a scanner to source live data for it automatically.
- The scheduled workflow (`.github/workflows/drift-schedule.yml`) is a template: it needs a real Terraform state path (or a step to pull one from a backend) and an OIDC-trusted IAM role filled in per repository before it will run.
- Drift history is a flat JSON file keyed by content hash, not a database — fine for a single repo's schedule, but it isn't built for high finding volume or multi-environment fan-out without one history file per environment.
- No pagination/rate-limit backoff beyond what boto3 and the GitHub API already provide; a very large AWS account or a rapid run cadence could hit API throttling that isn't specially handled.

## Future ideas

- Broader resource type coverage (`aws_lambda_function`, `aws_cloudfront_distribution`, `aws_dynamodb_table`, etc.), following the existing `scan_*` + risk-table pattern.
- A `tfdrift history show`/`prune` command to inspect or manually clear the dedup file instead of only deleting it by hand.
- Multi-cloud support (GCP/Azure) behind the same live-snapshot JSON contract, which was deliberately kept provider-agnostic from Phase 1.
- A richer GitHub issue body (collapsible per-resource sections, a trend line of drift count over time) instead of one flat Markdown report.
