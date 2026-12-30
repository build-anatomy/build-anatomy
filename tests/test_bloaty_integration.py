"""Real analyzer checks; run pixi run -e bloaty-smoke bloaty-smoke on Linux."""

import hashlib
import os
from pathlib import Path
import shlex
import shutil
import subprocess
import sys

import pytest

from build_anatomy.analyzers.bloaty import (
    Config,
    Runner,
    SECTION_KEY,
    SYMBOL_KEY,
    COMPILEUNIT_KEY,
    elf_header,
)


@pytest.fixture
def elf_files(tmp_path, request):
    if not request.config.getoption("--run-bloaty"):
        pytest.skip("Explicit real-Bloaty smoke task")
    if not sys.platform.startswith("linux"):
        pytest.skip("ELF fixture is built on Linux")
    compiler = shlex.split(os.environ.get("CXX", "c++"))
    assert shutil.which(compiler[0]), "Bloaty smoke environment needs a C++ compiler"
    source = Path(__file__).parent / "fixtures/bloaty/probe.cc"
    executable, library, stripped = (
        tmp_path / name for name in ("probe", "probe.so", "stripped.so")
    )
    subprocess.run(
        [*compiler, "-O0", "-g", "-gdwarf-4", str(source), "-o", str(executable)],
        check=True,
    )
    subprocess.run(
        [*compiler, "-O0", "-g", "-shared", "-fPIC", str(source), "-o", str(library)],
        check=True,
    )
    subprocess.run(
        [os.environ.get("STRIP", "strip"), "-o", str(stripped), str(library)],
        check=True,
    )
    return executable, library, stripped


def test_real_adapter(elf_files):
    runner = Runner(Config(), symbols=20)
    runner.debug_roots = {"source": str(Path(__file__).parent)}
    for path in elf_files:
        content = path.read_bytes()
        elf = elf_header(content[:64])
        assert elf is not None
        result = runner.analyze(
            path, len(content), hashlib.sha256(content).hexdigest(), elf
        )
        for key in (SECTION_KEY, SYMBOL_KEY):
            record = result[key]["data"]
            assert record["status"] == "ok", record
            assert sum(r["file_bytes"] for r in record["rows"]) == len(content)
        from build_anatomy.analyzers.evidence import validate_extensions

        validate_extensions(result)
        units = result[COMPILEUNIT_KEY]["data"]
        if path == elf_files[0]:
            assert units["status"] == "ok", units
            assert any(
                r["label"] == "source/fixtures/bloaty/probe.cc" for r in units["rows"]
            )
        elif path == elf_files[2]:
            assert (
                units["status"] == "unavailable" and units["reason"] == "no_debug_info"
            )
        assert result[SYMBOL_KEY]["data"]["options"]["sort"] == "vm"
        rows = result[SECTION_KEY]["data"]["rows"]
        assert any(r["label"] == ".text" and r["file_bytes"] > 0 for r in rows)
        assert any(
            r["label"] == ".bss" and r["vm_bytes"] > 0 and not r["file_bytes"]
            for r in rows
        )


def test_real_wheel_capture_and_replay(elf_files, tmp_path, monkeypatch):
    import json
    import zipfile
    from click.testing import CliRunner
    from build_anatomy.wheel_cli import wheel

    path = tmp_path / "probe-1.0-cp311-cp311-linux_aarch64.whl"
    with zipfile.ZipFile(path, "w") as archive:
        archive.write(elf_files[1], "probe/core.so")
        archive.write(elf_files[2], "probe/tests/stripped.so")
    snapshot, evidence, live = (
        tmp_path / name for name in ("wheel.json", "elf.json", "live.html")
    )
    result = CliRunner().invoke(
        wheel,
        [
            "inspect",
            str(path),
            "--bloaty-symbols",
            "20",
            "--json",
            str(snapshot),
            "--bloaty-out",
            str(evidence),
            "--html",
            str(live),
        ],
    )
    assert result.exit_code == 0, result.output
    document = json.loads(evidence.read_text())
    assert document["coverage"]["analyzed_files"] == 2
    for member in document["members"]:
        assert member["extensions"][SYMBOL_KEY]["data"]["status"] == "ok"
    path.unlink()
    monkeypatch.setenv("PATH", "")
    replay = tmp_path / "replay.html"
    result = CliRunner().invoke(
        wheel,
        ["inspect", str(snapshot), "--bloaty-in", str(evidence), "--html", str(replay)],
    )
    assert result.exit_code == 0, result.output
    assert live.read_bytes() == replay.read_bytes()


