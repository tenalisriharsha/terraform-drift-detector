import json

import pytest

from tfdrift import history
from tfdrift.cli import main
from tfdrift.reporters import github, slack


def test_report_with_no_reporters_behaves_like_diff(examples_dir, monkeypatch, capsys):
    monkeypatch.delenv("GITHUB_TOKEN", raising=False)
    monkeypatch.delenv("SLACK_WEBHOOK_URL", raising=False)

    exit_code = main(
        ["report", str(examples_dir / "terraform.tfstate"), str(examples_dir / "live_resources.json")]
    )
    captured = capsys.readouterr()

    assert exit_code == 1
    assert "Drift detected: 5 finding(s)" in captured.out
    assert captured.err == ""


def test_report_with_no_drift_and_no_reporters_exits_zero(examples_dir, monkeypatch, capsys):
    monkeypatch.delenv("GITHUB_TOKEN", raising=False)
    monkeypatch.delenv("SLACK_WEBHOOK_URL", raising=False)

    exit_code = main(
        [
            "report",
            str(examples_dir / "terraform.tfstate"),
            str(examples_dir / "live_resources_matching.json"),
        ]
    )
    out = capsys.readouterr().out

    assert exit_code == 0
    assert "No drift detected" in out


def test_report_missing_statefile_errors_with_exit_code_2(examples_dir, capsys):
    exit_code = main(["report", "does/not/exist.tfstate", str(examples_dir / "live_resources.json")])
    assert exit_code == 2
    assert "error:" in capsys.readouterr().err


# --- GitHub delivery --------------------------------------------------------


def test_report_github_issue_without_any_token_errors_with_exit_code_2(examples_dir, monkeypatch, capsys):
    monkeypatch.delenv("GITHUB_TOKEN", raising=False)

    exit_code = main(
        [
            "report",
            str(examples_dir / "terraform.tfstate"),
            str(examples_dir / "live_resources.json"),
            "--github-issue",
            "owner/repo",
        ]
    )
    err = capsys.readouterr().err

    assert exit_code == 2
    assert "error:" in err
    assert "--github-token" in err
    assert "GITHUB_TOKEN" in err


def test_report_github_issue_success_prints_action_and_url(examples_dir, monkeypatch, capsys):
    def fake_upsert(repo, drifts, *, token, label):
        assert repo == "owner/repo"
        assert token == "tok-123"
        assert label == github.DEFAULT_LABEL
        return {"tfdrift_action": "created", "html_url": "https://github.com/owner/repo/issues/42"}

    monkeypatch.setattr(github, "upsert_drift_issue", fake_upsert)

    exit_code = main(
        [
            "report",
            str(examples_dir / "terraform.tfstate"),
            str(examples_dir / "live_resources.json"),
            "--github-issue",
            "owner/repo",
            "--github-token",
            "tok-123",
        ]
    )
    err = capsys.readouterr().err

    assert exit_code == 1  # drift present, default --fail-on LOW still gates the exit code
    assert "GitHub issue created: https://github.com/owner/repo/issues/42" in err


def test_report_github_issue_picks_up_token_from_env_var(examples_dir, monkeypatch, capsys):
    monkeypatch.setenv("GITHUB_TOKEN", "env-token")
    captured_tokens = []

    def fake_upsert(repo, drifts, *, token, label):
        captured_tokens.append(token)
        return {"tfdrift_action": "created", "html_url": "https://example/issues/1"}

    monkeypatch.setattr(github, "upsert_drift_issue", fake_upsert)

    main(
        [
            "report",
            str(examples_dir / "terraform.tfstate"),
            str(examples_dir / "live_resources.json"),
            "--github-issue",
            "owner/repo",
        ]
    )
    capsys.readouterr()

    assert captured_tokens == ["env-token"]


def test_report_github_issue_passes_custom_label_through(examples_dir, monkeypatch, capsys):
    captured_labels = []

    def fake_upsert(repo, drifts, *, token, label):
        captured_labels.append(label)
        return {"tfdrift_action": "created", "html_url": "https://example/issues/1"}

    monkeypatch.setattr(github, "upsert_drift_issue", fake_upsert)

    main(
        [
            "report",
            str(examples_dir / "terraform.tfstate"),
            str(examples_dir / "live_resources.json"),
            "--github-issue",
            "owner/repo",
            "--github-token",
            "tok",
            "--github-label",
            "infra-drift",
        ]
    )
    capsys.readouterr()

    assert captured_labels == ["infra-drift"]


