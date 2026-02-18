"""Core analysis functionality for ninja build logs."""

from __future__ import annotations

import re
from pathlib import Path
from typing import TYPE_CHECKING, Any

import pandas as pd

if TYPE_CHECKING:
    from .ninja_parser import NinjaBuildFile


def parse_ninja_log(log_path: str | Path) -> pd.DataFrame:
    """Parse a .ninja_log file into a DataFrame.

    The ninja log format is tab-separated with columns:
    start_time, end_time, mtime, target, hash

    Times are in milliseconds.
    """
    log_path = Path(log_path)

    records = []
    with open(log_path) as f:
        for line in f:
            # Skip the header line
            if line.startswith("#"):
                continue

            parts = line.strip().split("\t")
            if len(parts) >= 4:
                start_ms = int(parts[0])
                end_ms = int(parts[1])
                target = parts[3]

                records.append(
                    {
                        "start_ms": start_ms,
                        "end_ms": end_ms,
                        "duration_ms": end_ms - start_ms,
                        "target": target,
                    }
                )

    return pd.DataFrame(records)


def analyze_build_log(log_path: str | Path) -> dict[str, Any]:
    """Analyze a ninja build log and return summary statistics.

    Args:
        log_path: Path to the .ninja_log file

    Returns:
        Dictionary with analysis results including:
        - total_time: Total build time in seconds
        - total_targets: Number of targets built
        - slowest_targets: List of slowest targets with their durations
    """
    df = parse_ninja_log(log_path)

    if df.empty:
        return {
            "total_time": 0.0,
            "total_targets": 0,
            "slowest_targets": [],
        }

    # Calculate total wall-clock time (from first start to last end)
    total_time_ms = df["end_ms"].max() - df["start_ms"].min()

    # Sort by duration to find slowest targets
    df_sorted = df.sort_values("duration_ms", ascending=False)

    slowest_targets = [
        {
            "name": row["target"],
            "duration": row["duration_ms"] / 1000.0,
        }
        for _, row in df_sorted.iterrows()
    ]

    return {
        "total_time": total_time_ms / 1000.0,
        "total_targets": len(df),
        "slowest_targets": slowest_targets,
    }


def analyze_extension_modules(
    ninja_build: "NinjaBuildFile",
    log_df: pd.DataFrame,
    build_dir: Path | None = None,
) -> list[dict[str, Any]]:
    """Analyze cumulative build time for Python extension modules.

    Finds all .cpython-*.so files that are install targets (in the 'all' target)
    and computes cumulative build time by summing durations of all transitive
    dependencies.

    Args:
        ninja_build: Parsed NinjaBuildFile object
        log_df: DataFrame from parse_ninja_log()
        build_dir: Path to build directory (for file size calculation)

    Returns:
        List of dicts with 'name', 'path', 'cumulative_time' (in seconds),
        and 'file_size_mb' (in MB), sorted by cumulative_time descending
    """
    # Find extension modules from 'all' target
    # Extension modules end with .so (Linux/macOS) or .pyd (Windows)
    extension_paths: list[str] = []
    for stmt in ninja_build.build_statements:
        if "all" in stmt.outputs:
            extension_paths = [
                f
                for f in stmt.inputs
                if ".cpython" in f and (f.endswith(".so") or f.endswith(".pyd"))
            ]
            break

    if not extension_paths:
        return []

    # Build target -> duration lookup
    target_times: dict[str, int] = dict(zip(log_df["target"], log_df["duration_ms"]))

    results: list[dict[str, Any]] = []
    for ext_path in extension_paths:
        # Get all transitive dependencies
        all_deps = ninja_build.get_all_dependencies(ext_path)

        # Sum times: extension itself + all dependencies
        cumulative_ms = target_times.get(ext_path, 0)
        for dep in all_deps:
            cumulative_ms += target_times.get(dep, 0)

        # Extract module name from path
        module_name = _extract_module_name(ext_path)

        # Get file size if build_dir is provided
        file_size_mb: float | None = None
        if build_dir:
            full_path = build_dir / ext_path
            if full_path.exists():
                file_size_mb = full_path.stat().st_size / (1024 * 1024)

        results.append(
            {
                "name": module_name,
                "path": ext_path,
                "cumulative_time": cumulative_ms / 1000.0,
                "file_size_mb": file_size_mb,
            }
        )

    # Sort by cumulative time descending
    results.sort(key=lambda x: x["cumulative_time"], reverse=True)
    return results


def _extract_module_name(path: str) -> str:
    """Extract Python module name from extension path.

    Args:
        path: Path like 'scipy/special/cython_special.cpython-314-x86_64-linux-gnu.so'
              or 'scipy/special/cython_special.cpython-314-win_amd64.pyd'

    Returns:
        Module name like 'scipy.special.cython_special'
    """
    # Remove .cpython-*.so or .cpython-*.pyd suffix
    name = re.sub(r"\.cpython-[^.]+\.(so|pyd)$", "", path)
    # Convert path separators to dots (handle both / and \)
    name = name.replace("/", ".").replace("\\", ".")
    return name