@pytest.mark.parametrize(
    "profile", ["meson", "cmake", "meson-python", "scikit-build-core"]
)
def test_managed_build_and_portable_sections(elf_files, tmp_path, monkeypatch, profile):
    from copy import deepcopy
    from click.testing import CliRunner
    from build_anatomy.cli import main
    from build_anatomy.pipeline import read_run, analyze, render
    from build_anatomy.storage.archive import observation_digest

    fixtures = Path(__file__).parent / "fixtures"
    sources = {
        "meson": fixtures / "native-meson",
        "cmake": fixtures / "native-cmake",
        "scikit-build-core": fixtures / "scikit-build-core",
    }
    if profile == "meson-python":
        source = tmp_path / "source"
        source.mkdir()
        (source / "pyproject.toml").write_text(
            '[build-system]\nrequires=["meson-python"]\nbuild-backend="mesonpy"\n[project]\nname="elf-probe"\nversion="1.0"\n'
        )
        (source / "meson.build").write_text(
            "project('elf-probe', 'c', version: '1.0')\npy = import('python').find_installation()\npy.extension_module('probe', 'probe.c', install: true)\n"
        )
        (source / "probe.c").write_text(
            '#include <Python.h>\nstatic struct PyModuleDef mod = {PyModuleDef_HEAD_INIT, "probe", 0, -1, 0};\nPyMODINIT_FUNC PyInit_probe(void) { return PyModule_Create(&mod); }\n'
        )
    else:
        source = sources[profile]
    build, output = tmp_path / "build", tmp_path / "output"
    monkeypatch.setenv("PIP_NO_INDEX", "1")
    args = [
        "build",
        str(source),
        "--profile",
        profile,
        "--build-dir",
        str(build),
        "--output-dir",
        str(output),
        "--bloaty",
        "--no-graph",
        "--jobs",
        "2",
    ]
    if profile in {"meson-python", "scikit-build-core"}:
        args += ["--python", sys.executable, "--no-isolation"]
    result = CliRunner().invoke(main, args)
    assert result.exit_code == 0, result.output
    snapshot = read_run(output / "normalized-run")
    report = analyze(snapshot)
    assert report.binary_sizes and any(
        r["sections"]["status"] == "ok" for r in report.binary_sizes["records"]
    )
    if profile in {"meson-python", "scikit-build-core"}:
        assert any(
            r["stage"] == "Wheel contents" and r["sections"]["status"] == "ok"
            for r in report.binary_sizes["records"]
        )
    else:
        assert any(
            r["path"].endswith("probe") and r["sections"]["status"] == "ok"
            for r in report.binary_sizes["records"]
        )
    plain = deepcopy(snapshot.run)
    for artifact in plain.artifacts:
        artifact.extensions.clear()
    assert observation_digest(plain) == observation_digest(snapshot.run)
    assert (output / "report/site/binary_sizes.html").is_file()
    assert any(
        "View ELF sections" in p.read_text()
        for p in (output / "report/docs/targets").glob("*.md")
    )
    shutil.rmtree(build)
    for path in output.rglob("*.whl"):
        path.unlink()
    monkeypatch.setenv("PATH", "")
    replay = analyze(read_run(output / "normalized-run"))
    assert replay.binary_sizes == report.binary_sizes
    render(snapshot, replay, tmp_path / "replay", build=False, include_graph=False)
    assert (
        "ELF section analysis" in (tmp_path / "replay/docs/binary_sizes.md").read_text()
    )