def test_report_github_reporter_error_exits_with_code_2(examples_dir, monkeypatch, capsys):
    def fake_upsert(*args, **kwargs):
        raise github.GithubReporterError("GitHub API POST ... failed: 401 Bad credentials")

    monkeypatch.setattr(github, "upsert_drift_issue", fake_upsert)

    exit_code = main(
        [
            "report",
            str(examples_dir / "terraform.tfstate"),
            str(examples_dir / "live_resources.json"),
            "--github-issue",
            "owner/repo",
            "--github-token",
            "bad-token",
        ]
    )
    err = capsys.readouterr().err

    assert exit_code == 2
    assert "error:" in err
    assert "401" in err


# --- Slack delivery ----------------------------------------------------------


def test_report_slack_webhook_success_prints_confirmation(examples_dir, monkeypatch, capsys):
    captured = []

    def fake_post(webhook_url, drifts):
        captured.append((webhook_url, drifts))

    monkeypatch.setattr(slack, "post_drift_report", fake_post)

    exit_code = main(
        [
            "report",
            str(examples_dir / "terraform.tfstate"),
            str(examples_dir / "live_resources.json"),
            "--slack-webhook-url",
            "https://hooks.slack.test/services/T0/B0/XXXX",
        ]
    )
    err = capsys.readouterr().err

    assert exit_code == 1
    assert "Posted drift report to Slack" in err
    assert captured[0][0] == "https://hooks.slack.test/services/T0/B0/XXXX"
    assert len(captured[0][1]) == 5


def test_report_slack_webhook_picks_up_url_from_env_var(examples_dir, monkeypatch, capsys):
    monkeypatch.setenv("SLACK_WEBHOOK_URL", "https://hooks.slack.test/env-url")
    captured = []

    monkeypatch.setattr(slack, "post_drift_report", lambda url, drifts: captured.append(url))

    main(["report", str(examples_dir / "terraform.tfstate"), str(examples_dir / "live_resources.json")])
    capsys.readouterr()

    assert captured == ["https://hooks.slack.test/env-url"]


def test_report_slack_reporter_error_exits_with_code_2(examples_dir, monkeypatch, capsys):
    def fake_post(webhook_url, drifts):
        raise slack.SlackReporterError("Slack webhook failed: 500 oops")

    monkeypatch.setattr(slack, "post_drift_report", fake_post)

    exit_code = main(
        [
            "report",
            str(examples_dir / "terraform.tfstate"),
            str(examples_dir / "live_resources.json"),
            "--slack-webhook-url",
            "https://hooks.slack.test/services/T0/B0/XXXX",
        ]
    )
    err = capsys.readouterr().err

    assert exit_code == 2
    assert "error:" in err
    assert "500" in err


def test_report_delivers_to_both_github_and_slack_when_both_given(examples_dir, monkeypatch, capsys):
    monkeypatch.setattr(
        github,
        "upsert_drift_issue",
        lambda *a, **k: {"tfdrift_action": "updated", "html_url": "https://example/issues/9"},
    )
    slack_calls = []
    monkeypatch.setattr(slack, "post_drift_report", lambda url, drifts: slack_calls.append(url))

    exit_code = main(
        [
            "report",
            str(examples_dir / "terraform.tfstate"),
            str(examples_dir / "live_resources.json"),
            "--github-issue",
            "owner/repo",
            "--github-token",
            "tok",
            "--slack-webhook-url",
            "https://hooks.slack.test/services/T0/B0/XXXX",
        ]
    )
    err = capsys.readouterr().err

    assert exit_code == 1
    assert "GitHub issue updated: https://example/issues/9" in err
    assert "Posted drift report to Slack" in err
    assert slack_calls == ["https://hooks.slack.test/services/T0/B0/XXXX"]


def test_report_fail_on_gates_exit_code_even_when_reporters_succeed(examples_dir, monkeypatch, capsys):
    monkeypatch.setattr(slack, "post_drift_report", lambda url, drifts: None)

    exit_code = main(
        [
            "report",
            str(examples_dir / "terraform.tfstate"),
            str(examples_dir / "live_resources.json"),
            "--slack-webhook-url",
            "https://hooks.slack.test/services/T0/B0/XXXX",
            "--fail-on",
            "HIGH",
        ]
    )
    capsys.readouterr()

    assert exit_code == 1  # 3 HIGH findings in the bundled fixture


