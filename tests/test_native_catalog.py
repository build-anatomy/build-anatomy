"""Native snapshots share publication/retention with the Python showcase."""

from copy import deepcopy
import json
from pathlib import Path
import sys
import zipfile

import pytest
import yaml

from build_anatomy.ci import native
from build_anatomy.ci.landing import (
    NATIVE_PROJECTS,
    NATIVE_SHOWCASE,
    PYTHON_SHOWCASE,
    write_landing,
)
from build_anatomy.ci.publish import native_artifact, native_entry, publish
from build_anatomy.ci.version_compare import publish_comparisons
from tests.test_ci import workflow_run
from tests.test_version_compare import documents


def native_manifest(project="git", channel="release", run_id=42):
    recipe = native.recipe_for(project, channel)
    source = dict(
        kind="git",
        sha=recipe["revision"],
        version=recipe["version"],
        committed_at=recipe["committed_at"],
    )
    if channel == "release":
        source.update(tag=recipe["tag"], released_at=recipe["released_at"])
    else:
        source["branch"] = recipe["branch"]
    environment = deepcopy(documents()[0]["metadata"]["environment"])
    environment.pop("python")
    environment["profile"] = f"conda-forge-{recipe['build_system']}-v1"
    environment["generator"] = "Ninja"
    environment["build_system"] = recipe["build_system"]
    return dict(
        schema_version=1,
        kind="native",
        project=project,
        channel=channel,
        status="success",
        profile=recipe["build_system"],
        generator="Ninja",
        version=recipe["version"],
        source=source,
        repository=recipe["repository"],
        run_id=run_id,
        run_attempt=1,
        environment=environment,
    )


def catalog_entries():
    result = []
    for project in NATIVE_SHOWCASE:
        for channel in native.CHANNELS:
            metadata = native_manifest(project, channel)
            result.append(
                native_entry(
                    metadata, project, channel, workflow_run("build-reports.yml")
                )
            )
    for project in PYTHON_SHOWCASE:
        for document in documents():
            m = document["metadata"]
            result.append(m | dict(package=project, path=f"{project}/{m['channel']}"))
    return result


def test_recipe_profiles_are_pinned_and_do_not_download():
    assert set(native.recipes()) == set(NATIVE_PROJECTS)
    for project in NATIVE_PROJECTS:
        for channel in native.CHANNELS:
            recipe = native.recipe_for(project, channel)
            assert len(recipe["revision"]) == 40
            assert recipe["version"] and recipe["committed_at"]
            if recipe["build_system"] == "meson":
                assert "--wrap-mode=nodownload" in recipe["setup_args"]
            else:
                assert all(a.startswith("-D") for a in recipe["setup_args"])
            assert recipe.get("tag" if channel == "release" else "branch")
        assert native.recipe_for(project) == native.recipe_for(project, "dev")
    with pytest.raises(ValueError, match="Unknown channel"):
        native.recipe_for("git", "nightly")


