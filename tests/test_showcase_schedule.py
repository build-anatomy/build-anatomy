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
        " ".join(expression.split()),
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


def test_assembly_only_skipped_needs_and_invalid_modes(tmp_path):
    import os
    import subprocess

    workflow = yaml.safe_load(Path(".github/workflows/build-reports.yml").read_text())
    jobs = workflow["jobs"]
    inputs = workflow[True]["workflow_dispatch"]["inputs"]
    assert inputs["assemble_only"]["default"] is False
    assert set(jobs["deploy"]["needs"]) == {"validate", "build-report", "native-report"}
    for native_only in (False, True):
        result = subprocess.run(
            ["bash", "-e", "-c", jobs["validate"]["steps"][0]["run"]],
            env={
                **os.environ,
                "NATIVE_ONLY": str(native_only).lower(),
                "ASSEMBLE_ONLY": "true",
            },
            capture_output=True,
            text=True,
        )
        assert result.returncode == int(native_only)
    args = dict(
        event="workflow_dispatch",
        assemble_only=True,
        python="skipped",
        native="skipped",
    )
    assert not guard(jobs["build-report"]["if"], **args)
    assert not guard(jobs["native-report"]["if"], **args)
    assert guard(jobs["deploy"]["if"], **args)
    assert not guard(jobs["deploy"]["if"], **args, cancelled=True)
    assert not guard(jobs["deploy"]["if"], **args, inputs_result="failure")
    assert not guard(jobs["deploy"]["if"], **args, branch="feature")
    assert not guard(
        jobs["deploy"]["if"],
        event="workflow_dispatch",
        python="skipped",
        native="skipped",
    )


def test_complete_assembly_uses_retained_html_without_building(tmp_path, monkeypatch):
    import json
    import zipfile
    import build_anatomy.ci.publish as publisher
    from tests.test_native_catalog import native_manifest

    monkeypatch.setattr(publisher, "PYTHON_SHOWCASE", ())
    monkeypatch.setattr(publisher, "NATIVE_SHOWCASE", ("ninja",))

    class Client:
        repository = "me/reports"
        channels = ("release", "dev")

        def repo_get(self, path):
            return (
                workflow_run("build-reports.yml") | {"event": "schedule"}
                if path
                else {"default_branch": "main"}
            )

        def pages(self, *args):
            return [
                dict(
                    id=i,
                    name=f"native-ninja-{c}-report",
                    expired=False,
                    workflow_run={"id": 42},
                    created_at="2026-01-01T00:00:00Z",
                )
                for i, c in enumerate(self.channels)
            ]

        def download_artifact(self, i, path):
            with zipfile.ZipFile(path, "w") as z:
                z.writestr("index.html", "existing HTML, not rerendered")
                z.writestr(
                    "report-manifest.json",
                    json.dumps(native_manifest("ninja", channel=self.channels[i])),
                )

    client = Client()
    publisher.publish(
        client, tmp_path / "complete", require_complete_catalog=True, current_run_id=99
    )
    assert (
        tmp_path / "complete/native/ninja/dev/index.html"
    ).read_text() == "existing HTML, not rerendered"
    summary = json.loads((tmp_path / "complete/publication-summary.json").read_text())
    assert not summary["missing"]
    assert len(summary["stale"]) == 2
    assert {r["selection"] for r in summary["reports"]} == {"retained report"}
    client.channels = ("release",)
    with pytest.raises(ValueError, match="Run a full Build Reports refresh first"):
        publisher.publish(
            client, tmp_path / "incomplete", require_complete_catalog=True
        )
    assert not (tmp_path / "incomplete/index.html").exists()
    publisher.publish(
        client, tmp_path / "partial"
    )  # Full build partial-failure fallback remains valid.
    client.channels = ()
    with pytest.raises(ValueError, match="empty catalog"):
        publisher.publish(client, tmp_path / "empty", require_complete_catalog=True)


def test_catalog_job_summary_distinguishes_report_failure(tmp_path):
    import json
    from tools.catalog_summary import summarize

    output = tmp_path / "package-release"
    output.mkdir()
    (output / "metadata.json").write_text(json.dumps({"status": "success"}))
    (output / "stage-timings.json").write_text(json.dumps({"wheel_s": 12.345}))
    # Build success alone isn't report success: use the workflow's completion flag.
    text = summarize([output], "")
    assert "failed; retained report may be reused" in text and "12.3" in text
    assert "report generated" in summarize([output], "release=success\n")


def test_ci_costs_distinguish_overlap_cancellation_and_skips():
    from tools.ci_costs import measure

    run = dict(
        id=1,
        event="pull_request",
        name="Real Builds",
        status="completed",
        conclusion="cancelled",
    )
    jobs = [
        dict(
            name="a",
            started_at="2026-12-28T00:00:00Z",
            completed_at="2026-12-28T00:01:00Z",
            conclusion="success",
        ),
        dict(
            name="b",
            started_at="2026-12-28T00:00:30Z",
            completed_at="2026-12-28T00:01:30Z",
            conclusion="cancelled",
        ),
        dict(name="c", started_at=None, completed_at=None, conclusion="skipped"),
    ]
    data = measure(run, jobs)
    assert data["summed_runner_minutes"] == 2
    assert data["elapsed_job_span_minutes"] == 1.5
    assert len(data["jobs"]) == 2
