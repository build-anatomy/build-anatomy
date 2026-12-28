"""Capture Ninja's compiler dependency database without rebuilding anything.

Use Ninja's text interface, not its private binary .ninja_deps format. Capture
while outputs still exist: Ninja labels records STALE after object cleanup.
The saved snapshot remains usable after cleanup, but only with the same build
log and manifests. This also lets a report outside a build container use the
dependencies collected by that container's Ninja.
"""

from __future__ import annotations

from collections import Counter
import hashlib
import json
import os
from pathlib import Path
import posixpath
import re
import shutil
import subprocess
import warnings

from .ninja_parser import NinjaBuildFile, parse_ninja_file


SNAPSHOT = "compiler-deps.json"
_HEADER = re.compile(r"^(.*): #deps (\d+), deps mtime (\d+) \((VALID|STALE)\)$")


def parse_deps(text: str) -> dict[str, dict]:
    """Read `ninja -t deps`; reject truncated/unrecognized records.

    Paths can contain spaces and colons (including Windows drive letters).
    Only the four-space dependency prefix is removed, not path whitespace.
    """
    records: dict[str, dict] = {}
    lines = iter(text.splitlines())
    for line in lines:
        if not line:
            continue
        match = _HEADER.fullmatch(line)
        if not match:
            raise ValueError(f"Unrecognized ninja -t deps record: {line!r}")
        output, count, mtime, status = match.groups()
        dependencies = []
        for _ in range(int(count)):
            dependency = next(lines, "")
            if not dependency.startswith("    ") or len(dependency) == 4:
                raise ValueError(f"Incomplete dependency record for {output!r}")
            dependencies.append(posixpath.normpath(dependency[4:]))
        output = posixpath.normpath(output)
        if output in records:
            raise ValueError(f"Duplicate dependency record for {output!r}")
        records[output] = {
            "status": status,
            "mtime": int(mtime),
            "inputs": dependencies,
        }
    return records


def _fingerprint(build_dir: Path, build: NinjaBuildFile) -> dict:
    # Hash contents, not timestamps: moving an artifact must not invalidate it.
    # Missing dyndeps are included too, so their later appearance invalidates a
    # snapshot. We deliberately don't hash objects: snapshots survive cleanup.
    result = {}
    for name in sorted(set(build.manifest_files) | {".ninja_log"}):
        path = build_dir / name
        result[name] = (
            hashlib.sha256(path.read_bytes()).hexdigest() if path.exists() else None
        )
    return result


def capture_dependencies(
    build_dir: Path,
    build: NinjaBuildFile | None = None,
    *,
    ninja: str | None = None,
    persist: bool = True,
) -> dict:
    """Capture a fresh snapshot after a build, before deleting its objects.

    Collection failure is recorded rather than failing an otherwise useful
    timing report. No shell is involved and `-t deps` executes no build rules.
    This module has only standard-library dependencies, for wheel containers.
    """
    build_dir = Path(build_dir).resolve()
    build = build if build is not None else parse_ninja_file(build_dir / "build.ninja")
    snapshot = {
        "schema_version": 1,
        "fingerprint": _fingerprint(build_dir, build),
        "records": {},
        "error": None,
    }
    if any(stmt.deps for stmt in build.build_statements):
        executable = (
            ninja
            or os.environ.get("NINJA")
            or shutil.which("ninja")
            or shutil.which("ninja-build")
        )
        try:
            if executable is None:
                raise OSError(
                    "Ninja not found; put it on PATH or set NINJA to its executable"
                )
            process = subprocess.run(
                [executable, "-f", "build.ninja", "-t", "deps"],
                cwd=build_dir,
                capture_output=True,
                text=True,
                check=True,
            )
            # Ninja can recover a damaged deps log with a warning and exit 0.
            # Retain that warning instead of claiming complete coverage.
            snapshot["error"] = process.stderr.strip() or None
            snapshot["records"] = parse_deps(process.stdout)
        except (OSError, ValueError, subprocess.CalledProcessError) as exc:
            snapshot["error"] = (
                (exc.stderr or "").strip() or str(exc)
                if isinstance(exc, subprocess.CalledProcessError)
                else str(exc)
            )
    if not persist:
        return snapshot
    try:
        (build_dir / SNAPSHOT).write_text(json.dumps(snapshot) + "\n")
    except OSError as exc:
        warnings.warn(
            f"Cannot preserve compiler dependency snapshot: {exc}", stacklevel=2
        )
    return snapshot


