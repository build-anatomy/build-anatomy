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
        [*compiler, "-O0", "-g", str(source), "-o", str(executable)], check=True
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