# --- History-file dedup -------------------------------------------------------


def test_report_history_file_first_run_delivers_and_creates_file(examples_dir, monkeypatch, tmp_path, capsys):
    slack_calls = []
    monkeypatch.setattr(slack, "post_drift_report", lambda url, drifts: slack_calls.append(drifts))
    history_file = tmp_path / "history.json"

    exit_code = main(
        [
            "report",
            str(examples_dir / "terraform.tfstate"),
            str(examples_dir / "live_resources.json"),
            "--slack-webhook-url",
            "https://hooks.slack.test/services/T0/B0/XXXX",
            "--history-file",
            str(history_file),
        ]
    )
    err = capsys.readouterr().err

    assert exit_code == 1
    assert "Posted drift report to Slack" in err
    assert len(slack_calls) == 1
    assert history_file.exists()
    raw = json.loads(history_file.read_text())
    assert len(raw["fingerprints"]) == 5  # one per finding in the bundled fixture


def test_report_history_file_second_run_with_same_drift_skips_delivery(
    examples_dir, monkeypatch, tmp_path, capsys
):
    slack_calls = []
    monkeypatch.setattr(slack, "post_drift_report", lambda url, drifts: slack_calls.append(drifts))
    history_file = tmp_path / "history.json"
    args = [
        "report",
        str(examples_dir / "terraform.tfstate"),
        str(examples_dir / "live_resources.json"),
        "--slack-webhook-url",
        "https://hooks.slack.test/services/T0/B0/XXXX",
        "--history-file",
        str(history_file),
    ]

    first_exit = main(args)
    capsys.readouterr()
    second_exit = main(args)
    second_err = capsys.readouterr().err

    assert first_exit == 1
    assert second_exit == 1  # --fail-on exit status is unaffected by delivery being skipped
    assert len(slack_calls) == 1  # not called a second time
    assert "No new or changed drift since the last recorded run" in second_err
    assert "skipping GitHub/Slack delivery" in second_err


def test_report_history_file_second_run_still_prints_full_console_report(
    examples_dir, monkeypatch, tmp_path, capsys
):
    monkeypatch.setattr(slack, "post_drift_report", lambda url, drifts: None)
    history_file = tmp_path / "history.json"
    args = [
        "report",
        str(examples_dir / "terraform.tfstate"),
        str(examples_dir / "live_resources.json"),
        "--slack-webhook-url",
        "https://hooks.slack.test/services/T0/B0/XXXX",
        "--history-file",
        str(history_file),
    ]

    main(args)
    capsys.readouterr()
    main(args)
    second_out = capsys.readouterr().out

    assert "Drift detected: 5 finding(s)" in second_out
    assert "[HIGH] (3)" in second_out


def test_report_history_file_emptied_when_drift_resolved(examples_dir, monkeypatch, tmp_path, capsys):
    monkeypatch.setattr(slack, "post_drift_report", lambda url, drifts: None)
    history_file = tmp_path / "history.json"

    main(
        [
            "report",
            str(examples_dir / "terraform.tfstate"),
            str(examples_dir / "live_resources.json"),
            "--slack-webhook-url",
            "https://hooks.slack.test/services/T0/B0/XXXX",
            "--history-file",
            str(history_file),
        ]
    )
    capsys.readouterr()

    exit_code = main(
        [
            "report",
            str(examples_dir / "terraform.tfstate"),
            str(examples_dir / "live_resources_matching.json"),
            "--slack-webhook-url",
            "https://hooks.slack.test/services/T0/B0/XXXX",
            "--history-file",
            str(history_file),
        ]
    )
    capsys.readouterr()

    assert exit_code == 0
    raw = json.loads(history_file.read_text())
    assert raw["fingerprints"] == {}


def test_report_history_file_recurring_drift_treated_as_new_again(
    examples_dir, monkeypatch, tmp_path, capsys
):
    """A finding that disappears (fixture goes clean) and later reappears
    with the same values must be delivered again, not silently suppressed
    forever -- per the behavior documented in README.md and PROGRESS.md."""
    slack_calls = []
    monkeypatch.setattr(slack, "post_drift_report", lambda url, drifts: slack_calls.append(drifts))
    history_file = tmp_path / "history.json"
    drifted_args = [
        "report",
        str(examples_dir / "terraform.tfstate"),
        str(examples_dir / "live_resources.json"),
        "--slack-webhook-url",
        "https://hooks.slack.test/services/T0/B0/XXXX",
        "--history-file",
        str(history_file),
    ]
    clean_args = [
        "report",
        str(examples_dir / "terraform.tfstate"),
        str(examples_dir / "live_resources_matching.json"),
        "--slack-webhook-url",
        "https://hooks.slack.test/services/T0/B0/XXXX",
        "--history-file",
        str(history_file),
    ]

    main(drifted_args)  # 1: delivers
    capsys.readouterr()
    main(drifted_args)  # 2: dedup, skipped
    capsys.readouterr()
    main(clean_args)  # 3: nothing to report, history emptied
    capsys.readouterr()
    main(drifted_args)  # 4: same drift as run 1, but history is empty -> new again
    capsys.readouterr()

    assert len(slack_calls) == 2


