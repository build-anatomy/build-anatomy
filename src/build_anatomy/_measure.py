"""Standalone Linux compiler launcher; deliberately uses only the standard library.

Capture invokes this file by absolute path with ``python -I -S``. It must also
work inside a PEP 517 build environment that cannot import build_anatomy,
and must not pay the report stack's import cost for every compiler invocation.
"""

from __future__ import annotations

import argparse
import errno
import json
import os
from pathlib import Path
import shlex
import signal
import subprocess
import sys
import time
from typing import Any
import uuid


def write_record(path: Path, record: dict[str, Any]) -> None:
    """Publish a complete JSON document, even with concurrent compiler jobs."""
    temporary = path.with_suffix(".tmp")
    temporary.write_text(json.dumps(record, indent=2) + "\n")
    temporary.replace(path)


def run_command(
    command: list[str],
    env: dict[str, str] | None = None,
) -> tuple[int, Any, str | None]:
    """Run with inherited streams and return this child's wait4 accounting.

    A separate process group lets a signal delivered just to the launcher also
    reach cc1plus, the assembler, or linker. Forward signals rather than raising
    KeyboardInterrupt: we still need to reap the child and save its measurement.
    """
    child: subprocess.Popen | None = None
    pending: list[int] = []

    def forward(signum: int, frame: Any) -> None:
        if child is None:
            pending.append(signum)
        else:
            try:
                os.killpg(child.pid, signum)
            except ProcessLookupError:
                pass  # The command exited before the signal arrived.

    previous = {
        sig: signal.signal(sig, forward)
        for sig in (signal.SIGINT, signal.SIGTERM, signal.SIGHUP)
    }
    try:
        try:
            child = subprocess.Popen(command, env=env, process_group=0)
        except OSError as exc:
            return (127 if exc.errno == errno.ENOENT else 126), None, str(exc)
        for signum in pending:
            forward(signum, None)
        _, status, usage = os.wait4(child.pid, 0)
        # Popen must know we reaped its child; otherwise its destructor may
        # attempt to wait again and report a misleading ResourceWarning.
        child.returncode = os.waitstatus_to_exitcode(status)
        return child.returncode, usage, None
    finally:
        for sig, handler in previous.items():
            signal.signal(sig, handler)


def exit_with_status(returncode: int) -> None:
    """Preserve signal termination as well as ordinary compiler exit codes."""
    if returncode < 0:
        signum = -returncode
        if signum not in (signal.SIGKILL, signal.SIGSTOP):
            signal.signal(signum, signal.SIG_DFL)
        os.kill(os.getpid(), signum)
        returncode = 128 + signum  # Fallback if the signal was blocked.
    raise SystemExit(returncode)


def compiler_output(command: list[str]) -> tuple[str | None, dict[str, str]]:
    """Find GCC/Clang's -o output, including arguments stored in @response files.

    Ninja may delete response files after the command finishes. Expand them
    before starting the compiler and retain their contents for later inspection.
    This is metadata parsing only: pass the original argv to the compiler.
    """
    responses: dict[str, str] = {}

    def expand(arguments: list[str], depth: int = 0) -> list[str]:
        if depth > 10:
            raise ValueError("Response files nested more than 10 levels")
        result = []
        for argument in arguments:
            if argument.startswith("@"):
                path = Path(argument[1:]).absolute()
                contents = path.read_text()
                responses[str(path)] = contents
                result.extend(expand(shlex.split(contents), depth + 1))
            else:
                result.append(argument)
        return result

    arguments = expand(command[1:])
    output = None
    for index, argument in enumerate(arguments):
        if argument == "-o" and index + 1 < len(arguments):
            output = arguments[index + 1]
        elif argument.startswith("-o") and len(argument) > 2:
            output = argument[2:]
    return output, responses


def output_signature(path: Path) -> dict[str, int] | None:
    """Detect outputs replaced since capture without hashing large object files."""
    try:
        stat = path.stat()
    except OSError:
        return None
    return {"mtime_ns": stat.st_mtime_ns, "size": stat.st_size}


def measure(directory: Path, command: list[str]) -> int:
    """Record one invocation; failures remain useful even without a Ninja row."""
    record: dict[str, Any] = {
        "schema_version": 1,
        "id": uuid.uuid4().hex,
        "argv": command,
        "cwd": os.getcwd(),
        "started_ns": time.time_ns(),
    }
    try:
        output, responses = compiler_output(command)
        record.update(output=output, response_files=responses)
    except (OSError, ValueError) as exc:
        # An unsupported response-file syntax must not change compiler behavior.
        # Such invocations remain inspectable but cannot be joined to a target.
        record.update(output=None, metadata_error=str(exc))

    start = time.monotonic_ns()
    returncode, usage, error = run_command(command)
    elapsed_ns = time.monotonic_ns() - start
    record.update(
        ended_ns=time.time_ns(),
        elapsed_ns=elapsed_ns,
        elapsed_s=elapsed_ns / 1e9,
        exit_code=returncode,
    )
    if usage is not None:
        # Linux ru_maxrss is in KiB. It includes reaped descendants, but is the
        # largest *individual process* peak, not a simultaneous process-tree sum.
        # This captures cc1plus behind GCC; parallel LTO can use more in total.
        record.update(
            peak_process_rss_bytes=usage.ru_maxrss * 1024,
            user_s=usage.ru_utime,
            system_s=usage.ru_stime,
        )
    if error is not None:
        record["error"] = error
        print(f"build-anatomy: {error}", file=sys.stderr)
    if record.get("output"):
        record["output_signature"] = output_signature(Path(record["output"]))
    try:
        write_record(directory / f"{record['id']}.json", record)
    except OSError as exc:
        # Do not turn a successful compilation into a failed build if the
        # measurement disk fills up. The missing coverage is visible in reports.
        print(f"build-anatomy: could not save measurement: {exc}", file=sys.stderr)
    return returncode


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("directory", type=Path)
    parser.add_argument("command", nargs=argparse.REMAINDER)
    args = parser.parse_args()
    if not sys.platform.startswith("linux"):
        parser.error("Resource capture currently supports Linux only")
    if not args.command:
        parser.error("A compiler command is required")
    exit_with_status(measure(args.directory, args.command))


if __name__ == "__main__":
    main()
