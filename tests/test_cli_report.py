import pytest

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
