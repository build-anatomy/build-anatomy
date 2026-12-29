"""Bounded Bloaty adapter and pure CSV interpretation for ELF files.

No subprocess runs at import time. Raw output and local executable paths are
never part of portable evidence. Both file and VM sizes are tool observations;
VM sizes are not estimates of runtime RSS.
"""

from __future__ import annotations

from dataclasses import asdict, dataclass
import csv
import hashlib
import io
import os
from pathlib import Path
import re
import selectors
import shutil
import signal
import struct
import subprocess
import time

SECTION_KEY = "build-anatomy.bloaty.sections/1"
SYMBOL_KEY = "build-anatomy.bloaty.symbols/1"
KEYS = (SECTION_KEY, SYMBOL_KEY)
MAX_OUTPUT = 8 * 1024 * 1024
MAX_LABEL = 4096
MAX_SYMBOLS = 100


@dataclass(frozen=True)
class Config:
    max_binary_bytes: int = 256 * 1024**2
    max_total_bytes: int = 1024**3
    max_candidates: int = 256
    max_tool_output_bytes: int = 32 * 1024**2
    timeout_seconds: int = 30
    total_timeout_seconds: int = 300


def validate_config(values: dict) -> None:
    defaults = asdict(Config())
    if values.keys() - defaults.keys():
        raise ValueError(
            "Unknown Bloaty limit: "
            + ", ".join(sorted(values.keys() - defaults.keys()))
        )
    if any(type(value) is not int or value <= 0 for value in values.values()):
        raise ValueError("Bloaty limits must be positive integers")


@dataclass(frozen=True)
class Row:
    label: str
    file_bytes: int
    vm_bytes: int
    kind: str = "section"


class ToolError(ValueError):
    """A bounded, path-free diagnostic safe to retain in observations."""

    def __init__(self, code: str):
        self.code = code
        super().__init__(code)


def parse_csv(text: str, source: str) -> list[Row]:
    if source not in {"sections", "symbols"}:
        raise ValueError("Unknown Bloaty data source")
    try:
        reader = csv.reader(io.StringIO(text), strict=True)
        header = next(reader)
        if len(header) != 3 or set(header) != {source, "filesize", "vmsize"}:
            raise ToolError("invalid_csv_header")
        result: dict[str, Row] = {}
        for fields in reader:
            if len(fields) != 3:
                raise ToolError("invalid_csv_row")
            record = dict(zip(header, fields))
            label = record[source]
            if not label or len(label) > MAX_LABEL or "\x00" in label:
                raise ToolError("invalid_label")
            sizes = [record["filesize"], record["vmsize"]]
            if any(
                not re.fullmatch(r"[0-9]+", size) or len(size) > 20 for size in sizes
            ):
                raise ToolError("invalid_size")
            file_bytes, vm_bytes = map(int, sizes)
            # CSV from Bloaty 1.1 has no TOTAL row. Every row is additive,
            # including [Unmapped], [ELF Headers] and per-segment labels.
            kind = "section"
            if source == "symbols":
                kind = (
                    "other"
                    if re.fullmatch(r"\[(?:\d+ )?Others?\]", label)
                    else "synthetic"
                    if label.startswith("[")
                    else "symbol"
                )
            previous = result.get(label, Row(label, 0, 0, kind))
            result[label] = Row(
                label,
                previous.file_bytes + file_bytes,
                previous.vm_bytes + vm_bytes,
                kind,
            )
        if not result:
            raise ToolError("empty_csv")
        return sorted(result.values(), key=lambda row: (-row.file_bytes, row.label))
    except (csv.Error, StopIteration, UnicodeError) as exc:
        raise ToolError("invalid_csv") from exc


def elf_header(header: bytes) -> dict[str, int] | None:
    if len(header) < 20 or header[:4] != b"\x7fELF":
        return None
    if header[4] not in (1, 2) or header[5] not in (1, 2) or header[6] != 1:
        return None
    if len(header) < (52 if header[4] == 1 else 64):
        return None
    kind, machine = struct.unpack_from("<HH" if header[5] == 1 else ">HH", header, 16)
    if kind not in (2, 3):
        return None
    return {"class": 32 if header[4] == 1 else 64, "machine": machine}


