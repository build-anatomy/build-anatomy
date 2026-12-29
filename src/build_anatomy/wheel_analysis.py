"""Pure, additive views over complete wheel observations.

Categories and directory views are alternative breakdowns, not extra bytes.
Names supply hints, never proof of a binary format or exported Python symbols.
"""

from __future__ import annotations

from dataclasses import asdict
from pathlib import PurePosixPath
import re
from typing import Any

from .wheel_observations import WheelObservation
from .wheel_size import SOURCE_SUFFIXES, category as legacy_category

CLASSIFICATION_VERSION = 1
CATEGORIES = {
    "metadata": "Distribution metadata",
    "tests": "Tests",
    "bundled-libraries": "Bundled native libraries",
    "extensions": "Likely Python extensions",
    "native": "Other native files",
    "python": "Python code",
    "stubs": "Type stubs",
    "development": "Headers and development sources",
    "data": "Data files",
    "other": "Other files",
}
METRICS = ("compressed_bytes", "uncompressed_bytes")


def native_candidate(path: str) -> str | None:
    name = path.lower()
    if re.search(r"\.so(?:\.\d+)*$", name):
        return "shared-object"
    for suffixes, label in (
        ((".pyd", ".dll", ".exe"), "pe"),
        ((".dylib",), "mach-o"),
        ((".a", ".lib"), "archive"),
        ((".wasm",), "wasm"),
    ):
        if name.endswith(suffixes):
            return label
    return None


def classify(path: str) -> dict[str, Any]:
    parts = path.split("/")
    lower = [p.lower() for p in parts]
    native = native_candidate(path)
    test = legacy_category(path) == "tests"
    relocated = len(parts) > 2 and lower[0].endswith(".data")
    slot = lower[1] if relocated else None
    logical = "/".join(parts[2:]) if slot in {"purelib", "platlib"} else path
    if lower[0].endswith((".dist-info", ".egg-info")):
        primary = "metadata"
        logical = ".dist-info/" + "/".join(parts[1:])
    elif test:
        primary = "tests"
    elif native and any(p.endswith((".libs", ".dylibs")) for p in lower[:-1]):
        primary = "bundled-libraries"
    elif native and (
        path.lower().endswith(".pyd")
        or re.search(r"\.(?:cpython-[^.]+|cp\d+[^.]*|abi3)\.so$", path.lower())
    ):
        primary = "extensions"
    elif native:
        primary = "native"
    elif slot == "headers":
        primary = "development"
    elif slot in {"scripts", "data"}:
        primary = "data" if slot == "data" else "other"
    elif path.lower().endswith((".py", ".pyc", ".pyo")):
        primary = "python"
    elif path.lower().endswith(".pyi"):
        primary = "stubs"
    elif (
        PurePosixPath(path).suffix.lower() in SOURCE_SUFFIXES or parts[-1] == "py.typed"
    ):
        primary = "development"
    elif legacy_category(path) == "data":
        primary = "data"
    else:
        primary = "other"
    if relocated and slot not in {"purelib", "platlib"}:
        logical = ".data/" + "/".join(parts[1:])
    return dict(
        category=primary, native_candidate=native, is_test=test, package_path=logical
    )


def aggregate(rows: list[dict[str, Any]], field: str) -> list[dict[str, Any]]:
    groups: dict[str, dict[str, Any]] = {}
    for row in rows:
        key = row[field]
        group = groups.setdefault(
            key, dict(name=key, file_count=0, compressed_bytes=0, uncompressed_bytes=0)
        )
        group["file_count"] += 1
        for metric in METRICS:
            group[metric] += row[metric]
    return [groups[key] for key in sorted(groups)]


def inspect_wheel(wheel: WheelObservation) -> dict[str, Any]:
    files = []
    for member in sorted(wheel.members, key=lambda m: m.path):
        row: dict[str, Any] = asdict(member) | classify(member.path)
        logical = row["package_path"]
        row["package"] = logical.split("/")[0] if "/" in logical else "(root files)"
        files.append(row)
    return dict(
        filename=wheel.filename,
        identity=asdict(wheel.identity) if wheel.identity else None,
        sha256=wheel.sha256,
        totals=dict(
            archive_bytes=wheel.archive_bytes,
            compressed_bytes=wheel.compressed_bytes,
            uncompressed_bytes=wheel.uncompressed_bytes,
            overhead_bytes=wheel.overhead_bytes,
            file_count=len(wheel.members),
        ),
        categories=aggregate(files, "category"),
        packages=aggregate(files, "package"),
        files=files,
        warnings=[]
        if wheel.identity
        else [
            "Wheel filename identity is unknown; no distribution or compatibility tags were inferred."
        ],
    )


def top_rows(rows: list[dict[str, Any]], metric: str, top: int) -> list[dict[str, Any]]:
    return sorted(rows, key=lambda r: (-r[metric], r.get("path", r.get("name", ""))))[
        :top
    ]


def inspection_text(wheel: WheelObservation, top: int = 10) -> str:
    view = inspect_wheel(wheel)
    ident = wheel.identity
    lines = [
        wheel.filename,
        f"Identity: {ident.distribution} {ident.version}"
        if ident
        else "Identity: unknown",
    ]
    if ident:
        lines += [
            f"Build tag: {ident.build_tag or 'none'}",
            "Tags: " + ", ".join(ident.tags),
        ]
    lines += [
        f"Download: {wheel.archive_bytes:,} bytes",
        f"Unpacked payload: {wheel.uncompressed_bytes:,} bytes",
        f"Files: {len(wheel.members):,}; ZIP overhead: {wheel.overhead_bytes:,} bytes",
        "Declared ZIP sizes; payload integrity and wheel compliance are not verified.",
    ]
    for title, rows in [
        ("Categories", view["categories"]),
        ("Package directories", view["packages"]),
        ("Files", view["files"]),
    ]:
        lines += ["", title + " (compressed / unpacked bytes):"]
        selected = top_rows(rows, "uncompressed_bytes", top)
        for row in selected:
            name = row.get("name", "")
            label = row.get("path", CATEGORIES.get(name, name))
            lines.append(
                f"  {row['compressed_bytes']:>12,} / {row['uncompressed_bytes']:>12,}  {label}"
            )
        if len(selected) < len(rows):
            remaining = {
                m: sum(r[m] for r in rows) - sum(r[m] for r in selected)
                for m in METRICS
            }
            lines.append(
                f"  {remaining['compressed_bytes']:>12,} / {remaining['uncompressed_bytes']:>12,}  Remaining {len(rows) - len(selected)} entries"
            )
    return "\n".join(lines)
