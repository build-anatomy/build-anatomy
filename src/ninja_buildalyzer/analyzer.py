"""Core analysis functionality for ninja build logs."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pandas as pd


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
