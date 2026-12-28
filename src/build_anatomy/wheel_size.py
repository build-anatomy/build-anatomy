"""Account for wheel contents using ZIP metadata, without extracting files."""

from __future__ import annotations

from collections import defaultdict
from pathlib import Path, PurePosixPath
import re
import zipfile


# Classification is deliberately conservative: unknown formats remain visible
# in the remainder instead of being presented as removable package data.
DATA_SUFFIXES = {
    ".csv",
    ".tsv",
    ".txt",
    ".dat",
    ".data",
    ".bin",
    ".json",
    ".yaml",
    ".yml",
    ".toml",
    ".ini",
    ".cfg",
    ".xml",
    ".html",
    ".css",
    ".js",
    ".map",
    ".npy",
    ".npz",
    ".mat",
    ".mtx",
    ".arff",
    ".fits",
    ".h5",
    ".hdf5",
    ".nc",
    ".parquet",
    ".pkl",
    ".pickle",
    ".db",
    ".sqlite",
    ".sqlite3",
    ".png",
    ".jpg",
    ".jpeg",
    ".gif",
    ".svg",
    ".ico",
    ".pdf",
    ".ttf",
    ".otf",
    ".woff",
    ".woff2",
    ".mo",
    ".po",
    ".pem",
    ".gz",
    ".bz2",
    ".xz",
    ".zip",
    ".zst",
}
SOURCE_SUFFIXES = {
    ".c",
    ".cc",
    ".cpp",
    ".cxx",
    ".h",
    ".hh",
    ".hpp",
    ".hxx",
    ".f",
    ".f90",
    ".f95",
    ".inc",
    ".pyx",
    ".pxd",
    ".pxi",
    ".cmake",
}


def category(filename: str) -> str:
    """Assign each member once, with tests taking precedence over file type."""
    path = PurePosixPath(filename)
    parts = tuple(p.lower() for p in path.parts)
    relocated_data = False
    if any(p.endswith((".dist-info", ".egg-info")) for p in parts):
        return "remainder"
    if len(parts) >= 2 and parts[0].endswith(".data"):
        # Wheel installers relocate these members outside the archive root.
        # Purelib/platlib still contain package files; scripts and headers don't.
        if parts[1] == "data":
            relocated_data = True
        elif parts[1] not in {"purelib", "platlib"}:
            return "remainder"
        parts = parts[2:]
    basename = path.name.lower().split(".")[0]
    if (
        any(p in {"test", "tests", "testing"} for p in parts[:-1])
        or basename in {"test", "_test", "conftest"}
        or basename.startswith(("test_", "_test_"))
        or basename.endswith(("_test", "_tests"))
    ):
        return "tests"
    if relocated_data:
        return "data"
    suffix = path.suffix.lower()
    if suffix in {".py", ".pyi", ".pyc", ".pyo"}:
        return "python"
    if suffix in {".pyd", ".dll", ".dylib", ".a", ".lib", ".exe", ".wasm"} or re.search(
        r"\.so(?:\.\d+)*$", path.name.lower()
    ):
        return "binary"
    if suffix in SOURCE_SUFFIXES or path.name.lower() == "py.typed":
        return "remainder"
    if suffix in DATA_SUFFIXES or any(
        p in {"data", "datasets", "resources", "templates"} for p in parts[:-1]
    ):
        return "data"
    return "remainder"


def analyze_wheel(wheel: Path, *, top_binaries: int = 10) -> dict:
    """Return disjoint groups that sum to archive and unpacked payload sizes.

    ZIP's central directory supplies both sizes without decompression or a
    second build. Unpacked payload is a useful installed-size estimate, not
    filesystem block usage: installers can add bytecode, scripts and metadata.
    Select the same largest binaries by unpacked size for both distributions so
    users can compare them without categories changing between the two views.
    """
    if top_binaries < 0:
        raise ValueError("The number of separately listed binaries must be nonnegative")
    with zipfile.ZipFile(wheel) as archive:
        files = [
            {
                "path": info.filename,
                "installed_bytes": info.file_size,
                "wheel_bytes": info.compress_size,
                "category": category(info.filename),
            }
            for info in archive.infolist()
            if not info.is_dir()
        ]
    if len({file["path"] for file in files}) != len(files):
        raise ValueError("Duplicate wheel members make installed sizes ambiguous")
    wheel_bytes = wheel.stat().st_size
    return analyze_members(wheel.name, wheel_bytes, files, top_binaries=top_binaries)


def analyze_members(
    name: str, wheel_bytes: int, files: list[dict], *, top_binaries: int = 10
) -> dict:
    """Classify recorded ZIP member observations without the original archive."""
    files = [dict(f) for f in files]
    overhead = wheel_bytes - sum(file["wheel_bytes"] for file in files)
    if overhead < 0:
        raise ValueError("Wheel member sizes exceed the archive size")
    largest = sorted(
        (file for file in files if file["category"] == "binary"),
        key=lambda file: (-file["installed_bytes"], file["path"]),
    )[:top_binaries]
    separate = {file["path"]: f"binary-{i}" for i, file in enumerate(largest)}
    members = defaultdict(list)
    for file in files:
        group = separate.get(file["path"], file["category"])
        # Smaller binaries join the remainder; test extensions stay in tests.
        file["group"] = "remainder" if group == "binary" else group
        members[file["group"]].append(file)
    definitions = [
        (separate[file["path"]], file["path"], "binary") for file in largest
    ] + [
        ("tests", "Test suite", "tests"),
        ("python", "Python code", "python"),
        ("data", "Data files", "data"),
        ("remainder", "Remainder", "remainder"),
    ]
    groups = []
    for key, label, kind in definitions:
        selected = members[key]
        compressed = sum(file["wheel_bytes"] for file in selected)
        if key == "remainder":
            # ZIP headers, central directory, comments and directory entries
            # occupy download bytes, but add no installed file payload.
            compressed += overhead
        if not selected and not compressed:
            continue
        groups.append(
            {
                "id": key,
                "label": label,
                "kind": kind,
                "file_count": len(selected),
                "installed_bytes": sum(file["installed_bytes"] for file in selected),
                "wheel_bytes": compressed,
            }
        )
    groups.sort(key=lambda group: (-group["installed_bytes"], group["label"]))
    return {
        "schema_version": 1,
        "wheel": name,
        "wheel_bytes": wheel_bytes,
        "installed_bytes": sum(file["installed_bytes"] for file in files),
        "file_count": len(files),
        "archive_overhead_bytes": overhead,
        "top_binaries": top_binaries,
        "groups": groups,
        "files": files,
    }
