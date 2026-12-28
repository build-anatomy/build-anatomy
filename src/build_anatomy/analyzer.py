"""Core analysis functionality for ninja build logs."""

from __future__ import annotations

import re
from pathlib import Path
from typing import TYPE_CHECKING, Any

from .model import Action
from .model.actions import action_indexes, cumulative_work_ns

from ._vendor.ninjatracing.ninjatracing import read_targets

if TYPE_CHECKING:
    from .ninja_parser import NinjaBuildFile


def parse_ninja_log(log_path: str | Path, showall: bool = False) -> list[Action]:
    """Parse a .ninja_log into one Action per execution, in log order.

    The ninja log format is tab-separated with columns:
    start_time, end_time, mtime, target, hash

    Times are in milliseconds. By default, select the latest invocation using
    the same timestamp heuristic as the trace exporter. With showall=True,
    concatenate inferred invocations. Compacted logs cannot reliably identify
    invocation boundaries. Multi-output commands remain a single action.
    Ninja milliseconds are stored as nanoseconds with their original resolution.
    """
    log_path = Path(log_path)

    actions = []
    with open(log_path) as f:
        # The trace converter sorts by end time to assign lanes. Identities must
        # instead follow input order, independently of display sorting.
        for number, command in enumerate(read_targets(f, showall, sort_by_end=False)):
            actions.append(
                Action(
                    id=f"execution-{number}",
                    outputs=list(command.targets),
                    state="success",
                    start_ns=command.start * 1_000_000,
                    end_ns=command.end * 1_000_000,
                    duration_ns=(command.end - command.start) * 1_000_000,
                    clock=f"ninja-invocation-{command.build_id}",
                    resolution_ns=1_000_000,
                )
            )
    return actions


def analyze_build_log(
    log_path: str | Path,
    showall: bool = False,
    resources: Path | None = None,
) -> dict[str, Any]:
    """Analyze a ninja build log and return summary statistics.

    Args:
        log_path: Path to the .ninja_log file
        resources: Optional directory produced by the capture command

    Returns:
        Dictionary with analysis results including:
        - total_time: Total build time in seconds
        - total_targets: Number of targets built
        - slowest_targets: List of slowest targets with their durations
    """
    actions = parse_ninja_log(log_path, showall=showall)

    return analyze_log_records(actions, Path(log_path).parent, resources)


def analyze_log_records(
    actions: list[Action],
    build_dir: Path,
    resources: Path | None = None,
) -> dict[str, Any]:
    """Analyze already selected executions, shared by every report consumer."""
    commands = [a for a in actions if a.duration_ns is not None and a.parent_id is None]
    starts = [a.start_ns for a in commands if a.start_ns is not None]
    ends = [a.end_ns for a in commands if a.end_ns is not None]
    total_time_ns = max(ends) - min(starts) if starts and ends else 0
    slowest_targets = [
        {
            "name": ", ".join(a.outputs),
            "outputs": a.outputs,
            "duration": (a.duration_ns or 0) / 1e9,
        }
        for a in sorted(commands, key=lambda a: -(a.duration_ns or 0))
    ]
    results: dict[str, Any] = {
        "total_time": total_time_ns / 1e9,
        "total_targets": len(commands),
        "slowest_targets": slowest_targets,
    }
    if resources is not None:
        from .capture import attach_resources
        from .parallelism import recorded_jobs

        observations = []
        results["resource_summary"] = attach_resources(
            slowest_targets,
            build_dir,
            resources,
            observations,
        )
        results["resource_observations"] = observations
        results["ninja_jobs"] = recorded_jobs(resources)
    return results


def analyze_extension_modules(
    ninja_build: "NinjaBuildFile",
    actions: list[Action],
    build_dir: Path | None = None,
    metadata=None,
    *,
    outputs=None,
) -> list[dict[str, Any]]:
    """Analyze cumulative build time for Python extension modules.

    Finds installed extension modules using Meson metadata when available,
    otherwise using shared-module filenames reachable from the 'all' target,
    and computes cumulative build time by summing durations of all transitive
    dependencies.

    Args:
        ninja_build: Parsed NinjaBuildFile object
        actions: Executions from parse_ninja_log()
        build_dir: Path to build directory (for file size calculation)

    Returns:
        List of dicts with 'name', 'path', 'cumulative_time' (in seconds),
        and 'file_size_mb' (in MB), sorted by cumulative_time descending
    """
    extension_paths = _extension_paths(ninja_build, build_dir, metadata)

    if not extension_paths:
        return []

    by_id, by_output = action_indexes(actions)

    results: list[dict[str, Any]] = []
    for ext_path in extension_paths:
        # Get all transitive dependencies
        all_deps = ninja_build.get_all_dependencies(ext_path)

        # Count each execution once even if multiple outputs are dependencies.
        cumulative_ns = cumulative_work_ns(by_id, by_output, all_deps | {ext_path})

        # Extract module name from path
        module_name = _extract_module_name(ext_path)

        # Get file size if build_dir is provided
        file_size_mb: float | None = None
        if outputs is not None:
            observed = outputs.get(ext_path, {}).get("size_bytes")
            file_size_mb = observed / 2**20 if observed is not None else None
        elif build_dir:
            full_path = build_dir / ext_path
            if full_path.exists():
                file_size_mb = full_path.stat().st_size / (1024 * 1024)

        results.append(
            {
                "name": module_name,
                "path": ext_path,
                "cumulative_time": cumulative_ns / 1e9,
                "file_size_mb": file_size_mb,
            }
        )

    # Sort by cumulative time descending
    results.sort(key=lambda x: x["cumulative_time"], reverse=True)
    return results


def _extension_paths(
    ninja_build: NinjaBuildFile, build_dir: Path | None, metadata=None
) -> list[str]:
    """Prefer configured target types over interpreter-specific suffix guesses."""
    if metadata is None and build_dir:
        from .buildsystems import read_metadata

        metadata = read_metadata(build_dir)
    if metadata is not None and metadata.targets_available:
        return sorted(
            {
                output
                for t in metadata.targets
                if t.kind == "shared module" and t.installed
                for output in t.outputs
                if Path(output).suffix in (".so", ".pyd")
            }
        )

    # A filename fallback cannot distinguish every untagged Python module from
    # a native shared library, but works without Meson introspection files.
    outputs = {
        output for stmt in ninja_build.build_statements for output in stmt.outputs
    }
    return sorted(
        path
        for path in ninja_build.get_all_dependencies("all") & outputs
        if path.endswith((".so", ".pyd"))
    )


def _extract_module_name(path: str) -> str:
    """Extract Python module name from extension path.

    Args:
        path: Path like 'scipy/special/cython_special.cpython-314-x86_64-linux-gnu.so'
              or 'scipy/special/cython_special.cpython-314-win_amd64.pyd'

    Returns:
        Module name like 'scipy.special.cython_special'
    """
    # Inspect the build's filename, not the analyzer interpreter's EXT_SUFFIX.
    name = re.sub(
        r"\.(?:cpython-[^.]+|cp\d+[a-z]*-[^.]+|abi3|pypy[^.]+|graalpy[^.]+)\.(so|pyd)$",
        "",
        path,
    )
    name = re.sub(r"\.(so|pyd)$", "", name)
    # Convert path separators to dots (handle both / and \)
    name = name.replace("/", ".").replace("\\", ".")
    return name