def load_dependencies(build_dir: Path, build: NinjaBuildFile) -> None:
    """Reuse a matching snapshot, or read the live database without saving it.

    Only generated inputs add command-ordering edges. Keeping hundreds of
    thousands of system headers out of the graph avoids a huge Graphviz report;
    all file dependencies remain available in the snapshot for inspection.
    """
    build_dir = Path(build_dir)
    snapshot = None
    try:
        saved = json.loads((build_dir / SNAPSHOT).read_text())
        records = saved["records"]
        if (
            saved.get("schema_version") == 1
            and saved.get("fingerprint") == _fingerprint(build_dir, build)
            and not saved.get("error")
            and isinstance(records, dict)
            and all(
                isinstance(record, dict)
                and record.get("status") in ("VALID", "STALE")
                and isinstance(record.get("inputs"), list)
                and all(isinstance(path, str) for path in record["inputs"])
                for record in records.values()
            )
        ):
            snapshot = saved
    except (OSError, ValueError, AttributeError, KeyError, TypeError):
        pass
    if snapshot is None:
        # Only producers persist snapshots. Reporting an existing build must
        # not change its artifacts, even when no saved dependency data exists.
        snapshot = capture_dependencies(build_dir, build, persist=False)
    records = snapshot["records"]
    build.compiler_deps = {
        "statuses": {output: record["status"] for output, record in records.items()},
        # Retain complete inputs separately for header exposure analysis. The
        # scheduling/Graphviz graph still gets only generated-file edges below.
        "inputs": {
            output: record["inputs"]
            for output, record in records.items()
            if record["status"] == "VALID"
        },
        "error": snapshot.get("error"),
    }
    producers = {output for stmt in build.build_statements for output in stmt.outputs}
    for stmt in build.build_statements:
        stmt.discovered_deps = []
        record = records.get(stmt.outputs[0]) if stmt.deps else None
        if record and record["status"] == "VALID":
            known = set(stmt.inputs + stmt.implicit_deps + stmt.order_only_deps)
            stmt.discovered_deps = sorted((set(record["inputs"]) & producers) - known)


def dependency_coverage(build: NinjaBuildFile, nodes: set[int]) -> dict:
    """Report coverage only for executed commands and their prerequisites.

    A partial build need not have records for every manifest target. Conversely,
    an unmeasured prerequisite can connect two measured commands, so its record
    matters even though it carries zero duration in the model.
    """
    captured = build.compiler_deps or {}
    statuses = captured.get("statuses", {})
    counts = Counter()
    added = 0
    for node in nodes:
        if node >= len(build.build_statements):
            continue
        stmt = build.build_statements[node]
        if stmt.deps:
            counts[statuses.get(stmt.outputs[0], "MISSING").lower()] += 1
            added += len(stmt.discovered_deps)
        elif stmt.depfile:
            # Standalone depfiles aren't stored in .ninja_deps. Do not silently
            # treat such rules as covered by a successful `ninja -t deps` call.
            counts["depfile_only"] += 1
    expected = sum(counts.values())
    complete = counts["valid"] == expected and not (expected and captured.get("error"))
    notes = []
    if expected and not complete:
        detail = ", ".join(
            f"{counts[key]} {label}"
            for key, label in (
                ("missing", "missing"),
                ("stale", "stale"),
                ("depfile_only", "standalone depfiles (not exposed by ninja -t deps)"),
            )
            if counts[key]
        )
        notes.append(
            f"Compiler dependency coverage is incomplete: {counts['valid']} of {expected} relevant commands have valid records"
            + (f"; {detail}." if detail else ".")
            + " Generated-file dependencies and model metrics may be incomplete."
        )
        if captured.get("error"):
            notes.append(f"Dependency collection: {captured['error']}")
    return {
        "status": "complete" if complete else "incomplete",
        "expected": expected,
        "valid": counts["valid"],
        "missing": counts["missing"],
        "stale": counts["stale"],
        "depfile_only": counts["depfile_only"],
        "added_edges": added,
        "notes": notes,
    }