def run_bounded(
    argv: list[str], timeout: float, *, max_output: int = MAX_OUTPUT
) -> str:
    """Drain both pipes concurrently, killing the process group on any failure.

    communicate(timeout=...) alone does not bound memory. Reads are incremental
    and count stderr too, even though its potentially private text is discarded.
    """
    if os.name != "posix":
        raise ToolError("unsupported_host")
    deadline = time.monotonic() + timeout
    try:
        process = subprocess.Popen(
            argv,
            stdin=subprocess.DEVNULL,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            start_new_session=True,
            env={"PATH": os.environ.get("PATH", ""), "LC_ALL": "C", "LANG": "C"},
        )
    except OSError as exc:
        raise ToolError("launch_failed") from exc
    output = bytearray()
    count = 0
    assert process.stdout is not None and process.stderr is not None
    try:
        with selectors.DefaultSelector() as selector:
            selector.register(process.stdout, selectors.EVENT_READ, True)
            selector.register(process.stderr, selectors.EVENT_READ, False)
            while selector.get_map():
                remaining = deadline - time.monotonic()
                if remaining <= 0:
                    raise ToolError("timeout")
                for key, _ in selector.select(min(remaining, 0.1)):
                    chunk = os.read(key.fd, 65536)
                    if not chunk:
                        selector.unregister(key.fileobj)
                        continue
                    count += len(chunk)
                    if count > max_output:
                        raise ToolError("output_limit")
                    if key.data:
                        output.extend(chunk)
            try:
                status = process.wait(timeout=max(0.001, deadline - time.monotonic()))
            except subprocess.TimeoutExpired as exc:
                raise ToolError("timeout") from exc
            if status:
                raise ToolError("nonzero_exit")
        try:
            return output.decode("utf-8", errors="strict")
        except UnicodeError as exc:
            raise ToolError("invalid_encoding") from exc
    except BaseException:
        try:
            os.killpg(process.pid, signal.SIGKILL)
        except ProcessLookupError:
            pass
        process.wait()
        raise
    finally:
        if process.stdout:
            process.stdout.close()
        if process.stderr:
            process.stderr.close()


class Runner:
    """One resolved executable, deadline and content cache per opt-in operation."""

    def __init__(self, config: Config, symbols: int = 0):
        if not 0 <= symbols <= MAX_SYMBOLS:
            raise ValueError(f"Symbol limit must be between 1 and {MAX_SYMBOLS}")
        self.config = config
        self.symbols = symbols
        self.deadline = time.monotonic() + config.total_timeout_seconds
        self.expanded_bytes = 0
        self.output_bytes = 0
        self.candidates = 0
        self.cache: dict[tuple[str, str], dict] = {}
        executable = shutil.which("bloaty")
        if executable is None:
            raise ValueError(
                "Bloaty was requested but is not on PATH. Install conda-forge::bloaty (e.g. pixi add bloaty) or provide an external bloaty executable on PATH."
            )
        self.executable = str(Path(executable).resolve())
        with Path(self.executable).open("rb") as stream:
            digest = hashlib.file_digest(stream, "sha256").hexdigest()
        version = None
        try:
            text = self.run(["--version"])
            match = re.fullmatch(r"Bloaty McBloatface ([\w.+-]+)\s*", text)
            if match and len(match[1]) <= 128:
                version = match[1]
        except ToolError:
            pass  # Some builds have no version flag; fingerprint stays authoritative.
        self.tool = {"name": "bloaty", "version": version, "sha256": digest}

    def run(self, args: list[str]) -> str:
        remaining = self.deadline - time.monotonic()
        if remaining <= 0:
            raise ToolError("overall_timeout")
        budget = min(MAX_OUTPUT, self.config.max_tool_output_bytes - self.output_bytes)
        if budget <= 0:
            raise ToolError("output_budget")
        try:
            text = run_bounded(
                [self.executable, *args],
                min(self.config.timeout_seconds, remaining),
                max_output=budget,
            )
        except ToolError:
            # A failed query may have emitted bytes before validation/timeout.
            # Charge its allowance conservatively; successful text is exact.
            self.output_bytes += budget
            raise
        self.output_bytes += len(text.encode("utf-8"))
        return text

    def options(self, source: str) -> dict:
        return {
            "source": source,
            "limit": self.symbols if source == "symbols" else 0,
            "sort": "file",
            "demangle": "full",
        }

    def result(
        self,
        source: str,
        status: str,
        reason: str | None,
        *,
        size=None,
        digest=None,
        elf=None,
        rows=(),
    ) -> dict:
        return {
            "status": status,
            "reason": reason,
            "tool": self.tool,
            "options": self.options(source),
            "input_sha256": digest,
            "input_file_bytes": size,
            "elf": elf,
            "rows": [asdict(row) for row in rows],
        }

    def analyze(self, path: Path, size: int, digest: str, elf: dict) -> dict:
        results = {}
        for source, key in [
            ("sections", SECTION_KEY),
            *([("symbols", SYMBOL_KEY)] if self.symbols else []),
        ]:
            cache_key = (digest, source)
            if cache_key not in self.cache:
                try:
                    rows = parse_csv(
                        self.run(
                            [
                                "-d",
                                source,
                                "-s",
                                "file",
                                "-n",
                                str(self.options(source)["limit"]),
                                "--demangle=full",
                                "--csv",
                                str(path.resolve()),
                            ]
                        ),
                        source,
                    )
                    if sum(row.file_bytes for row in rows) != size:
                        raise ToolError("non_reconciling")
                    result = self.result(
                        source, "ok", None, size=size, digest=digest, elf=elf, rows=rows
                    )
                except ToolError as exc:
                    result = self.result(
                        source,
                        "skipped"
                        if exc.code in {"overall_timeout", "output_budget"}
                        else "failed",
                        exc.code,
                        size=size,
                        digest=digest,
                        elf=elf,
                    )
                self.cache[cache_key] = result
            results[key] = {"producer": "build-anatomy", "data": self.cache[cache_key]}
        return results
