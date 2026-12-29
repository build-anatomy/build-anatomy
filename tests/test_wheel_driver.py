"""Offline wheel integration; production isolation is exercised by the catalog.

The fixture's duplicate basenames must keep separate package identities, while
its static prerequisite contributes once to each consumer's inclusive union.
"""

from __future__ import annotations

import importlib.util
import json
from pathlib import Path
import shutil
import sys

import pytest
from click.testing import CliRunner

from build_anatomy.cli import main
from build_anatomy.drivers.wheel import (
    build_wheel,
    cmake_settings,
    verify_cmake_release,
)
from build_anatomy.pipeline import BuildInputs, read_inputs, analyze

FIXTURE = Path(__file__).parent / "fixtures/scikit-build-core"
TOOLS = bool(
    importlib.util.find_spec("scikit_build_core")
    and shutil.which("cmake")
    and shutil.which("cc")
)


@pytest.fixture(autouse=True)
def offline_pip(monkeypatch):
    monkeypatch.setenv("PIP_NO_INDEX", "1")
    monkeypatch.setenv("PIP_DISABLE_PIP_VERSION_CHECK", "1")


@pytest.mark.skipif(not TOOLS, reason="Run pixi run -e wheel-smoke scikit-build-smoke")
@pytest.mark.parametrize("capture", [False, True])
def test_wheel_and_moved_archive(tmp_path, capture, monkeypatch):
    if capture and not sys.platform.startswith("linux"):
        pytest.skip("Linux resource capture")
    build, output = tmp_path / "build with spaces", tmp_path / "run with spaces"
    result = CliRunner().invoke(
        main,
        [
            "build",
            str(FIXTURE),
            "--profile",
            "scikit-build-core",
            "--build-dir",
            str(build),
            "--output-dir",
            str(output),
            "--python",
            sys.executable,
            "--no-isolation",
            "--cc",
            "cc",
            "--cxx",
            "c++",
            "--no-graph",
            "--jobs",
            "2",
            *(["--capture", "--setup-arg=-DPROBE_UNTAGGED=ON"] if capture else []),
        ],
    )
    assert result.exit_code == 0, (result.output, result.exception)
    (wheel,) = (output / "wheels").glob("*.whl")
    standalone = tmp_path / "standalone.json"
    inspected = CliRunner().invoke(
        main, ["wheel", "inspect", str(wheel), "--json", str(standalone)]
    )
    assert inspected.exit_code == 0, inspected.output
    compared = CliRunner().invoke(
        main, ["wheel", "compare", str(wheel), str(standalone), "--json", "-"]
    )
    assert compared.exit_code == 0, compared.output
    assert (
        json.loads(compared.stdout)["analysis"]["summary"]["archive_bytes"]["delta"]
        == 0
    )
    snapshot = read_inputs(
        BuildInputs(build, output / "resources" if capture else None, wheel)
    )
    report = analyze(snapshot)
    assert report.profile == "scikit-build-core"
    assert {e["name"] for e in report.extension_modules} == {
        "pkg_a._core",
        "pkg_b._core",
    }
    assert len({e["native_target_id"] for e in report.extension_modules}) == 2
    targets = {t["name"]: t for t in report.native_analysis["targets"]}
    common = set(targets["common"]["direct_commands"])
    assert common
    for name in ("pkg_a", "pkg_b"):
        assert common <= set(targets[name]["inclusive_commands"])
        assert not common & set(targets[name]["direct_commands"])
    assert len(report.slowest_targets) == 9
    assert any(h["generated"] for h in report.header_exposure["headers"])
    if capture:
        assert sum("cpu_s" in t for t in report.slowest_targets) >= 7
    else:
        assert all("cpu_s" not in t for t in report.slowest_targets)
    assert (output / "report/site/package_size.html").exists()
    assert (output / "report/site/extensions/pkg_a__core.html").exists()
    assert not analyze(
        read_inputs(BuildInputs(build, profile="cmake"))
    ).extension_modules
    assert json.loads((output / "build-command.json").read_text())["jobs"] == 2
    from tests.archive_helpers import preserve, check_replay

    portable = tmp_path / "portable"
    portable_snapshot = read_inputs(
        BuildInputs(
            build,
            output / "resources" if capture else None,
            wheel,
            profile="scikit-build-core",
        )
    )
    portable_report = preserve(portable_snapshot, portable)
    shutil.rmtree(build)
    check_replay(portable_report, portable)

    def no_live_symbols(path):
        raise AssertionError("Archive replay must use saved symbol evidence")

    monkeypatch.setattr(
        "build_anatomy.python_artifacts.python_exports", no_live_symbols
    )
    # Python resources uploads retain data/, including wheels and capture.
    # Recreate that artifact layout without the original run or binaries.
    downloaded = tmp_path / "downloaded/data"
    shutil.copytree(output / "data", downloaded)
    shutil.rmtree(output)
    (archived_wheel,) = (downloaded / "wheels").glob("*.whl")
    snapshot = read_inputs(
        BuildInputs(
            downloaded / "build",
            downloaded / "resources" if capture else None,
            wheel=archived_wheel,
        )
    )
    replay = analyze(snapshot)
    if capture:
        # Raw capture still requires live output signatures. Record this replay
        # limitation rather than weakening stale-measurement rejection here.
        assert replay.resource_summary["recorded"] >= 7
        assert replay.resource_summary["matched"] == 0
        assert all("cpu_s" not in t for t in replay.slowest_targets)
    assert replay.wheel_size_bytes == report.wheel_size_bytes
    from build_anatomy.pipeline import render

    site = render(snapshot, replay, tmp_path / "replayed", include_graph=False)
    assert (site / "index.html").exists()
    assert [e["name"] for e in replay.extension_modules] == [
        e["name"] for e in report.extension_modules
    ]
    assert [e["cumulative_time"] for e in replay.extension_modules] == [
        e["cumulative_time"] for e in report.extension_modules
    ]
    assert all(e["file_size_mb"] is None for e in replay.extension_modules)
    assert not list((downloaded / "build").rglob("*.o"))


