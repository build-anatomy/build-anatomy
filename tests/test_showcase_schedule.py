"""Workflow gates and artifact trust must evolve together."""

from pathlib import Path
from types import SimpleNamespace

import pytest
import yaml

from build_anatomy.ci.publish import trusted_run
from tests.test_ci import workflow_run


def guard(expression, *, event="push", branch="main", native_only=False, workflow="CI"):
    # Exercise the actual workflow conditions: PR validation and report builds
    # must never acquire publication privileges.
    expression = expression.replace("${{", "").replace("}}", "").strip()
    expression = expression.replace("&&", " and ").replace("||", " or ")
    expression = expression.replace("!inputs.", "not inputs.")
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
            "inputs": SimpleNamespace(native_demos=native_only),
        },
    )


def test_catalog_builds_do_not_publish():
    workflow = yaml.safe_load(Path(".github/workflows/build-reports.yml").read_text())
    jobs = workflow["jobs"]
    for event in ("schedule", "workflow_dispatch"):
        for name in ("build-report", "native-report"):
            assert guard(jobs[name]["if"], event=event)
            assert not guard(jobs[name]["if"], event=event, branch="feature")
    assert not guard(
        jobs["build-report"]["if"], event="workflow_dispatch", native_only=True
    )
    assert guard(
        jobs["native-report"]["if"], event="workflow_dispatch", native_only=True
    )
    for event in ("push", "pull_request"):
        for name in ("build-report", "native-report"):
            assert not guard(jobs[name]["if"], event=event)
    for filename in ("build-reports.yml", "pr-reports.yml"):
        producer = yaml.safe_load(Path(".github/workflows", filename).read_text())
        for job in producer["jobs"].values():
            assert "publish-reports.yml" not in job.get("uses", "")
            assert job.get("permissions", {}).get("pages") != "write"


def test_only_validated_main_ci_can_publish():
    ci = yaml.safe_load(Path(".github/workflows/ci.yml").read_text())
    deploy = ci["jobs"]["deploy"]
    assert set(deploy["needs"]) == set(ci["jobs"]) - {"deploy"}
    publisher = yaml.safe_load(
        Path(".github/workflows/publish-reports.yml").read_text()
    )
    for gate in (deploy["if"], publisher["jobs"]["assemble"]["if"]):
        assert guard(gate, event="push")
        assert not guard(gate, event="push", branch="feature")
        for event in ("pull_request", "workflow_dispatch", "schedule"):
            assert not guard(gate, event=event)
    assert not guard(publisher["jobs"]["assemble"]["if"], workflow="Build Reports")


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


def test_docs_can_publish_without_any_retained_reports(tmp_path):
    from build_anatomy.ci.publish import publish
    from tools.docs import install

    class Client:
        repository = "me/reports"

        def repo_get(self, path):
            return {"default_branch": "main"}

        def pages(self, *args):
            return []

    site = tmp_path / "site"
    publish(Client(), site, allow_empty_catalog=True)
    manual = tmp_path / "manual"
    manual.mkdir()
    (manual / "index.html").write_text('<h1>Manual</h1><a href="../">Catalog</a>')
    # The catalog has links to the quickstart and operations as well as /docs/.
    for path in (
        "getting-started/quickstart",
        "guides/compiler-resources",
        "operations/pr-reports",
    ):
        destination = manual / path
        destination.mkdir(parents=True)
        (destination / "index.html").write_text("<h1>Guide</h1>")
    install(site, manual, "https://example.test/")
    assert (site / "index.html").is_file()
    assert (site / "docs/index.html").read_text().startswith("<h1>Manual</h1>")
