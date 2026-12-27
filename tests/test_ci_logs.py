"""Build output must reach both CI and the artifact before the child exits."""

import io
import sys

import pytest

from ninja_buildalyzer.ci.logs import run_logged


@pytest.mark.parametrize("status", [0, 7])
def test_stream_logs_before_exit(tmp_path, monkeypatch, status):
    log = tmp_path / "build.log"
    ready = tmp_path / "ready"

    class Output(io.StringIO):
        def flush(self):
            if "Compiling target\n" in self.getvalue():
                assert "Compiling target\n" in log.read_text()
                ready.touch()

    output = Output()
    monkeypatch.setattr(sys, "stdout", output)
    # The child cannot complete until its first line has been forwarded. This
    # catches accidentally collecting all output until the end of a long build.
    script = """
from pathlib import Path
import sys
import time
print('Compiling target', flush=True)
deadline = time.monotonic() + 5
while not Path('ready').exists():
    if time.monotonic() > deadline:
        sys.exit(99)
    time.sleep(0.01)
print('Compiler diagnostic', file=sys.stderr, flush=True)
sys.exit(int(sys.argv[1]))
"""
    assert (
        run_logged([sys.executable, "-c", script, str(status)], log, cwd=tmp_path)
        == status
    )
    expected = "Compiling target\nCompiler diagnostic\n"
    assert output.getvalue() == log.read_text() == expected
