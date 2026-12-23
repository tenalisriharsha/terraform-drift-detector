"""The scheduled drift workflow must not fail every hour before AWS is set up."""

import os
import subprocess
from pathlib import Path

import pytest
import yaml

WORKFLOW = Path(__file__).parents[1] / ".github" / "workflows" / "drift-schedule.yml"
GATE = "steps.setup.outputs.ready == 'true'"


def _steps():
    return yaml.safe_load(WORKFLOW.read_text())["jobs"]["drift"]["steps"]


@pytest.mark.parametrize(
    "role_arn, ready",
    [("", "false"), ("arn:aws:iam::123456789012:role/drift", "true")],
)
def test_setup_step_reports_whether_a_role_is_configured(tmp_path, role_arn, ready):
    step = _steps()[0]
    assert step["id"] == "setup"
    output = tmp_path / "output"
    env = {**os.environ, "ROLE_ARN": role_arn, "GITHUB_OUTPUT": str(output)}

    subprocess.run(["bash", "-eo", "pipefail", "-c", step["run"]], env=env, check=True)

    assert output.read_text().strip() == f"ready={ready}"


def test_every_later_step_waits_for_the_setup_check():
    assert [step.get("if") for step in _steps()[1:]] == [GATE] * (len(_steps()) - 1)