def test_report_history_file_value_change_is_treated_as_new(examples_dir, monkeypatch, tmp_path, capsys):
    slack_calls = []
    monkeypatch.setattr(slack, "post_drift_report", lambda url, drifts: slack_calls.append(drifts))
    history_file = tmp_path / "history.json"

    main(
        [
            "report",
            str(examples_dir / "terraform.tfstate"),
            str(examples_dir / "live_resources.json"),
            "--slack-webhook-url",
            "https://hooks.slack.test/services/T0/B0/XXXX",
            "--history-file",
            str(history_file),
        ]
    )
    capsys.readouterr()

    # Hand-edit history to claim one finding had a different live_value than
    # it actually currently has, simulating "value changed again" rather
    # than re-running the scanner against a third fixture.
    raw = json.loads(history_file.read_text())
    tampered = {f"not-a-real-fingerprint-{i}": v for i, v in enumerate(raw["fingerprints"].values())}
    history_file.write_text(json.dumps({"fingerprints": tampered}))

    exit_code = main(
        [
            "report",
            str(examples_dir / "terraform.tfstate"),
            str(examples_dir / "live_resources.json"),
            "--slack-webhook-url",
            "https://hooks.slack.test/services/T0/B0/XXXX",
            "--history-file",
            str(history_file),
        ]
    )
    capsys.readouterr()

    assert exit_code == 1
    assert len(slack_calls) == 2  # none of the tampered fingerprints match -> treated as all-new


def test_report_history_file_malformed_json_errors_with_exit_code_2(examples_dir, tmp_path, capsys):
    history_file = tmp_path / "history.json"
    history_file.write_text("{not valid json")

    exit_code = main(
        [
            "report",
            str(examples_dir / "terraform.tfstate"),
            str(examples_dir / "live_resources.json"),
            "--history-file",
            str(history_file),
        ]
    )
    err = capsys.readouterr().err

    assert exit_code == 2
    assert "error:" in err


def test_report_without_history_file_delivers_every_run_and_writes_no_file(
    examples_dir, monkeypatch, tmp_path, capsys
):
    """Regression guard for the documented fallback: omitting --history-file
    must behave exactly as it did before the flag existed."""
    slack_calls = []
    monkeypatch.setattr(slack, "post_drift_report", lambda url, drifts: slack_calls.append(drifts))
    history_file = tmp_path / "history.json"
    args = [
        "report",
        str(examples_dir / "terraform.tfstate"),
        str(examples_dir / "live_resources.json"),
        "--slack-webhook-url",
        "https://hooks.slack.test/services/T0/B0/XXXX",
    ]

    main(args)
    capsys.readouterr()
    main(args)
    capsys.readouterr()

    assert len(slack_calls) == 2
    assert not history_file.exists()


def test_report_history_file_parent_directory_is_created_on_first_run(
    examples_dir, monkeypatch, tmp_path, capsys
):
    """Headline scenario for the shipped scheduled workflow
    (.github/workflows/drift-schedule.yml): it points --history-file at
    '.tfdrift/history.json' and documents that '.tfdrift/ is git-ignored by
    default', meaning that directory does not exist on a fresh checkout.
    README.md and PROGRESS.md both promise the history file 'is created if
    it doesn't exist' on first use -- that has to include its parent
    directory, or the very first scheduled run crashes.
    """
    monkeypatch.setattr(slack, "post_drift_report", lambda url, drifts: None)
    history_file = tmp_path / ".tfdrift" / "history.json"

    exit_code = main(
        [
            "report",
            str(examples_dir / "terraform.tfstate"),
            str(examples_dir / "live_resources.json"),
            "--slack-webhook-url",
            "https://hooks.slack.test/services/T0/B0/XXXX",
            "--history-file",
            str(history_file),
        ]
    )
    capsys.readouterr()

    assert exit_code in (0, 1, 2)  # must not raise an unhandled exception
    assert history_file.exists()