@pytest.mark.parametrize("channel", native.CHANNELS)
def test_native_controller_offline_identity_and_site_metadata(
    tmp_path, monkeypatch, channel
):
    recipe = native.recipe_for("git", channel)
    responses = {
        ("rev-parse", "HEAD"): recipe["revision"],
        ("status", "--porcelain"): "",
        ("show", "-s", "--format=%cI", "HEAD"): recipe["committed_at"],
    }
    if channel == "release":
        responses[("rev-parse", recipe["tag"] + "^{commit}")] = recipe["revision"]
    monkeypatch.setattr(native, "git_output", lambda source, *args: responses[args])
    monkeypatch.setattr(
        native,
        "run_logged",
        lambda *a, **k: pytest.fail("offline source must not fetch"),
    )
    calls = []
    built_version = recipe["version"]

    def build(source, build_dir, output, **kwargs):
        calls.append(kwargs)
        site = output / "report/site"
        site.mkdir(parents=True)
        (site / "metrics.json").write_text(
            json.dumps(
                dict(
                    metadata=dict(timings_s={"setup": 1, "compile": 2, "report": 3}),
                    metrics={},
                )
            )
        )
        (output / "data").mkdir()
        (build_dir / "meson-info").mkdir(parents=True)
        (build_dir / "meson-info/intro-projectinfo.json").write_text(
            json.dumps({"version": built_version})
        )
        return 0

    monkeypatch.setattr(native, "run_native", build)
    out = tmp_path / "good"
    assert (
        native.run(
            "git",
            out,
            source=tmp_path,
            compilers={"CC": sys.executable},
            channel=channel,
            site_url="https://example.test/native/git/release/",
        )
        == 0
    )
    metadata = json.loads((out / "metadata.json").read_text())
    assert metadata["channel"] == channel
    assert metadata["source"]["sha"] == recipe["revision"]
    assert metadata["build_version"] == recipe["version"]
    assert metadata["timings_s"]["compile"] == 2
    assert (
        json.loads((out / "run/report/site/report-manifest.json").read_text())
        == metadata
    )
    assert calls[0]["setup_args"] == recipe["setup_args"]
    assert calls[0]["site_url"].startswith("https://example.test/")
    responses[("rev-parse", "HEAD")] = "wrong"
    with pytest.raises(ValueError, match="expected"):
        native.run(
            "git", tmp_path / "wrong", source=tmp_path, compilers={}, channel=channel
        )
    assert len(calls) == 1
    assert (
        json.loads((tmp_path / "wrong/metadata.json").read_text())["status"] == "failed"
    )
    responses[("rev-parse", "HEAD")] = recipe["revision"]
    responses[("status", "--porcelain")] = " M meson.build"
    with pytest.raises(ValueError, match="clean"):
        native.run(
            "git", tmp_path / "dirty", source=tmp_path, compilers={}, channel=channel
        )
    responses[("status", "--porcelain")] = ""
    built_version = "unexpected-version"
    with pytest.raises(ValueError, match="Built version"):
        native.run(
            "git",
            tmp_path / "bad-version",
            source=tmp_path,
            compilers={},
            channel=channel,
        )


def test_fetch_failure_keeps_log_and_failed_identity(tmp_path, monkeypatch):
    calls = []

    def execute(args, log):
        calls.append(args)
        log.write_text("network unavailable")
        return 0 if len(calls) == 1 else 128

    monkeypatch.setattr(native, "run_logged", execute)
    assert native.run("git", tmp_path / "run", compilers={}, channel="release") == 128
    assert "--depth=1" in calls[1]
    assert calls[1][-1] == "refs/tags/v2.56.1:refs/tags/v2.56.1"
    assert (
        json.loads((tmp_path / "run/metadata.json").read_text())["status"] == "failed"
    )
    assert not (tmp_path / "run/run/report/site").exists()


@pytest.mark.parametrize(
    "update",
    [
        {"project": "cairo"},
        {"channel": "dev"},
        {"kind": "package"},
        {"profile": "meson-python"},
        {"run_id": 99},
        {"run_attempt": 2},
        {"status": "failed"},
        {"repository": "https://evil.test/repo"},
        {"source": None},
        {"source": {"sha": "invalid"}},
        {"environment": None},
        {"version": None},
    ],
)
def test_invalid_native_manifests(update):
    manifest = native_manifest() | update
    with pytest.raises((ValueError, KeyError, TypeError)):
        native_entry(manifest, "git", "release", workflow_run("build-reports.yml"))


@pytest.mark.parametrize("manifest", [[], None, "invalid"])
def test_nonobject_native_manifest(manifest):
    with pytest.raises(ValueError):
        native_entry(manifest, "git", "release", workflow_run("build-reports.yml"))


def test_native_artifact_allowlist_excludes_evidence_and_old_demos():
    assert native_artifact("native-git-release-report") == ("git", "release")
    for name in [
        "native-git-release-data",
        "native-graphene-report",
        "native-git-report",
        "native-other-dev-report",
        "native-git-main-report",
    ]:
        assert native_artifact(name) is None


