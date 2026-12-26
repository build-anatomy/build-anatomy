"""Trace generation for build timeline visualization."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any


def generate_trace_json(
    ninja_log_path: Path,
    output_path: Path,
    showall: bool = False,
) -> Path:
    """Generate a Chrome trace format JSON file from a .ninja_log.

    Uses the vendored ninjatracing library to convert the ninja log
    to a format compatible with Perfetto UI and Chrome's about:tracing.

    Args:
        ninja_log_path: Path to the .ninja_log file
        output_path: Path where trace.json should be written
        showall: If True, include all builds (not just the most recent)

    Returns:
        Path to the generated trace.json file
    """
    # Import vendored ninjatracing
    from ._vendor.ninjatracing import log_to_dicts

    options: dict[str, Any] = {
        "showall": showall,
        "granularity": 50000,  # Default: 50ms minimum for embedded time-trace
    }

    with open(ninja_log_path) as log:
        entries = list(log_to_dicts(log, pid=0, options=options))

    trace_path = output_path / "trace.json"
    with open(trace_path, "w") as f:
        json.dump(entries, f)

    return trace_path
