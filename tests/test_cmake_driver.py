"""Offline native CMake integration: paths, shared work, archives and failures."""

from build_anatomy.comparison_payload import read_public
import json
from pathlib import Path
import shutil
import sys

import pytest
from click.testing import CliRunner

from build_anatomy.cli import main
from build_anatomy.drivers.cmake import run_native
from build_anatomy.pipeline import BuildInputs, read_inputs, analyze

FIXTURE = Path(__file__).parent / "fixtures/native-cmake"
TOOLS = bool(shutil.which("cmake") and shutil.which("cc") and shutil.which("c++"))


@pytest.mark.skipif(not TOOLS, reason="Run pixi run -e native-build cmake-smoke")
@pytest.mark.parametrize("capture", [False, True])
def test_build_and_replay(tmp_path, capture):
    if capture and not sys.platform.startswith("linux"):
        pytest.skip("Linux resource capture")
    build, output = tmp_path / "build with spaces", tmp_path / "run with spaces"
    result = CliRunner().invoke(
        main,
        [
            "build",
            str(FIXTURE),
            "--profile",
            "cmake",
            "--build-dir",
            str(build),
            "--output-dir",
            str(output),
            "--cc",
            "cc",
            "--cxx",
            "c++",
            "--jobs",
            "2",
            "--no-graph",
            *(["--capture"] if capture else []),
        ],
    )
    assert result.exit_code == 0, result.output
    doc = read_public(output / "report/site")
    assert doc["metadata"]["status"] == "success"
    assert doc["metrics"]["extensions"] == []
    assert (
        doc["metrics"]["measured_targets"] >= 8
        if capture
        else doc["metrics"]["measured_targets"] == 0
    )
    report = analyze(read_inputs(BuildInputs(build)))
    assert report.profile == "cmake"
    targets = {t["name"]: t for t in report.native_analysis["targets"]}
    shared = set(targets["shared_objects"]["direct_commands"])
    assert len(shared) == 1
    for consumer in ("probe", "plugin"):
        assert shared <= set(targets[consumer]["inclusive_commands"])
        assert not shared & set(targets[consumer]["direct_commands"])
    assert targets["left"]["outputs"] == ["left/librepeated.a"]
    assert targets["right"]["outputs"] == ["right/librepeated.a"]
    assert len(report.slowest_targets) == 12  # generated header/stamp is one execution
    assert any(h["generated"] for h in report.header_exposure["headers"])
    source_group = next(
        t for t in report.metadata.targets if t.name == "shared_objects"
    ).compile_groups[0]
    assert len(source_group["invocations"]) == 1
    assert source_group["fragments"]
    assert not (output / "report/site/extension_modules.html").exists()
    assert not (output / "report/site/package_size.html").exists()
    before = {str(p): p.stat().st_mtime_ns for p in build.rglob("*") if p.is_file()}
    analyze(read_inputs(BuildInputs(build)))
    assert before == {
        str(p): p.stat().st_mtime_ns for p in build.rglob("*") if p.is_file()
    }
    from tests.archive_helpers import preserve, check_replay

    portable = tmp_path / "portable"
    portable_snapshot = read_inputs(
        BuildInputs(build, output / "resources" if capture else None, profile="cmake")
    )
    portable_report = preserve(portable_snapshot, portable)
    shutil.rmtree(build)
    check_replay(portable_report, portable)
    archive = output / "data/build"
    assert (archive / "CMakeCache.txt").exists()
    assert not list(archive.rglob("*.o"))
    replay = analyze(read_inputs(BuildInputs(archive)))
    assert {
        t["name"]: t["inclusive_commands"] for t in replay.native_analysis["targets"]
    } == {t["name"]: t["inclusive_commands"] for t in report.native_analysis["targets"]}
    assert all(t.get("cpu_s") is None for t in replay.slowest_targets)


@pytest.mark.parametrize(
    "arg",
    [
        "-GUnix Makefiles",
        "--preset=foo",
        "-DCMAKE_CXX_COMPILER=other",
        "-DCMAKE_TOOLCHAIN_FILE=foo",
        "-DCMAKE_EXPORT_COMPILE_COMMANDS=OFF",
    ],
)
def test_conflicts_before_query(tmp_path, arg):
    with pytest.raises(ValueError):
        run_native(FIXTURE, tmp_path / "build", tmp_path / "run", setup_args=[arg])
    assert not list(tmp_path.iterdir())


