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
import posixpath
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
COMPILEUNIT_KEY = "build-anatomy.bloaty.compileunits/1"
SOURCES = {
    SECTION_KEY: "sections",
    SYMBOL_KEY: "symbols",
    COMPILEUNIT_KEY: "compileunits",
}
KEYS = tuple(SOURCES)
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
        self.output_bytes: int | None = None
        super().__init__(code)


def parse_csv(text: str, source: str) -> list[Row]:
    if source not in SOURCES.values():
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
            if source != "sections":
                kind = (
                    "other"
                    if re.fullmatch(r"\[(?:\d+ )?Others?\]", label)
                    else "synthetic"
                    if label.startswith("[")
                    else "symbol"
                    if source == "symbols"
                    else "compileunit"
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
) -> tuple[str, int]:
    """Drain both pipes concurrently, killing the process group on any failure.

    communicate(timeout=...) alone does not bound memory. Reads are incremental
    and count stderr too, even though its potentially private text is discarded.
    Return stdout and the combined byte count for the operation-wide budget.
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
    diagnostic = bytearray()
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
                    elif len(diagnostic) < 4096:
                        diagnostic.extend(chunk[: 4096 - len(diagnostic)])
            try:
                status = process.wait(timeout=max(0.001, deadline - time.monotonic()))
            except subprocess.TimeoutExpired as exc:
                raise ToolError("timeout") from exc
            if status:
                # Recognize only a fixed diagnostic; never retain stderr paths.
                reason = (
                    "unsupported_debug_format"
                    if b"Data is in new DWARF format we don't understand" in diagnostic
                    else "nonzero_exit"
                )
                raise ToolError(reason)
        try:
            return output.decode("utf-8", errors="strict"), count
        except UnicodeError as exc:
            raise ToolError("invalid_encoding") from exc
    except BaseException as exc:
        if isinstance(exc, ToolError):
            exc.output_bytes = count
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
        # Only build capture enables source attribution. Standalone wheel
        # exports have no source-root context and remain sections/symbols only.
        self.debug_roots: dict[str, str] | None = None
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
            text, output_bytes = run_bounded(
                [self.executable, *args],
                min(self.config.timeout_seconds, remaining),
                max_output=budget,
            )
        except ToolError as exc:
            # Repeated unsupported DWARF results must not exhaust the budget
            # as though each had produced 8 MiB. The bounded reader counts both
            # streams, even on failure; unknown failures retain the safe bound.
            self.output_bytes += (
                exc.output_bytes if exc.output_bytes is not None else budget
            )
            raise
        self.output_bytes += output_bytes
        return text

    def options(self, source: str) -> dict:
        return {
            "source": source,
            "limit": self.symbols
            if source == "symbols"
            else 20
            if source == "compileunits"
            else 0,
            "sort": "file" if source == "sections" else "vm",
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
            *(
                [("compileunits", COMPILEUNIT_KEY)]
                if self.debug_roots is not None
                else []
            ),
        ]:
            cache_key = (digest, source)
            if cache_key not in self.cache:
                try:
                    if source == "compileunits":
                        section_result = results[SECTION_KEY]["data"]
                        if section_result["status"] != "ok":
                            raise ToolError("sections_unavailable")
                        if not any(
                            r["label"] in {".debug_info", ".zdebug_info"}
                            for r in section_result["rows"]
                        ):
                            raise ToolError("no_debug_info")
                    rows = parse_csv(
                        self.run(
                            [
                                "-d",
                                source,
                                "-s",
                                self.options(source)["sort"],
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
                    if source == "compileunits":
                        rows = portable_compileunits(rows, self.debug_roots or {})
                    result = self.result(
                        source, "ok", None, size=size, digest=digest, elf=elf, rows=rows
                    )
                except ToolError as exc:
                    result = self.result(
                        source,
                        "unavailable"
                        if exc.code
                        in {
                            "no_debug_info",
                            "unsupported_debug_format",
                            "sections_unavailable",
                        }
                        else "skipped"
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


def portable_compileunits(rows: list[Row], roots: dict[str, str]) -> list[Row]:
    """Keep source-relative labels; never publish compiler-machine roots.

    This is lexical normalization, not filesystem access. Unknown absolute or
    escaping paths get an opaque directory token so same-named external sources
    do not collapse into one row. Prefix maps supplied at build time still work.
    """
    result: dict[str, Row] = {}
    for row in rows:
        label = row.label
        if row.kind == "compileunit":
            label = posixpath.normpath(label.replace("\\", "/"))
            # A relative DWARF label need not be relative to the build root
            # (individual commands can have other working directories). Do not
            # invent a source identity by resolving it against that root.
            for name, root in sorted(roots.items(), key=lambda item: -len(item[1])):
                prefix = root.replace("\\", "/").rstrip("/") + "/"
                if label.startswith(prefix):
                    label = name + "/" + label[len(prefix) :]
                    break
            else:
                if label.startswith(("/", "../")) or re.match(r"^[A-Za-z]:/", label):
                    token = hashlib.sha256(
                        posixpath.dirname(label).encode()
                    ).hexdigest()[:12]
                    label = f"external/{token}/{posixpath.basename(label)}"
            if len(label) > MAX_LABEL:
                token = hashlib.sha256(label.encode()).hexdigest()[:12]
                label = label[: MAX_LABEL - 13] + "~" + token
        previous = result.get(label, Row(label, 0, 0, row.kind))
        result[label] = Row(
            label,
            previous.file_bytes + row.file_bytes,
            previous.vm_bytes + row.vm_bytes,
            row.kind,
        )
    return sorted(result.values(), key=lambda r: (-r.vm_bytes, r.label))
