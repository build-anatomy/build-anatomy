"""Reusable derived analyses. No URLs, HTML assets or report destinations."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any


@dataclass
class BuildAnalysis:
    end_to_end_ns: int | None = None
    run_id: str | None = None
    observation_digest: str | None = None
    definition: str = "build-anatomy.analysis/1"
    # Timing analysis (from .ninja_log)
    total_build_time: float | None = None
    total_targets: int = 0
    slowest_targets: list[dict[str, Any]] = field(default_factory=list)
    resource_summary: dict[str, int] | None = None
    parallelism: dict[str, Any] | None = None
    diagnostics: dict[str, Any] | None = None
    header_exposure: dict[str, Any] | None = None
    impact_index: dict[str, Any] | None = None

    # Dependency analysis (from build.ninja)
    dependency_graph: dict[str, set[str]] = field(default_factory=dict)
    total_build_rules: int = 0

    # Artifact sizes are measured on disk, not estimated from extension modules.
    wheel_size_bytes: int | None = None
    wheel_contents: dict[str, Any] | None = None
    largest_output: dict[str, Any] | None = None

    # Extension module analysis
    extension_modules: list[dict[str, Any]] = field(default_factory=list)

    metadata: Any | None = None
    native_analysis: dict | None = None
    binary_sizes: dict | None = None
    profile: str = "auto"

    # Meson build configuration
    meson_buildtype: str | None = None
    project_name: str | None = None
    project_version: str | None = None
    build_machine_os: str | None = None
    build_machine_cpu: str | None = None


def analyze_observations(
    log_analysis=None,
    ninja_build=None,
    build_dir=None,
    wheel_path=None,
    ninja_jobs=None,
    actions=None,
    metadata=None,
    profile="auto",
    run=None,
) -> BuildAnalysis:
    """Derive results from recorded observations, with a legacy raw-input adapter.

    Portable callers always supply ``run`` and parsed metadata. Only the raw
    compatibility entry point may collect optional evidence from a build tree.
    """
    if metadata is None and build_dir:
        from .buildsystems import read_metadata

        metadata = read_metadata(build_dir, profile)
    report = BuildAnalysis(metadata=metadata)
    observations = None
    outputs = None
    if run is not None:
        from .model.artifacts import output_measurements
        from .wheel_size import analyze_members, category

        from .analyzers.presentation import build_view

        report.binary_sizes = build_view(run)
        outputs = output_measurements(run.artifacts)
        observations = run.extensions["build-anatomy/1"]["data"]
        wheel = next((a for a in run.artifacts if a.kind == "wheel"), None)
        if wheel is not None:
            report.wheel_contents = analyze_members(
                wheel.path,
                wheel.file_bytes,
                [
                    dict(
                        path=a.path,
                        installed_bytes=a.file_bytes,
                        wheel_bytes=a.compressed_bytes,
                        category=category(a.path),
                    )
                    for a in run.artifacts
                    if a.container_id == wheel.id
                ],
            )
            report.wheel_size_bytes = wheel.file_bytes
    elif wheel_path is not None:
        from .wheel_size import analyze_wheel

        report.wheel_contents = analyze_wheel(wheel_path)
        report.wheel_size_bytes = report.wheel_contents["wheel_bytes"]

    if log_analysis:
        report.total_build_time = log_analysis.get("total_time")
        report.total_targets = log_analysis.get("total_targets", 0)
        report.slowest_targets = log_analysis.get("slowest_targets", [])
        report.resource_summary = log_analysis.get("resource_summary")

    if (
        run is None
        and build_dir
        and ninja_build is not None
        and (build_dir / "build.ninja").exists()
    ):
        from .compiler_dependencies import load_dependencies

        load_dependencies(build_dir, ninja_build)

    if actions is not None or (
        run is None and build_dir and (build_dir / ".ninja_log").exists()
    ):
        from .analyzer import parse_ninja_log
        from .parallelism import analyze_parallelism

        if actions is None:
            assert build_dir is not None
            actions = parse_ninja_log(build_dir / ".ninja_log")
        report.parallelism = analyze_parallelism(
            actions,
            ninja_build,
            jobs=ninja_jobs
            if ninja_jobs is not None
            else (log_analysis or {}).get("ninja_jobs"),
        )

    if outputs is not None:
        for name, item in outputs.items():
            if item["size_bytes"] is not None and (
                report.largest_output is None
                or item["size_bytes"] > report.largest_output["size_bytes"]
            ):
                report.largest_output = dict(name=name, size_bytes=item["size_bytes"])
    elif build_dir:
        # Commands can produce several outputs. Inspect each actual file in
        # this build, including archives and objects, rather than only modules.
        for target in report.slowest_targets:
            for name in target.get("outputs", [target["name"]]):
                path = build_dir / name
                if not path.is_file():
                    continue  # Outputs may have been cleaned before reporting.
                size = path.stat().st_size
                if (
                    report.largest_output is None
                    or size > report.largest_output["size_bytes"]
                ):
                    report.largest_output = {"name": name, "size_bytes": size}

    if ninja_build:
        report.dependency_graph = ninja_build.build_dependency_graph()
        report.total_build_rules = len(ninja_build.build_statements)

    from .profiles import resolve_profile, project_extensions
    from .native_targets import analyze_targets

    report.profile = resolve_profile(profile, metadata, ninja_build, wheel_path)
    if metadata is not None:
        report.native_analysis = analyze_targets(
            metadata, ninja_build, report.slowest_targets, outputs=outputs
        )
    report.extension_modules = project_extensions(
        metadata,
        report.native_analysis,
        ninja_build,
        actions,
        build_dir,
        report.profile,
        explicit_python=profile == "meson-python",
        wheel_contents=report.wheel_contents,
        outputs=outputs,
    )

    if metadata is not None:
        report.meson_buildtype = metadata.configuration.get("buildtype")
        report.project_name = metadata.project_name
        report.project_version = metadata.project_version
        machine = metadata.machines.get("build", {})
        if isinstance(machine, dict):
            report.build_machine_os = machine.get("system")
            report.build_machine_cpu = machine.get("cpu_family")

    from .diagnostics import analyze_diagnostics

    report.diagnostics = analyze_diagnostics(
        build_dir,
        ninja_build,
        (report.parallelism or {}).get("commands"),
        report.wheel_contents,
        wheel_path,
        report.native_analysis,
        metadata,
        observations=observations,
    )
    from .header_exposure import analyze_headers

    if build_dir and (run is not None or (build_dir / "build.ninja").exists()):
        report.header_exposure = analyze_headers(
            build_dir,
            ninja_build,
            report.slowest_targets,
            report.extension_modules,
            metadata,
            (report.native_analysis or {}).get("targets", []),
            observations=observations,
        )
    if (
        build_dir
        and ninja_build is not None
        and (run is not None or (build_dir / "build.ninja").exists())
    ):
        from .impact import build_impact_index

        report.impact_index = build_impact_index(
            build_dir, ninja_build, report.extension_modules, metadata, observations
        )
    return report