@pytest.mark.parametrize(
    "option",
    [
        "-GUnix Makefiles",
        "-DCMAKE_BUILD_TYPE=Debug",
        "-DCMAKE_C_COMPILER=x",
        "-DCMAKE_TOOLCHAIN_FILE=x",
        "-DCMAKE_EXPORT_COMPILE_COMMANDS=OFF",
    ],
)
def test_conflicting_settings_before_mutation(tmp_path, option):
    with pytest.raises(ValueError):
        build_wheel(
            FIXTURE,
            sys.executable,
            tmp_path / "build",
            tmp_path / "run",
            profile="scikit-build-core",
            setup_args=[option],
        )
    assert not list(tmp_path.iterdir())


def test_wrong_backend_and_stale_tree(tmp_path):
    with pytest.raises(ValueError, match="requires backend"):
        build_wheel(
            FIXTURE,
            sys.executable,
            tmp_path / "build",
            tmp_path / "run",
            profile="meson-python",
        )
    (tmp_path / "build").mkdir()
    with pytest.raises(ValueError, match="fresh"):
        build_wheel(
            FIXTURE,
            sys.executable,
            tmp_path / "build",
            tmp_path / "run",
            profile="scikit-build-core",
        )


def test_cmake_settings_preserve_values():
    assert cmake_settings(["-DLABEL:STRING=a b", "-DENABLE=OFF"]) == [
        "-Ccmake.define.LABEL=a b",
        "-Ccmake.define.ENABLE=OFF",
    ]


def test_cmake_release_is_configuration_not_universal_o3(tmp_path, monkeypatch):
    from build_anatomy.build_metadata import BuildMetadata, BuildPaths

    metadata = BuildMetadata(
        BuildPaths(str(tmp_path), str(tmp_path)),
        targets_available=True,
        configuration={"generator": "Ninja", "buildtype": "Release"},
    )
    monkeypatch.setattr(
        "build_anatomy.buildsystems.cmake.read_metadata", lambda p: metadata
    )
    (tmp_path / "compile_commands.json").write_text(
        json.dumps([{"file": "file.c", "command": "cc -Os -c file.c -o file.o"}])
    )
    assert verify_cmake_release(tmp_path)["compile_flags"][0]["flags"] == ["-Os"]
    metadata.configuration["buildtype"] = "Debug"
    with pytest.raises(ValueError, match="Release"):
        verify_cmake_release(tmp_path)


@pytest.mark.skipif(not TOOLS, reason="Run scikit-build-smoke")
def test_failed_wheel_keeps_logs_and_no_report(tmp_path):
    source = tmp_path / "source"
    shutil.copytree(FIXTURE, source)
    (source / "CMakeLists.txt").write_text(
        'cmake_minimum_required(VERSION 3.26)\nmessage(FATAL_ERROR "deliberate failure")\n'
    )
    with pytest.raises(RuntimeError, match="Wheel build exited"):
        build_wheel(
            source,
            sys.executable,
            tmp_path / "build",
            tmp_path / "run",
            profile="scikit-build-core",
            isolation=False,
        )
    assert "deliberate failure" in (tmp_path / "run/wheel.log").read_text()
    assert (tmp_path / "run/stage-timings.json").exists()
    assert not (tmp_path / "run/report").exists()


