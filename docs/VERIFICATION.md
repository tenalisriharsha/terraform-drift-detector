# Verification

Performed in a fresh clone outside the working repository (`git clone` of the
local working tree into `/tmp/tfdrift-verify/repo`), in a new Python 3.15
virtualenv, with no changes made to the project to force anything to pass.

Note: the working tree's HEAD (`e266142`) is on branch `night/2026-12-11` and
has not yet been pushed to the GitHub remote (`origin/main` is 6 commits
behind, at `8e53588`). To verify the project as it currently stands — including
the `--history-file` dedup feature the README documents — the clone was made
from the local working tree rather than from GitHub. A real first-time user
cloning `https://github.com/tenalisriharsha/terraform-drift-detector.git`
today would not yet see these commits.

## First-use check

Commands, run in order, exactly as in the README Quick Start:

1. `git clone <repo> repo` (local-tree equivalent of the documented GitHub URL, see note above) — expected: a working copy of the project; observed: cloned cleanly.
2. `cd repo` (README says `cd terraform-drift-detector`; only the directory name differs because of the clone target name) — expected/observed: directory contains the project files.
3. `python3 -m venv .venv && source .venv/bin/activate` — expected: a usable virtualenv; observed: created and activated without error (Python 3.15.2).
4. `pip install -e .` — expected: tfdrift installs with no errors; observed: built and installed `tfdrift-0.1.0` cleanly, no warnings besides a routine "pip has a newer version" notice.
5. `tfdrift diff examples/terraform.tfstate examples/live_resources.json` — expected: "runs entirely offline... prints a risk-grouped drift report. No AWS credentials are needed." Observed: ran with no AWS credentials set, printed "Drift detected: 5 finding(s)" grouped into `[HIGH] (3)`, `[MEDIUM] (1)`, `[LOW] (1)`, matching the resource names/fields described elsewhere in the README (security group ingress, S3 bucket ACL, IAM role tags, etc.). Exit code was 1 (drift found, default `--fail-on LOW`), which matches the exit-status behavior documented later in the Usage section.

Every one of these five steps matched the README exactly, with no undocumented step needed.

Optional AWS-account path from the Quick Start (`pip install -e '.[aws]'` then `tfdrift scan --region us-east-1 > live.json`): `pip install -e '.[aws]'` succeeded cleanly. Running `tfdrift scan` against a real AWS account is NOT_POSSIBLE here — only dummy AWS credentials exist in this environment and no real account scan may be attempted. As the closest real local equivalent, `tfdrift scan --region us-east-1` was run with dummy credentials and with no credentials at all; both failed with clear, documented-style errors (`error: boto3 is required...` with the extra not installed, and a real `AuthFailure` from AWS once the extra was installed and dummy credentials were supplied), consistent with the README's own screenshot of "scan command failing without AWS credentials configured."

Result: PASS

## Headline feature run

The project's headline feature is comparing a Terraform state file against a live resource snapshot and classifying every difference by risk. This was run for real, with no mocking of tfdrift's own code, against the bundled example files (the README's own recommended way to try it without an AWS account):

- `tfdrift parse examples/terraform.tfstate` — listed the 5 managed resources with their address/type/ID, as documented.
- `tfdrift diff examples/terraform.tfstate examples/live_resources.json` — produced the 5-finding, risk-grouped report (3 HIGH, 1 MEDIUM, 1 LOW) described above.
- `tfdrift diff examples/terraform.tfstate examples/live_resources.json --json` — produced equivalent findings as a JSON array.
- `tfdrift diff examples/terraform.tfstate examples/live_resources_matching.json` — printed "No drift detected. Live AWS state matches Terraform state." and exited 0, confirming the clean-diff path.
- `tfdrift diff examples/terraform.tfstate examples/live_resources.json --config examples/risk_overrides.json` — risk levels for two findings changed according to the override file, confirming `--config` is applied.
- `tfdrift diff examples/terraform.tfstate examples/live_resources.json --fail-on HIGH` — still reported all 5 findings (console output is unaffected by `--fail-on`; only the exit code gates on it), exit code 1 as HIGH-risk drift exists.
- `tfdrift scan --region us-east-1` without the `aws` extra installed failed with the documented `error: boto3 is required for 'tfdrift scan'...` message.
- With the `aws` extra installed and dummy credentials, `tfdrift scan --region us-east-1` made a real call to AWS's EC2 API and received a genuine `AuthFailure`, exercising the real boto3 integration without touching a real account.
- `tfdrift report examples/terraform.tfstate examples/live_resources.json --history-file <file> --slack-webhook-url http://127.0.0.1:8757/webhook`, run against a small local HTTP server standing in for a Slack incoming webhook (no external Slack account exists here, so this is the closest real local equivalent — a real HTTP POST over a real socket, not a mock of tfdrift's own reporter code): first run printed "Posted drift report to Slack" and the server logged exactly one real POST body; the identical second run printed "No new or changed drift since the last recorded run; skipping GitHub/Slack delivery" and the server's log confirmed zero additional POSTs — proving the `--history-file` dedup logic works end to end, not just in the printed message.
- `tfdrift report examples/terraform.tfstate examples/live_resources.json --github-issue someorg/somerepo` (no token given) failed fast with `error: --github-issue requires a token (--github-token or the GITHUB_TOKEN env var)`, matching the documented behavior and the README's own screenshot of this case.

Actually opening or updating a GitHub issue end-to-end is NOT_POSSIBLE in this run — it requires a real GitHub repository and a token with issue-write access, which this environment does not provide and which should not be created without the user's explicit involvement. Every other part of the headline feature, including the parts that make real network calls (AWS API, the local webhook stand-in), was exercised for real.

Result: PASS

## Test suite with development tools

The project documents only one dev dependency, the `dev` extra (`pytest>=7.0`); no linter or type checker is configured in `pyproject.toml` or run by `.github/workflows/ci.yml`, which itself runs only `pytest -q` plus a CLI smoke test.

- `pip install -e '.[dev]'` — installed `pytest-9.2.0` and its dependencies cleanly.
- `pytest -q` — expected: the project's test suite passes; observed: `192 passed in 7.60s`, no failures, no warnings.
- `tfdrift parse examples/terraform.tfstate` and `tfdrift diff examples/terraform.tfstate examples/live_resources.json` (the CI workflow's own smoke test step) — both ran successfully, matching their earlier output above.

Result: PASS
