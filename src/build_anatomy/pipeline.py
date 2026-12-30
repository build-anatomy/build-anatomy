"""Shared application pipeline; analysis never configures or builds a project.

CLI/CI own input selection and configuration policy. Rendering is a separate,
optional operation: metrics consumers need neither Graphviz nor a static site.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path

from .analyzer import parse_ninja_log, analyze_log_records
from .ninja_parser import NinjaBuildFile, parse_ninja_file
from .report import BuildReport
from .build_metadata import BuildMetadata
from .buildsystems import read_metadata
from .model import Action, BuildRun
from .analyzers.options import Request


@dataclass
class BuildInputs:
    build_dir: Path
    resources: Path | None = None
    wheel: Path | None = None
    profile: str = "auto"
    settings: dict = field(default_factory=dict)
    ninja_jobs: int | None = None
    context: BuildRun | None = None
    bloaty: Request | None = None


@dataclass
class BuildSnapshot:
    inputs: BuildInputs
    ninja: NinjaBuildFile | None
    executions: list[Action] | None
    timing: dict | None
    metadata: BuildMetadata
    run: BuildRun | None = None
    bloaty_seconds: float | None = None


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
    snapshot = BuildSnapshot(
        inputs, ninja, executions, timing, read_metadata(root, inputs.profile)
    )
    from .model.collect import collect_run

    run = collect_run(snapshot)
    bloaty_seconds = None
    if inputs.bloaty is not None:
        import time
        from .analyzers.capture import enrich_run

        started = time.monotonic()
        enrich_run(run, snapshot.metadata, inputs.wheel, inputs.bloaty)
        bloaty_seconds = time.monotonic() - started
    normalized = from_run(run)
    normalized.inputs = inputs
    normalized.bloaty_seconds = bloaty_seconds
    return normalized


def derive(snapshot: BuildSnapshot):
    """Analyze observations without constructing a presentation object."""
    from .analysis import analyze_observations

    inputs = snapshot.inputs
    report = analyze_observations(
        log_analysis=snapshot.timing,
        ninja_build=snapshot.ninja,
        build_dir=inputs.build_dir,
        wheel_path=inputs.wheel,
        ninja_jobs=inputs.ninja_jobs,
        actions=snapshot.executions,
        metadata=snapshot.metadata,
        profile=inputs.profile,
        run=snapshot.run,
    )
    if snapshot.run is not None:
        from .storage.archive import observation_digest, summarize

        report.run_id = snapshot.run.id
        report.end_to_end_ns = summarize(snapshot.run).end_to_end_ns
        report.observation_digest = observation_digest(snapshot.run)
    if "headers" in inputs.settings:
        from .header_components import group_components

        group_components(report.header_exposure, inputs.settings["headers"])
    return report


def analyze(snapshot: BuildSnapshot, *, title: str = "Build Report") -> BuildReport:
    return BuildReport.from_results(
        derive(snapshot),
        title=title,
        build_dir=snapshot.inputs.build_dir,
        wheel_path=snapshot.inputs.wheel,
    )


def comparison_values(report: BuildReport) -> dict:
    # CPU totals count each matched compiler invocation once, including commands
    # with several outputs. This is measured compiler CPU, not total build CPU.
    targets = report.slowest_targets
    measured = [t for t in targets if "cpu_s" in t]
    from .header_exposure import comparison_summary

    return {
        "duration": report.total_build_time if report.total_targets else None,
        "end_to_end_ns": report.analysis.end_to_end_ns if report.analysis else None,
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
                    # Indices into this payload's targets list, not Ninja graph
                    # nodes. Retain exact membership so comparisons can explain
                    # inclusive CPU totals, including order-only prerequisites.
                    "inclusive_commands",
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
    include_graph: bool | None = None,
    build: bool = True,
) -> Path:
    from .graph import get_build_times_from_log
    from .site_generator import generate_site

    report.site_url = site_url
    times = get_build_times_from_log(snapshot.timing) if snapshot.timing else None
    log = None
    if snapshot.run is not None:
        from .tracing import action_events

        report.trace_events = action_events(
            snapshot.run.actions, snapshot.run.resources
        )
    else:
        log = snapshot.inputs.build_dir / ".ninja_log"
    return generate_site(
        report,
        output,
        build=build,
        include_graph=include_graph,
        ninja_build=snapshot.ninja,
        build_times=times,
        ninja_log_path=log if log is not None and log.exists() else None,
    )


def from_run(run: BuildRun) -> BuildSnapshot:
    """Adapt validated observations without opening their recorded paths."""
    from .build_metadata import BuildPaths
    from .ninja_parser import BuildStatement
    from .model.actions import action_totals

    data = run.extensions["build-anatomy/1"]["data"]
    meta = data["metadata"]
    metadata = BuildMetadata(
        **{k: v for k, v in meta.items() if k != "paths"},
        paths=BuildPaths(**meta["paths"]),
        targets=run.targets,
    )
    ninja = None
    if "ninja/1" in run.extensions:
        graph = run.extensions["ninja/1"]["data"]
        ninja = NinjaBuildFile(
            **{k: v for k, v in graph.items() if k != "build_statements"},
            build_statements=[BuildStatement(**s) for s in graph["build_statements"]],
        )
    resources = {r.action_id: r for r in run.resources if r.association == "accepted"}
    measurements = []
    for action in sorted(run.actions, key=lambda a: -(a.duration_ns or 0)):
        if action.duration_ns is None:
            continue
        row = dict(
            name=", ".join(action.outputs),
            outputs=action.outputs,
            duration=action.duration_ns / 1e9,
        )
        resource = resources.get(action.id)
        if resource:
            row["capture_id"] = resource.id
            if resource.compiler_cpu_ns is not None:
                row["cpu_s"] = resource.compiler_cpu_ns / 1e9
            if resource.peak_process_rss_bytes is not None:
                row["peak_process_rss_bytes"] = resource.peak_process_rss_bytes
        measurements.append(row)
    totals = action_totals(run.actions, run.resources)
    timing = dict(
        total_time=totals["executor_elapsed_ns"] / 1e9
        if totals["executor_elapsed_ns"] is not None
        else None,
        total_targets=len(measurements),
        slowest_targets=measurements,
        ninja_jobs=run.configuration.jobs,
    )
    if run.resources:
        failed = sum(r.reason == "failed-execution" for r in run.resources)
        timing["resource_summary"] = dict(
            recorded=len(run.resources),
            matched=len(resources),
            failed=failed,
            unmatched=len(run.resources) - len(resources) - failed,
        )
    inputs = BuildInputs(
        Path(metadata.paths.local),
        profile=run.configuration.profile,
        settings=data.get("settings", {}),
        ninja_jobs=run.configuration.jobs,
    )
    wheel = next((a for a in run.artifacts if a.kind == "wheel"), None)
    if wheel:
        inputs.wheel = Path(wheel.path)  # logical display name, never read
    return BuildSnapshot(
        inputs,
        ninja,
        run.actions if measurements else None,
        timing if measurements else None,
        metadata,
        run,
    )


def read_run(path: Path) -> BuildSnapshot:
    from .storage.archive import load

    return from_run(load(path))