def test_existing_directory_before_query(tmp_path):
    build = tmp_path / "build"
    build.mkdir()
    with pytest.raises(ValueError, match="new build"):
        run_native(FIXTURE, build, tmp_path / "run")
    assert not list(build.iterdir())


@pytest.mark.skipif(not TOOLS, reason="Run cmake-smoke")
@pytest.mark.parametrize("stage", ["setup", "compile"])
def test_failed_build_preserves_evidence(tmp_path, stage):
    args = (
        ["-DCMAKE_BUILD_TYPE:BOOL"] if stage == "setup" else ["-DPROBE_FAIL_COMPILE=ON"]
    )
    # A missing dependency is a genuine CMake setup failure, after validation.
    if stage == "setup":
        source = tmp_path / "source"
        source.mkdir()
        (source / "CMakeLists.txt").write_text(
            'cmake_minimum_required(VERSION 3.24)\nproject(broken C)\nmessage(FATAL_ERROR "deliberate failure")\n'
        )
        args = []
    else:
        source = FIXTURE
    run = tmp_path / "run"
    assert run_native(
        source,
        tmp_path / "build",
        run,
        setup_args=args,
        compilers={"CC": "cc", "CXX": "c++"},
        include_graph=False,
    )
    assert (run / f"{stage}.log").exists()
    assert json.loads((run / "data/metadata.json").read_text())["status"] == "failed"
    assert not (run / "report/site/summary.json").exists()


@pytest.mark.skipif(not TOOLS, reason="Run cmake-smoke")
def test_no_query_tree_is_read_only(tmp_path):
    import subprocess

    build = tmp_path / "plain"
    subprocess.run(
        ["cmake", "-S", str(FIXTURE), "-B", str(build), "-G", "Ninja"],
        check=True,
        capture_output=True,
    )
    subprocess.run(["cmake", "--build", str(build)], check=True, capture_output=True)
    before = {str(p): p.read_bytes() for p in build.rglob("*") if p.is_file()}
    report = analyze(read_inputs(BuildInputs(build)))
    assert report.profile == "cmake"
    assert not report.metadata.targets_available
    assert report.total_build_time > 0
    assert before == {str(p): p.read_bytes() for p in build.rglob("*") if p.is_file()}


def test_render_failure_preserves_failed_status(tmp_path, monkeypatch):
    def built(config):
        build = Path(config["build_dir"])
        (build / "build.ninja").write_text("build app: phony\n")
        (build / ".ninja_log").write_text("# ninja log v5\n0\t1\t1\tapp\t123\n")
        return 0

    def fail(*args, **kwargs):
        raise RuntimeError("deliberate render failure")

    monkeypatch.setattr("build_anatomy.drivers.common.execute", built)
    monkeypatch.setattr("build_anatomy.pipeline.render", fail)
    output = tmp_path / "run"
    assert run_native(FIXTURE, tmp_path / "build", output) == 1
    metadata = json.loads((output / "data/metadata.json").read_text())
    assert metadata["status"] == "failed" and "render failure" in metadata["error"]
    assert not (output / "data/summary.json").exists()


def test_setup_and_unlimited_jobs_are_argument_arrays(tmp_path, monkeypatch):
    calls = []

    def fail(config):
        calls.append(config)
        return 9

    monkeypatch.setattr("build_anatomy.drivers.common.execute", fail)
    assert (
        run_native(
            FIXTURE,
            tmp_path / "build",
            tmp_path / "run",
            jobs=0,
            targets=["probe", "plugin"],
            setup_args=["-DLABEL:STRING=a b", "-DCMAKE_BUILD_TYPE=Debug"],
        )
        == 9
    )
    assert calls[0]["compile"][-5:] == ["--target", "probe", "plugin", "--", "-j0"]
    assert calls[0]["setup"][-2:] == ["-DLABEL:STRING=a b", "-DCMAKE_BUILD_TYPE=Debug"]
