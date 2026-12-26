"""Core analysis functionality for ninja build logs."""

from __future__ import annotations

import re
from pathlib import Path
from typing import TYPE_CHECKING, Any

import pandas as pd

from ._vendor.ninjatracing.ninjatracing import read_targets

if TYPE_CHECKING:
    from .ninja_parser import NinjaBuildFile


def parse_ninja_log(log_path: str | Path, showall: bool = False) -> pd.DataFrame:
    """Parse a .ninja_log file into a DataFrame.

    The ninja log format is tab-separated with columns:
    start_time, end_time, mtime, target, hash

    Times are in milliseconds. By default, select the latest invocation using
    the same timestamp heuristic as the trace exporter. With showall=True,
    concatenate inferred invocations. Compacted logs cannot reliably identify
    invocation boundaries. command_id groups outputs of a single execution.
    """
    log_path = Path(log_path)

    records = []
    with open(log_path) as f:
        for command_id, command in enumerate(read_targets(f, showall)):
            for target in command.targets:
                records.append(
                    {
                        "start_ms": command.start,
                        "end_ms": command.end,
                        "duration_ms": command.end - command.start,
                        "target": target,
                        "command_id": command_id,
                        "build_id": command.build_id,
                    }
                )

    return pd.DataFrame(records, columns=[
        "start_ms", "end_ms", "duration_ms", "target", "command_id", "build_id",
    ])


def analyze_build_log(log_path: str | Path, showall: bool = False) -> dict[str, Any]:
    """Analyze a ninja build log and return summary statistics.

    Args:
        log_path: Path to the .ninja_log file

    Returns:
        Dictionary with analysis results including:
        - total_time: Total build time in seconds
        - total_targets: Number of targets built
        - slowest_targets: List of slowest targets with their durations
    """
    df = parse_ninja_log(log_path, showall=showall)

    if df.empty:
        return {
            "total_time": 0.0,
            "total_targets": 0,
            "slowest_targets": [],
        }

    # Calculate total wall-clock time (from first start to last end)
    total_time_ms = df["end_ms"].max() - df["start_ms"].min()

    # Ninja writes one row per output, but a multi-output command runs once.
    commands = df.groupby("command_id", sort=False).agg(
        duration_ms=("duration_ms", "first"), outputs=("target", list),
    )
    df_sorted = commands.sort_values("duration_ms", ascending=False)

    slowest_targets = [
        {
            "name": ", ".join(row["outputs"]),
            "outputs": row["outputs"],
            "duration": row["duration_ms"] / 1000.0,
        }
        for _, row in df_sorted.iterrows()
    ]

    return {
        "total_time": total_time_ms / 1000.0,
        "total_targets": len(commands),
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

    if "command_id" not in log_df:
        # Also support callers supplying a table without execution metadata.
        # In that case the build graph identifies outputs of the same command.
        producers = {
            output: tuple(stmt.outputs)
            for stmt in ninja_build.build_statements for output in stmt.outputs
        }
        log_df = log_df.assign(command_id=[
            producers.get(target, (target,)) for target in log_df["target"]
        ])

    results: list[dict[str, Any]] = []
    for ext_path in extension_paths:
        # Get all transitive dependencies
        all_deps = ninja_build.get_all_dependencies(ext_path)

        # Count each execution once even if multiple outputs are dependencies.
        relevant = log_df[log_df["target"].isin(all_deps | {ext_path})]
        cumulative_ms = relevant.drop_duplicates("command_id")["duration_ms"].sum()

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
