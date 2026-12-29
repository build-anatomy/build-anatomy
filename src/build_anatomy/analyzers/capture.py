"""Opt-in live collection. Rendering and replay never import this module."""

from __future__ import annotations

import hashlib
from pathlib import Path
import stat
import tempfile
import time
import zipfile

from ..wheel_analysis import native_candidate
from ..wheel_observations import WheelObservation
from .bloaty import Runner, SECTION_KEY, SYMBOL_KEY, ToolError, elf_header
from .evidence import make_wheel_evidence


def skipped(
    runner: Runner,
    size: int | None,
    reason: str,
    status="skipped",
    digest=None,
    elf=None,
) -> dict:
    return {
        key: {
            "producer": "build-anatomy",
            "data": runner.result(
                source, status, reason, size=size, digest=digest, elf=elf
            ),
        }
        for source, key in [
            ("sections", SECTION_KEY),
            *([("symbols", SYMBOL_KEY)] if runner.symbols else []),
        ]
    }


def limit_reason(runner: Runner, size: int) -> str | None:
    if time.monotonic() >= runner.deadline:
        return "overall_timeout"
    if size > runner.config.max_binary_bytes:
        return "binary_size_limit"
    if runner.candidates >= runner.config.max_candidates:
        return "candidate_limit"
    if size > runner.config.max_total_bytes - runner.expanded_bytes:
        return "total_size_limit"
    runner.candidates += 1
    return None


def copy_and_analyze(stream, destination: Path, size: int, runner: Runner) -> dict:
    """Copy to a generated regular file, hashing and checking actual byte counts.

    Never preserve wheel names or permissions. Reading through EOF also makes
    ZipExtFile verify CRC. Charge partial reads, including conservative charges
    for a read which raises, so bad members cannot evade the cumulative budget.
    """
    digest = hashlib.sha256()
    count = 0
    header = b""
    with destination.open("wb") as target:
        while True:
            if time.monotonic() >= runner.deadline:
                raise ToolError("overall_timeout")
            amount = min(
                65536,
                size - count + 1,
                runner.config.max_total_bytes - runner.expanded_bytes + 1,
            )
            try:
                chunk = stream.read(amount)
            except Exception:
                runner.expanded_bytes += amount
                raise
            runner.expanded_bytes += len(chunk)
            if runner.expanded_bytes > runner.config.max_total_bytes:
                raise ToolError("total_size_limit")
            if not chunk:
                break
            count += len(chunk)
            if count > size:
                raise ToolError("input_size_mismatch")
            if len(header) < 64:
                header += chunk[: 64 - len(header)]
            digest.update(chunk)
            target.write(chunk)
    if count != size:
        raise ToolError("input_size_mismatch")
    elf = elf_header(header)
    if elf is None:
        return skipped(runner, size, "unsupported_elf", digest=digest.hexdigest())
    return runner.analyze(destination, size, digest.hexdigest(), elf)


def wheel_candidate(info: zipfile.ZipInfo) -> bool:
    if info.is_dir():
        return False
    if native_candidate(info.filename) == "shared-object":
        return True
    parts = info.filename.split("/")
    return (
        len(parts) > 2
        and parts[0].endswith(".data")
        and parts[1] == "scripts"
        and bool((info.external_attr >> 16) & 0o111)
        and native_candidate(info.filename) is None
    )


def capture_wheel(path: Path, wheel: WheelObservation, runner: Runner) -> dict:
    members = []
    with (
        path.open("rb") as source,
        tempfile.TemporaryDirectory(prefix="build-anatomy-elf-") as temporary,
    ):
        # Bind the central directory and every selected payload to the original
        # observation, including when a path has been replaced since inspection.
        if hashlib.file_digest(source, "sha256").hexdigest() != wheel.sha256:
            raise ValueError("Wheel changed since its inventory was read")
        source.seek(0)
        with zipfile.ZipFile(source) as archive:
            candidates = sorted(
                (i for i in archive.infolist() if wheel_candidate(i)),
                key=lambda i: (-i.file_size, i.filename),
            )
            destination = Path(temporary) / "binary"
            for info in candidates:
                size = info.file_size
                mode = info.external_attr >> 16
                reason = limit_reason(runner, size)
                if reason:
                    extensions = skipped(runner, size, reason)
                elif stat.S_IFMT(mode) not in (0, stat.S_IFREG):
                    extensions = skipped(runner, size, "non_regular_member", "failed")
                elif info.flag_bits & 1:
                    extensions = skipped(runner, size, "encrypted_member", "failed")
                else:
                    try:
                        with archive.open(info) as stream:
                            extensions = copy_and_analyze(
                                stream, destination, size, runner
                            )
                    except ToolError as exc:
                        extensions = skipped(
                            runner,
                            size,
                            exc.code,
                            "skipped"
                            if exc.code.endswith("limit")
                            or exc.code == "overall_timeout"
                            else "failed",
                        )
                    except (
                        OSError,
                        ValueError,
                        RuntimeError,
                        zipfile.BadZipFile,
                    ):
                        extensions = skipped(runner, size, "read_error", "failed")
                    finally:
                        destination.unlink(missing_ok=True)
                members.append(
                    dict(path=info.filename, file_bytes=size, extensions=extensions)
                )
        source.seek(0)
        if hashlib.file_digest(source, "sha256").hexdigest() != wheel.sha256:
            raise ValueError("Wheel changed during Bloaty analysis")
    return make_wheel_evidence(wheel, members, runner.config, runner.symbols)
