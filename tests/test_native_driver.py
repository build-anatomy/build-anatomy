"""Offline native smoke tests; run in Pixi's native-build environment."""

from build_anatomy.comparison_payload import read_public
import json
from pathlib import Path
import shutil
import sys

import pytest
from click.testing import CliRunner

from build_anatomy.cli import main
from build_anatomy.drivers.meson import run_native
from build_anatomy.pipeline import BuildInputs, read_inputs, analyze

FIXTURE = Path(__file__).parent / "fixtures/native-meson"
COMPILER = shutil.which("cc") or shutil.which("gcc") or shutil.which("clang")
TOOLS = bool(COMPILER and shutil.which("meson"))


@pytest.mark.skipif(not TOOLS, reason="Run pixi run -e native-build native-smoke")
@pytest.mark.parametrize("capture", [False, True])
def test_fresh_native_build_and_archived_reanalysis(tmp_path, capture):
    if capture and not sys.platform.startswith("linux"):
        pytest.skip("Linux resource capture")
    build, output = tmp_path / "build", tmp_path / "run"
    result = CliRunner().invoke(
        main,
        [
            "build",
            str(FIXTURE),
            "--profile",
            "meson",
            "--build-dir",
            str(build),
            "--output-dir",
            str(output),
            "--cc",
            COMPILER,
            "--jobs",
            "2",
            "--no-graph",
            *(["--capture"] if capture else []),
        ],
    )
    assert result.exit_code == 0, result.output
    saved = read_public(output / "report/site")
    data = saved["metrics"]
    assert saved["metadata"]["status"] == "success"
    assert data["extensions"] == []
    assert data["wheel_size_bytes"] is None
    assert {t["kind"] for t in data["native_targets"]} == {
        "custom",
        "static library",
        "executable",
        "shared module",
    }
    assert not (output / "report/site/extension_modules.html").exists()
    assert not (output / "report/site/package_size.html").exists()
    assert data["measured_targets"] >= 3 if capture else data["measured_targets"] == 0
    assert (output / "setup.log").is_file()
    assert "Compiling" in (output / "compile.log").read_text()
    assert (output / "data/build/compiler-deps.json").is_file()
    assert not list((output / "data/build").rglob("*.o"))
    # Remove original objects; the snapshot, recorded roots and copied manifests
    # must suffice without configuring the archived project or invoking a rule.
    from tests.archive_helpers import preserve, check_replay

    portable = tmp_path / "portable"
    portable_snapshot = read_inputs(
        BuildInputs(build, output / "resources" if capture else None, profile="meson")
    )
    portable_report = preserve(portable_snapshot, portable)
    shutil.rmtree(build)
    check_replay(portable_report, portable)
    # Match the uploaded run/data directory, including hidden Ninja metadata.
    # The original run is gone, so capture must also match after relocation.
    downloaded = tmp_path / "downloaded"
    shutil.copytree(output / "data", downloaded)
    shutil.rmtree(output)
    snapshot = read_inputs(
        BuildInputs(
            downloaded / "build",
            downloaded / "resources" if capture else None,
            profile="meson",
        )
    )
    report = analyze(snapshot)
    if capture:
        # Raw capture still requires live output signatures. Record this replay
        # limitation rather than weakening stale-measurement rejection here.
        assert report.resource_summary["recorded"] >= 3
        assert report.resource_summary["matched"] == 0
        assert all("cpu_s" not in t for t in report.slowest_targets)
    from build_anatomy.pipeline import render

    site = render(snapshot, report, tmp_path / "replayed", include_graph=False)
    assert (site / "index.html").exists()
    assert len(report.native_analysis["targets"]) == 4
    assert any(h["generated"] for h in report.header_exposure["headers"])
    assert report.header_exposure["coverage"]["valid"] == 3


def test_failure_preserves_evidence_and_never_writes_success_metrics(
    tmp_path, monkeypatch
):
    calls = []

    def fail(args, log, **kwargs):
        calls.append(args)
        log.write_text("deliberate setup failure\n")
        return 7

    monkeypatch.setattr("build_anatomy.drivers.common.run_logged", fail)
    output = tmp_path / "run"
    assert run_native(FIXTURE, tmp_path / "build", output) == 7
    assert len(calls) == 1
    assert json.loads((output / "data/metadata.json").read_text())["status"] == "failed"
    assert "deliberate" in (output / "data/setup.log").read_text()
    assert not (output / "report/site/summary.json").exists()


def test_existing_build_rejected_before_running_commands(tmp_path):
    build = tmp_path / "build"
    build.mkdir()
    with pytest.raises(ValueError, match="new build directory"):
        run_native(FIXTURE, build, tmp_path / "run")
    assert not (tmp_path / "run").exists()


def test_explicit_jobs_and_setup_arguments_are_argument_arrays(tmp_path, monkeypatch):
    calls = []

    def failed_build(config):
        calls.append(config)
        return 1

    monkeypatch.setattr("build_anatomy.drivers.common.execute", failed_build)
    run_native(
        FIXTURE,
        tmp_path / "a b",
        tmp_path / "output",
        jobs=0,
        targets=["probe"],
        setup_args=["-Dlabel=a b"],
    )
    config = calls[0]
    assert config["setup"][-1] == "-Dlabel=a b"
    assert config["compile"][-2:] == ["--ninja-args=-j0", "probe"]
