"""Exercise the distributed wheel without editable-install import paths."""

import json
from pathlib import Path
import subprocess
import sys
import zipfile

import pytest

from flit_core.buildapi import build_wheel


def test_wheel_trace_and_license(tmp_path: Path, monkeypatch) -> None:
    monkeypatch.chdir(Path(__file__).resolve().parents[1])
    wheel = tmp_path / build_wheel(str(tmp_path))
    with zipfile.ZipFile(wheel) as archive:
        license_text = archive.read(
            "build_anatomy/_vendor/ninjatracing/LICENSE"
        ).decode()
        assert "Apache License" in license_text
        assert (
            "Tristen Brown"
            in archive.read("build_anatomy/_vendor/tablesort/LICENSE").decode()
        )
        assert archive.read("build_anatomy/_vendor/tablesort/tablesort.js")
        assert archive.read("build_anatomy/assets/report-tables.js")
        assert archive.read("build_anatomy/assets/report.css")

    log = tmp_path / ".ninja_log"
    log.write_text("# ninja log v7\n0\t10\t0\toutput.o\tabc\n")
    # -I -S excludes site packages, PYTHONPATH and the working directory.
    code = (
        "import sys; from pathlib import Path; "
        f"sys.path.insert(0, {str(wheel)!r}); "
        "from build_anatomy.tracing import generate_trace_json; "
        f"generate_trace_json(Path({str(log)!r}), Path({str(tmp_path)!r}))"
    )
    subprocess.run([sys.executable, "-I", "-S", "-c", code], check=True, cwd=tmp_path)
    events = json.loads((tmp_path / "trace.json").read_text())
    assert [event["name"] for event in events] == ["output.o"]


@pytest.mark.skipif(not sys.platform.startswith("linux"), reason="Linux capture")
def test_wheel_launcher_has_no_site_package_dependency(
    tmp_path: Path, monkeypatch
) -> None:
    monkeypatch.chdir(Path(__file__).resolve().parents[1])
    wheel = tmp_path / build_wheel(str(tmp_path))
    with zipfile.ZipFile(wheel) as archive:
        archive.extract("build_anatomy/_measure.py", tmp_path)
    records = tmp_path / "records"
    records.mkdir()
    subprocess.run(
        [
            sys.executable,
            "-I",
            "-S",
            str(tmp_path / "build_anatomy" / "_measure.py"),
            str(records),
            "--",
            sys.executable,
            "-I",
            "-S",
            "-c",
            "pass",
        ],
        check=True,
        cwd=tmp_path,
    )
    (record,) = records.glob("*.json")
    assert json.loads(record.read_text())["exit_code"] == 0