# --- End-to-end: real HTTP, none of tfdrift's own modules mocked -------------


def test_report_end_to_end_posts_real_http_request_to_slack_webhook(
    examples_dir, http_stub_server, capsys
):
    """Headline workflow from the README: 'tfdrift report ... --slack-webhook-url ...'.

    Runs cli/differ/risk/reporters.slack/reporters.format for real; the only
    thing replaced is the network destination, pointed at a local stub
    server instead of a real Slack workspace.
    """
    base_url, received = http_stub_server([(200, "ok")])

    exit_code = main(
        [
            "report",
            str(examples_dir / "terraform.tfstate"),
            str(examples_dir / "live_resources.json"),
            "--slack-webhook-url",
            f"{base_url}/services/T000/B000/XXXX",
        ]
    )
    err = capsys.readouterr().err

    assert exit_code == 1
    assert "Posted drift report to Slack" in err
    assert len(received) == 1
    assert received[0]["path"] == "/services/T000/B000/XXXX"
    assert "*Drift detected: 5 finding(s)*" in received[0]["body"]["text"]


def test_report_end_to_end_github_create_then_update_across_two_runs(
    examples_dir, monkeypatch, http_stub_server, capsys
):
    """Headline workflow from the README: repeated 'tfdrift report --github-issue'
    runs update the same issue instead of opening duplicates. Runs
    cli/differ/risk/reporters.github/reporters.format for real against a
    local stub GitHub API; only the API host is redirected."""

    base_url, received = http_stub_server(
        [
            (200, []),  # first run: no existing issue
            (201, {"number": 42, "html_url": "https://github.test/owner/repo/issues/42"}),
            (200, [{"number": 42, "html_url": "https://github.test/owner/repo/issues/42"}]),
            (200, {"number": 42, "html_url": "https://github.test/owner/repo/issues/42"}),
        ]
    )
    monkeypatch.setattr(github, "API_ROOT", base_url)

    first_exit = main(
        [
            "report",
            str(examples_dir / "terraform.tfstate"),
            str(examples_dir / "live_resources.json"),
            "--github-issue",
            "owner/repo",
            "--github-token",
            "tok-123",
        ]
    )
    first_err = capsys.readouterr().err

    second_exit = main(
        [
            "report",
            str(examples_dir / "terraform.tfstate"),
            str(examples_dir / "live_resources.json"),
            "--github-issue",
            "owner/repo",
            "--github-token",
            "tok-123",
        ]
    )
    second_err = capsys.readouterr().err

    assert first_exit == 1
    assert second_exit == 1
    assert "GitHub issue created: https://github.test/owner/repo/issues/42" in first_err
    assert "GitHub issue updated: https://github.test/owner/repo/issues/42" in second_err
    assert len(received) == 4
    assert [r["method"] for r in received] == ["GET", "POST", "GET", "PATCH"]
    # Both runs target the same issue number -- no duplicate was opened.
    assert received[1]["method"] == "POST"
    assert received[3]["path"] == "/repos/owner/repo/issues/42"


def test_report_history_file_end_to_end_second_run_sends_no_http_request(
    examples_dir, tmp_path, http_stub_server, capsys
):
    """Headline workflow from README.md/PROGRESS.md: a scheduled job using
    --history-file must not re-post to Slack on a run where nothing
    changed. Runs cli/differ/risk/history/reporters.slack/reporters.format
    for real against a local stub server; a second HTTP request arriving
    at all is the failure signature this test guards against."""
    base_url, received = http_stub_server([(200, "ok")])
    history_file = tmp_path / "history.json"
    args = [
        "report",
        str(examples_dir / "terraform.tfstate"),
        str(examples_dir / "live_resources.json"),
        "--slack-webhook-url",
        f"{base_url}/services/T000/B000/XXXX",
        "--history-file",
        str(history_file),
    ]

    first_exit = main(args)
    first_err = capsys.readouterr().err
    second_exit = main(args)
    second_err = capsys.readouterr().err

    assert first_exit == 1
    assert second_exit == 1
    assert "Posted drift report to Slack" in first_err
    assert "No new or changed drift" in second_err
    assert "Posted drift report to Slack" not in second_err
    assert len(received) == 1  # the webhook stub only ever saw the first run's POST
