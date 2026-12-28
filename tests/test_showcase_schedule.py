"""Workflow gates and artifact trust must evolve together."""

from pathlib import Path
from types import SimpleNamespace

import pytest
import yaml

from build_anatomy.ci.publish import trusted_run
from tests.test_ci import workflow_run


def guard(
    expression,
    *,
    event="schedule",
    branch="main",
    cancelled=False,
    native_only=False,
    assemble_only=False,
    python="success",
    native="success",
    inputs_result="success",
    workflow="Build Reports",
):
    # Evaluate this small subset of Actions expressions directly from the YAML;
    # specifically retain !cancelled(), which overrides the implicit success()
    # gate when a needed matrix failed or was deliberately skipped.
    expression = expression.replace("${{", "").replace("}}", "").strip()
    expression = expression.replace("&&", " and ").replace("||", " or ")
    expression = expression.replace("!cancelled()", str(not cancelled))
    expression = expression.replace("!inputs.", "not inputs.")
    expression = expression.replace("needs.build-report", "needs.python")
    expression = expression.replace("needs.native-report", "needs.native")
    return eval(
        expression,
        {"__builtins__": {}},
        {
            "github": SimpleNamespace(
                event_name=event,
                ref_name=branch,
                workflow=workflow,
                event=SimpleNamespace(
                    repository=SimpleNamespace(default_branch="main")
                ),
            ),
            "inputs": SimpleNamespace(
                native_demos=native_only, assemble_only=assemble_only
            ),
            "needs": SimpleNamespace(
                python=SimpleNamespace(result=python),
                native=SimpleNamespace(result=native),
                validate=SimpleNamespace(result=inputs_result),
            ),
        },
    )


def test_catalog_triggers_and_serialization():
    workflow = yaml.safe_load(Path(".github/workflows/build-reports.yml").read_text())
    triggers = workflow[True]  # PyYAML's YAML 1.1 interpretation of `on`.
    assert set(triggers) == {"schedule", "workflow_dispatch"}
    assert triggers["schedule"] == [{"cron": "23 4 * * 2"}]
    assert workflow["concurrency"]["cancel-in-progress"] is False
    jobs = workflow["jobs"]
    for event in ("schedule", "workflow_dispatch"):
        assert guard(jobs["build-report"]["if"], event=event)
        assert guard(jobs["native-report"]["if"], event=event)
        assert guard(jobs["deploy"]["if"], event=event, python="failure")
        assert not guard(jobs["deploy"]["if"], event=event, cancelled=True)
        assert not guard(jobs["deploy"]["if"], event=event, branch="feature")
    assert not guard(
        jobs["build-report"]["if"], event="workflow_dispatch", native_only=True
    )
    assert guard(
        jobs["deploy"]["if"],
        event="workflow_dispatch",
        native_only=True,
        python="skipped",
    )
    for event in ("push", "pull_request"):
        assert not guard(jobs["build-report"]["if"], event=event)
        assert not guard(jobs["native-report"]["if"], event=event)
        assert not guard(jobs["deploy"]["if"], event=event)
    publisher = yaml.safe_load(
        Path(".github/workflows/publish-reports.yml").read_text()
    )
    gate = publisher["jobs"]["assemble"]["if"]
    assert guard(gate)
    assert not guard(gate, workflow="Other")
    assert not guard(gate, branch="feature")


@pytest.mark.parametrize(
    "event", ["push", "workflow_dispatch", "schedule", "pull_request"]
)
@pytest.mark.parametrize(
    "workflow", ["build-reports.yml", "pr-reports.yml", "real-builds.yml"]
)
def test_events_are_scoped_to_expected_workflows(event, workflow):
    run = workflow_run(workflow) | {"event": event}
    expected = (workflow == "build-reports.yml" and event != "pull_request") or (
        workflow == "pr-reports.yml" and event == "workflow_dispatch"
    )
    assert trusted_run(run, "me/reports", "main", workflow) == expected


@pytest.mark.parametrize(
    "update",
    [
        {"conclusion": "cancelled"},
        {"head_branch": "feature"},
        {"head_repository": {"full_name": "other/reports"}},
        {"path": ".github/workflows/real-builds.yml"},
        {"status": "in_progress"},
    ],
)
def test_schedule_rejects_wrong_provenance(update):
    run = workflow_run("build-reports.yml") | {"event": "schedule"}
    assert trusted_run(run, "me/reports", "main", "build-reports.yml")
    assert not trusted_run(run | update, "me/reports", "main", "build-reports.yml")
