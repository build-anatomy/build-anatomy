"""Stream subprocess output to CI while retaining downloadable logs."""

from __future__ import annotations

from pathlib import Path
import subprocess
import sys


def run_logged(args: list[str], log: Path, *, cwd=None, env=None, on_line=None) -> int:
    # Merge stderr before reading so diagnostics stay in order and neither pipe
    # can fill up. Flush each line rather than waiting for the build to finish.
    with log.open("w", encoding="utf-8") as stream:
        with subprocess.Popen(
            args,
            cwd=cwd,
            env=env,
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            text=True,
            encoding="utf-8",
            errors="replace",
        ) as proc:
            assert proc.stdout is not None  # stdout=PIPE above.
            for line in proc.stdout:
                if on_line is not None:
                    on_line(line)
                stream.write(line)
                stream.flush()
                sys.stdout.write(line)
                sys.stdout.flush()
            return proc.wait()
