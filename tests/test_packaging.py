"""Exercise the distributed wheel without editable-install import paths."""

import json
from pathlib import Path
import subprocess
import sys
import zipfile

from flit_core.buildapi import build_wheel


def test_wheel_trace_and_license(tmp_path: Path, monkeypatch) -> None:
    monkeypatch.chdir(Path(__file__).resolve().parents[1])
    wheel = tmp_path / build_wheel(str(tmp_path))
    with zipfile.ZipFile(wheel) as archive:
        license_text = archive.read(
            "ninja_buildalyzer/_vendor/ninjatracing/LICENSE"
        ).decode()
        assert "Apache License" in license_text

    log = tmp_path / ".ninja_log"
    log.write_text("# ninja log v7\n0\t10\t0\toutput.o\tabc\n")
    # -I -S excludes site packages, PYTHONPATH and the working directory.
    code = (
        "import sys; from pathlib import Path; "
        f"sys.path.insert(0, {str(wheel)!r}); "
        "from ninja_buildalyzer.tracing import generate_trace_json; "
        f"generate_trace_json(Path({str(log)!r}), Path({str(tmp_path)!r}))"
    )
    subprocess.run([sys.executable, "-I", "-S", "-c", code], check=True, cwd=tmp_path)
    events = json.loads((tmp_path / "trace.json").read_text())
    assert [event["name"] for event in events] == ["output.o"]
