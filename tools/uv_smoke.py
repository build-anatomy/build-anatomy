"""Exercise the local wheel as an isolated uv tool, outside the checkout."""

from __future__ import annotations

import json
import os
from pathlib import Path
import shutil
import subprocess
import sys


def smoke(wheel: Path, work: Path, version: str) -> None:
    uv = shutil.which("uv")
    if uv is None:
        raise RuntimeError("The distribution test environment needs uv")
    work.mkdir()
    empty_path = work / "empty-path"
    empty_path.mkdir()
    # uv's relocatable POSIX entry-point trampoline uses these utilities for
    # long shebang paths. Expose them without exposing dot or renderer scripts.
    if os.name != "nt":
        for name in ("dirname", "realpath"):
            utility = shutil.which(name)
            if utility:
                (empty_path / name).symlink_to(utility)
    env = {
        k: v
        for k, v in os.environ.items()
        if k not in {"PYTHONPATH", "PYTHONHOME", "VIRTUAL_ENV"}
    }
    env.update(
        PATH=str(empty_path),
        UV_TOOL_DIR=str(work / "tools"),
        UV_TOOL_BIN_DIR=str(work / "bin"),
        UV_CACHE_DIR=str(work / "cache"),
        UV_PYTHON_DOWNLOADS="never",
    )

    def run(command):
        result = subprocess.run(
            command, cwd=work, env=env, text=True, capture_output=True
        )
        if result.returncode:
            raise RuntimeError(f"{command}\n{result.stdout}\n{result.stderr}")
        return result.stdout

    # Absolute interpreter and uv paths leave dependency scripts (and dot) off
    # PATH. uv must install this wheel, never the published package of that name.
    isolated = [
        uv,
        "tool",
        "run",
        "--isolated",
        "--python",
        sys.executable,
        "--from",
        str(wheel),
        "build-anatomy",
    ]
    assert version in run([*isolated, "--version"])
    run([*isolated, "--help"])
    run(
        [
            uv,
            "tool",
            "install",
            "--python",
            sys.executable,
            "--from",
            str(wheel),
            "build-anatomy",
        ]
    )
    shim = str(
        work / "bin" / ("build-anatomy.exe" if os.name == "nt" else "build-anatomy")
    )
    assert version in run([shim, "--version"])
    urls = list((work / "tools").rglob("build_anatomy-*.dist-info/direct_url.json"))
    assert len(urls) == 1 and json.loads(urls[0].read_text())["url"] == wheel.as_uri()
    tool_python = (
        work
        / "tools/build-anatomy"
        / ("Scripts/python.exe" if os.name == "nt" else "bin/python")
    )
    run(
        [
            str(tool_python),
            "-I",
            "-c",
            "import importlib.util; "
            "assert all(importlib.util.find_spec(m) is None for m in "
            "('pandas', 'numpy', 'matplotlib', 'rich'))",
        ]
    )
    for mode, command in (("uvx", isolated), ("tool", [shim])):
        fixture = work / mode
        fixture.mkdir()
        (fixture / "build.ninja").write_text(
            "rule gen\n  command = echo generated\n"
            "build gen.c gen.h: gen input\n"
            "build example/mod.cpython-311.so: gen gen.c gen.h\n"
            "build all: phony example/mod.cpython-311.so\n"
        )
        (fixture / ".ninja_log").write_text(
            "# ninja log v7\n0\t50\t0\tgen.c\ta\n0\t50\t0\tgen.h\ta\n"
            "50\t200\t0\texample/mod.cpython-311.so\tb\n"
        )
        run([*command, "analyze", str(fixture / ".ninja_log")])
        output = work / mode / "nested/report"
        run([*command, "report", str(fixture), "-o", str(output)])
        assert (output / "site/index.html").is_file()
        assert (output / "site/css/report.css").is_file()
        assert (output / "site/js/tablesort.js").is_file()
        assert (output / "site/assets/logo.svg").is_file()
        assert list((output / "site/extensions").glob("*.html"))
        assert not list((output / "site/extensions").glob("*.svg"))
        archive = work / (mode + "-run")
        run([*command, "save", "--build-dir", str(fixture), "--output", str(archive)])
        shutil.rmtree(fixture)
        run([*command, "validate", str(archive)])
        replay = work / (mode + "-replay")
        run([*command, "report", "--run", str(archive), "-o", str(replay)])
        assert (replay / "site/index.html").is_file()
