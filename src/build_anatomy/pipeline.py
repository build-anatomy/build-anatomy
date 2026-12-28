"""Shared application pipeline; analysis never configures or builds a project.

CLI/CI own input selection and configuration policy. Rendering is a separate,
optional operation: metrics consumers need neither Graphviz nor a static site.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path
import pandas as pd

from .analyzer import parse_ninja_log, analyze_log_records
from .ninja_parser import NinjaBuildFile, parse_ninja_file
from .report import BuildReport
from .build_metadata import BuildMetadata
from .buildsystems import read_metadata


@dataclass
class BuildInputs:
    build_dir: Path
    resources: Path | None = None
    wheel: Path | None = None
    profile: str = "auto"
    settings: dict = field(default_factory=dict)
    ninja_jobs: int | None = None


@dataclass
class BuildSnapshot:
    inputs: BuildInputs
    ninja: NinjaBuildFile | None
    executions: pd.DataFrame | None
    timing: dict | None
    metadata: BuildMetadata


def read_inputs(inputs: BuildInputs) -> BuildSnapshot:
    root = inputs.build_dir
    log = root / ".ninja_log"
    manifest = root / "build.ninja"
    if not log.exists() and not manifest.exists():
        raise ValueError(f"No ninja files found in {root}")
    if inputs.resources is not None and not log.exists():
        raise ValueError("--resources requires a .ninja_log to match measurements")
    executions = parse_ninja_log(log) if log.exists() else None
    timing = (
        analyze_log_records(executions, root, inputs.resources)
        if executions is not None
        else None
    )
    ninja = parse_ninja_file(manifest) if manifest.exists() else None
    return BuildSnapshot(
        inputs, ninja, executions, timing, read_metadata(root, inputs.profile)
    )


def analyze(snapshot: BuildSnapshot, *, title: str = "Build Report") -> BuildReport:
    inputs = snapshot.inputs
    report = BuildReport.from_analysis(
        log_analysis=snapshot.timing,
        ninja_build=snapshot.ninja,
        build_dir=inputs.build_dir,
        title=title,
        wheel_path=inputs.wheel,
        ninja_jobs=inputs.ninja_jobs,
        log_df=snapshot.executions,
        metadata=snapshot.metadata,
        profile=inputs.profile,
    )
    if "headers" in inputs.settings:
        from .header_components import group_components

        group_components(report.header_exposure, inputs.settings["headers"])
    return report


def metrics(report: BuildReport) -> dict:
    # CPU totals count each matched compiler invocation once, including commands
    # with several outputs. This is measured compiler CPU, not total build CPU.
    targets = report.slowest_targets
    measured = [t for t in targets if "cpu_s" in t]
    from .header_exposure import comparison_summary

    return {
        "duration": report.total_build_time,
        "cpu_s": sum(t["cpu_s"] for t in measured) if measured else None,
        "measured_targets": len(measured),
        "peak_process_rss_bytes": max(
            (
                t["peak_process_rss_bytes"]
                for t in targets
                if "peak_process_rss_bytes" in t
            ),
            default=None,
        ),
        "wheel_size_bytes": report.wheel_size_bytes,
        "installed_size_bytes": (
            report.wheel_contents["installed_bytes"] if report.wheel_contents else None
        ),
        "targets": targets,
        "extensions": report.extension_modules,
        "header_exposure": comparison_summary(report.header_exposure),
        "impact_index": report.impact_index,
        "profile": report.profile,
        "build_system": report.metadata.build_system if report.metadata else None,
        # Cached baselines need comparable measurements, not another copy of
        # every source group and compiler argument (those live in the report).
        "native_targets": [
            {
                key: t[key]
                for key in (
                    "id",
                    "name",
                    "kind",
                    "outputs",
                    "subproject",
                    "direct",
                    "inclusive",
                    "size_bytes",
                )
            }
            for t in (report.native_analysis or {}).get("targets", [])
        ],
    }


def render(
    snapshot: BuildSnapshot,
    report: BuildReport,
    output: Path,
    *,
    site_url: str | None = None,
    include_graph: bool = True,
    build: bool = True,
) -> Path:
    from .graph import generate_dot, render_graph, get_build_times_from_log
    from .site_generator import generate_site

    report.site_url = site_url
    times = get_build_times_from_log(snapshot.timing) if snapshot.timing else None
    if include_graph and snapshot.ninja:
        (output / "docs").mkdir(parents=True, exist_ok=True)
        report.graph_svg_path = render_graph(
            generate_dot(snapshot.ninja, build_times=times),
            output / "docs/deps",
            format="svg",
        )
    log = snapshot.inputs.build_dir / ".ninja_log"
    return generate_site(
        report,
        output,
        build=build,
        ninja_build=snapshot.ninja,
        build_times=times,
        ninja_log_path=log if log.exists() else None,
    )