@pytest.mark.skipif(not TOOLS, reason="Run scikit-build-smoke")
def test_shared_builder_retains_meson_python(tmp_path):
    source = tmp_path / "source"
    source.mkdir()
    (source / "pyproject.toml").write_text(
        '[build-system]\nrequires=["meson-python"]\nbuild-backend="mesonpy"\n[project]\nname="meson-wheel-fixture"\nversion="1.0.0"\n'
    )
    (source / "module.c").write_text(
        (FIXTURE / "module.c")
        .read_text()
        .replace("int answer(void);", "int answer(void) {return 42;}")
    )
    (source / "meson.build").write_text(
        "project('meson-wheel-fixture', 'c', version: '1.0.0')\npy = import('python').find_installation(pure: false)\npy.extension_module('_core', 'module.c', install: true, subdir: 'pkg_a')\n"
    )
    # The catalog deliberately clears environment flags before measuring Release.
    import os

    env = os.environ.copy()
    for name in ("CFLAGS", "LDFLAGS"):
        env.pop(name, None)
    evidence = build_wheel(
        source,
        sys.executable,
        tmp_path / "build",
        tmp_path / "run",
        profile="meson-python",
        isolation=False,
        environment=env,
        compilers={"CC": "cc"},
    )
    assert evidence["version"] == "1.0.0"
    assert evidence["backend"] == "mesonpy"
    assert (
        analyze(
            read_inputs(BuildInputs(tmp_path / "build", wheel=Path(evidence["wheel"])))
        ).profile
        == "meson-python"
    )


@pytest.fixture
def python_without_pip(tmp_path):
    import os
    import venv

    environment = tmp_path / "Python without pip"
    venv.EnvBuilder(with_pip=False).create(environment)
    return environment / ("Scripts/python.exe" if os.name == "nt" else "bin/python")


@pytest.mark.parametrize("profile", ["meson-python", "scikit-build-core"])
@pytest.mark.parametrize("explicit", [True, False])
def test_missing_pip_fails_before_creating_build_directories(
    tmp_path, python_without_pip, monkeypatch, profile, explicit
):
    # A PATH pip must never substitute for the selected interpreter's module.
    decoy = tmp_path / "decoy"
    decoy.mkdir()
    marker = tmp_path / "wrong-pip"
    pip = decoy / "pip"
    pip.write_text(f'#!/bin/sh\ntouch "{marker}"\n')
    pip.chmod(0o755)
    monkeypatch.setenv("PATH", str(decoy))
    if not explicit:
        monkeypatch.setattr(
            "build_anatomy.drivers.wheel.sys.executable", str(python_without_pip)
        )
    source = tmp_path / "source"
    source.mkdir()
    backend = "mesonpy" if profile == "meson-python" else "scikit_build_core.build"
    (source / "pyproject.toml").write_text(
        f'[build-system]\nrequires=[]\nbuild-backend="{backend}"\n[project]\nname="probe"\nversion="1.0"\n'
    )
    result = CliRunner().invoke(
        main,
        [
            "build",
            str(source),
            "--profile",
            profile,
            "--build-dir",
            str(tmp_path / "build"),
            "--output-dir",
            str(tmp_path / "report"),
            *(["--python", str(python_without_pip)] if explicit else []),
        ],
    )
    assert result.exit_code != 0
    assert "pip is not installed" in result.output
    assert "--python .venv/bin/python" in result.output
    assert ("uvx --with pip build-anatomy build" in result.output) == (not explicit)
    assert not (tmp_path / "build").exists() and not (tmp_path / "report").exists()
    assert not marker.exists()


def test_pip_preflight_distinguishes_invalid_and_broken_python(
    tmp_path, python_without_pip
):
    import os
    import subprocess
    from build_anatomy.drivers.wheel import check_wheel_python

    with pytest.raises(ValueError, match="Cannot execute wheel-building"):
        check_wheel_python(
            str(tmp_path / "absent-python"), dict(os.environ), default=False
        )
    # A broken module is different from pip being absent; preserve its exception.
    site = Path(
        subprocess.check_output(
            [
                str(python_without_pip),
                "-c",
                "import sysconfig; print(sysconfig.get_path('purelib'))",
            ],
            text=True,
        ).strip()
    )
    (site / "pip.py").write_text("raise RuntimeError('broken pip fixture')\n")
    with pytest.raises(ValueError, match="pip is installed but failed") as exc:
        check_wheel_python(str(python_without_pip), dict(os.environ), default=False)
    assert "broken pip fixture" in str(exc.value)


def test_preflight_accepts_prepared_python():
    import os
    from build_anatomy.drivers.wheel import check_wheel_python

    check_wheel_python(sys.executable, dict(os.environ), default=False)