@pytest.mark.parametrize("event", ["schedule", "workflow_dispatch", "push"])
@pytest.mark.parametrize("project", ["git", "ninja"])
@pytest.mark.parametrize("current_kind", ["native", "python", "pr"])
def test_partial_refresh_preserves_reports_and_falls_back(
    tmp_path, current_kind, project, event
):
    # Native-only refresh, then ordinary Python/PR publication: all retained
    # successful sites survive. Malformed newer reports never shadow older ones.
    artifacts = [
        (
            7,
            f"native-{project}-release-report",
            44,
            native_manifest(project, run_id=44) | {"status": "failed"},
        ),
        (6, f"native-{project}-release-data", 44, None),
        (
            5,
            f"native-{project}-dev-report",
            44,
            native_manifest(project, channel="dev", run_id=44),
        ),
        (
            4,
            f"native-{project}-release-report",
            43,
            native_manifest(project, run_id=43),
        ),
        (3, "native-cairo-release-report", 41, native_manifest("cairo", run_id=41)),
        (2, "scipy-report", 42, None),
        (1, "pywavelets-report", 42, None),
        (
            9,
            "native-freetype-release-report",
            41,
            native_manifest("freetype", run_id=41),
        ),
        (10, "matplotlib-report", 42, None),
    ]
    # An expired newer snapshot and a mismatched manifest must not replace the
    # older successful channel, for CMake just as for Meson.
    artifacts[:0] = [
        (
            11,
            f"native-{project}-release-report",
            44,
            native_manifest(project, run_id=44),
        ),
        (
            12,
            f"native-{project}-release-report",
            44,
            native_manifest(project, run_id=44) | {"profile": "wrong"},
        ),
    ]
    from tests.test_ci import manifest as pr_manifest

    if current_kind == "pr":
        artifacts.insert(
            0, (8, "pr-report-44-1-aarch64", 44, pr_manifest() | {"run_id": 44})
        )

    class Client:
        repository = "me/reports"

        def repo_get(self, path):
            if not path:
                return {"default_branch": "main"}
            run_id = int(path.split("/")[-1])
            workflow = (
                "pr-reports.yml"
                if current_kind == "pr" and run_id == 44
                else "build-reports.yml"
            )
            return workflow_run(workflow) | {
                "id": run_id,
                "event": "workflow_dispatch" if workflow == "pr-reports.yml" else event,
                "status": "in_progress" if run_id == 44 else "completed",
            }

        def pages(self, *args):
            return [
                dict(id=i, name=n, workflow_run={"id": r}, expired=i == 11)
                for i, n, r, m in artifacts
            ]

        def download_artifact(self, artifact_id, destination):
            assert artifact_id not in {6, 11}
            m = next(m for i, n, r, m in artifacts if i == artifact_id)
            with zipfile.ZipFile(destination, "w") as archive:
                archive.writestr("index.html", str(artifact_id))
                if m is not None:
                    archive.writestr("report-manifest.json", json.dumps(m))

    publish(Client(), tmp_path / "site", current_run_id=44)
    site = tmp_path / "site"
    assert (site / f"native/{project}/release/index.html").read_text() == "4"
    assert (site / "native/cairo/release/index.html").read_text() == "3"
    assert (site / "scipy/legacy/index.html").is_file()
    assert (site / "pywavelets/legacy/index.html").is_file()
    assert (site / "native/freetype/release/index.html").is_file()
    assert (site / "matplotlib/legacy/index.html").is_file()
    for name in ("PyWavelets", "FreeType", "Matplotlib"):
        assert name not in (site / "index.html").read_text()
    assert not list(site.rglob("*.log"))
    if current_kind == "pr":
        assert not (
            site / f"native/{project}/dev"
        ).exists()  # Wrong workflow is untrusted.
        assert (site / "prs/scipy/scipy/123/44-1/aarch64/index.html").exists()
    else:
        assert (site / f"native/{project}/dev/index.html").read_text() == "5"


def test_native_comparison_has_no_python_metrics_and_checks_context(tmp_path):
    reports = []
    for document, channel in zip(documents(), native.CHANNELS):
        document["metadata"] = native_manifest(channel=channel)
        path = f"native/git/{channel}"
        (tmp_path / path).mkdir(parents=True)
        (tmp_path / path / "metrics.json").write_text(json.dumps(document))
        reports.append(
            native_entry(
                document["metadata"], "git", channel, workflow_run("build-reports.yml")
            )
        )
    comparisons = publish_comparisons(tmp_path, reports)
    assert comparisons["native/git"]["flags_enabled"]
    html = (tmp_path / "native/git/compare/index.html").read_text()
    assert "Wheel" not in html and "Extension modules" not in html
    assert 'href="../../../index.html"' in html
    assert "Measured compiler CPU" in html
    reports[1]["source"]["sha"] = "f" * 40
    assert publish_comparisons(tmp_path, reports) == {}


def test_catalog_groups_counts_dates_and_inactive_retention(tmp_path):
    reports = catalog_entries()
    reports.extend(reports[-1] | dict(package=p) for p in ("pywavelets", "matplotlib"))
    reports.append(
        native_entry(
            native_manifest("freetype"),
            "freetype",
            "release",
            workflow_run("build-reports.yml"),
        )
    )
    write_landing(tmp_path, reports, "me/reports")
    html = (tmp_path / "index.html").read_text()
    assert "24 reports available" in html
    titles = [
        "Git",
        "Cairo",
        "HarfBuzz",
        "Ninja",
        "libjpeg-turbo",
        "Catch2",
        "NumPy",
        "SciPy",
        "scikit-learn",
        "PyZMQ",
        "ONNX",
        "RapidFuzz",
    ]
    positions = [html.index(f"<h3>{name}</h3>") for name in titles]
    assert positions == sorted(positions)
    assert html.count('class="project-card') == 12
    assert (
        "Graphene" not in html
        and "PyWavelets" not in html
        and "scikit-image" not in html
        and "FreeType" not in html
        and "Matplotlib" not in html
    )
    for report in reports[:24]:
        assert f'href="{report["path"]}/index.html"' in html
    assert "v2.56.1" in html and "26 Oct 2026" in html
    assert "Python · meson-python" in html and "Native · CMake" in html
    write_landing(tmp_path, [reports[0]], "me/reports")
    assert "1 reports available" in (tmp_path / "index.html").read_text()
    write_landing(
        tmp_path, [r for r in reports if r["kind"] == "package"], "me/reports"
    )
    html = (tmp_path / "index.html").read_text()
    assert 'id="native-projects"' not in html
    assert "12 reports available" in html


def test_workflow_matrix_and_dependencies():
    workflow = yaml.safe_load(Path(".github/workflows/build-reports.yml").read_text())
    jobs = workflow["jobs"]
    python, meson = jobs["build-report"], jobs["native-report"]
    assert python["strategy"]["matrix"]["package"] == list(PYTHON_SHOWCASE)
    assert meson["strategy"]["matrix"]["project"] == list(NATIVE_SHOWCASE)
    # Pair channels inside each job: the same runner label can allocate different
    # CPU models to separate jobs, making release/dev timings incomparable.
    assert set(jobs) == {"validate", "build-report", "native-report", "deploy"}
    assert set(python["strategy"]["matrix"]) == {"package", "include"}
    assert set(meson["strategy"]["matrix"]) == {"project"}
    assert len(PYTHON_SHOWCASE) + len(NATIVE_SHOWCASE) == 12
    assert len(PYTHON_SHOWCASE) * 2 + len(NATIVE_SHOWCASE) * 2 == 24
    assert (
        python["if"]
        == "github.event_name == 'schedule' || (github.event_name == 'workflow_dispatch' && !inputs.native_demos && !inputs.assemble_only)"
    )
    assert (
        meson["if"]
        == "github.event_name == 'schedule' || (github.event_name == 'workflow_dispatch' && !inputs.assemble_only)"
    )
    assert len(NATIVE_SHOWCASE) * 2 == 12  # native-only dispatch
    assert set(jobs["deploy"]["needs"]) == {"validate", "build-report", "native-report"}
    assert "needs.native-report.result != 'skipped'" in jobs["deploy"]["if"]
    assert "!cancelled()" in jobs["deploy"]["if"]
    assert "default_branch" in jobs["deploy"]["if"]
    assert python["continue-on-error"] and meson["continue-on-error"]


@pytest.mark.parametrize("project", ["ninja", "libjpeg-turbo", "catch2"])
def test_cmake_manifest_requires_generator_context(project):
    m = native_manifest(project)
    run = workflow_run("build-reports.yml")
    assert native_entry(m, project, "release", run)["project"] == project
    m["environment"]["generator"] = "Ninja Multi-Config"
    with pytest.raises(ValueError, match="context"):
        native_entry(m, project, "release", run)


def test_empty_catalog_has_no_empty_groups(tmp_path):
    write_landing(tmp_path, [], "me/reports")
    html = (tmp_path / "index.html").read_text()
    assert "0 reports available" in html
    assert 'class="group-title"' not in html
