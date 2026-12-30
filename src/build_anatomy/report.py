"""Build report data model and markdown generation."""

from __future__ import annotations

from html import escape
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path
from typing import Any, Protocol
from urllib.parse import quote


class ReportSection(Protocol):
    """Protocol for report sections."""

    @property
    def name(self) -> str:
        """Section name for navigation."""
        ...

    @property
    def filename(self) -> str:
        """Output filename (without .md extension)."""
        ...

    def generate_markdown(self, report: "BuildReport") -> str:
        """Generate markdown content for this section."""
        ...


@dataclass
class BuildReport:
    """Container for all build analysis data."""

    analysis: Any | None = None

    # Metadata
    title: str = "Build Report"
    site_url: str | None = None
    build_dir: Path | None = None
    generated_at: datetime = field(default_factory=datetime.now)

    # Timing analysis (from .ninja_log)
    total_build_time: float | None = 0.0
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
    wheel_path: Path | None = None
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

    # Generated assets
    graph_note: str | None = None
    graph_svg_path: Path | None = None
    trace_json_path: Path | None = None
    timeline_path: Path | None = None
    trace_events: list[dict] | None = None

    @classmethod
    def from_results(
        cls, results, *, title="Build Report", build_dir=None, wheel_path=None
    ):
        """Adapt domain results to presentation without recomputing measurements."""
        from dataclasses import fields

        names = {f.name for f in fields(cls)}
        values = {
            f.name: getattr(results, f.name) for f in fields(results) if f.name in names
        }
        values["analysis"] = results
        return cls(**values, title=title, build_dir=build_dir, wheel_path=wheel_path)

    @classmethod
    def from_analysis(
        cls,
        log_analysis=None,
        ninja_build=None,
        build_dir=None,
        title="Build Report",
        wheel_path=None,
        ninja_jobs=None,
        actions=None,
        metadata=None,
        profile="auto",
        run=None,
    ):
        """Convenience adapter for existing Python callers; domain work is shared."""
        from .analysis import analyze_observations

        results = analyze_observations(
            log_analysis,
            ninja_build,
            build_dir,
            wheel_path,
            ninja_jobs,
            actions,
            metadata,
            profile,
            run,
        )
        return cls.from_results(
            results, title=title, build_dir=build_dir, wheel_path=wheel_path
        )


# Section registry for extensibility
_section_registry: list[type[ReportSection]] = []


def register_section(section_class: type[ReportSection]) -> type[ReportSection]:
    """Decorator to register a report section.

    Args:
        section_class: Class implementing ReportSection protocol

    Returns:
        The section class (unchanged)
    """
    _section_registry.append(section_class)
    return section_class


def get_registered_sections() -> list[type[ReportSection]]:
    """Get all registered report sections.

    Returns:
        List of section classes
    """
    return list(_section_registry)


def selected_sections(report: BuildReport) -> list[type[ReportSection]]:
    """One capability decision for navigation, index links and generated pages."""
    enabled = {
        "extension_modules": bool(report.extension_modules),
        "package_size": report.wheel_contents is not None,
        "binary_sizes": report.binary_sizes is not None,
        "build_targets": bool((report.native_analysis or {}).get("targets")),
    }
    sections = [s for s in _section_registry if enabled.get(s().filename, True)]
    native = next((s for s in sections if s().filename == "build_targets"), None)
    if native:
        sections.remove(native)
        sections.insert(3, native)
    return sections


def target_label(name: str, *, full_path: str | None = None) -> str:
    """Keep target identity intact in tables, with wrapping supplied by CSS.

    Do not truncate before rendering: prefixes identify the owning module, and
    the full text must remain searchable, sortable and copyable. Escape pipes
    and newlines as well as HTML because these labels live in Markdown tables.
    """

    def table_escape(text: str) -> str:
        # Markdown's inline parser also sees text inside inline HTML tags.
        entities = {ord(char): f"&#{ord(char)};" for char in "|`*_[]!\\\n\r"}
        return escape(text).translate(entities)

    title = table_escape(full_path if full_path is not None else name)
    return f'<code class="report-target" title="{title}">{table_escape(name)}</code>'


@register_section
class SummarySection:
    """Summary/index section with key metrics."""

    @property
    def name(self) -> str:
        return "Summary"

    @property
    def filename(self) -> str:
        return "index"

    def generate_markdown(self, report: BuildReport) -> str:
        # Build title with project info if available
        if report.project_name:
            title = report.project_name
            if report.project_version:
                # Truncate version at '+' (e.g., "2.5.0.dev0+git20260119" -> "2.5.0.dev0")
                version = report.project_version.split("+")[0]
                title += f" {version}"
            title += " - Build Report"
        else:
            title = report.title

        lines = [
            f"# {title}",
            "",
            f"*Generated: {report.generated_at.strftime('%Y-%m-%d %H:%M:%S')}*",
            "",
        ]

        # First row: build totals. Second row: individual command/file maxima.
        # RSS is a process peak, never a sum or an implied whole-build peak.
        measured_peaks = [
            target["peak_process_rss_bytes"]
            for target in report.slowest_targets
            if target.get("peak_process_rss_bytes") is not None
        ]
        peak_text = "—"
        if measured_peaks:
            peak = max(measured_peaks)
            peak_text = (
                f"{peak / 2**30:.2f} GiB"
                if peak >= 2**30
                else f"{peak / 2**20:.1f} MiB"
            )
        durations = [target["duration"] for target in report.slowest_targets]
        cpu_times = [
            target["cpu_s"]
            for target in report.slowest_targets
            if target.get("cpu_s") is not None
        ]
        wheel_text = (
            "—"
            if report.wheel_size_bytes is None
            else f"{report.wheel_size_bytes / 10**6:.2f} MB"
        )
        largest_text = (
            "—"
            if report.largest_output is None
            else f"{report.largest_output['size_bytes'] / 2**20:.2f} MiB"
        )
        cards = [
            (
                "time",
                "Build duration",
                f"{report.total_build_time:.2f}s" if report.total_targets else "—",
                "Elapsed build time",
                "timing.html",
            ),
            (
                "neutral",
                "Targets built",
                f"{report.total_targets:,}",
                "Commands in this build",
                "timing.html",
            ),
            (
                "size",
                "Extension modules",
                f"{len(report.extension_modules):,}",
                "Time and binary size",
                "extension_modules.html",
            ),
            (
                "size",
                "Wheel size",
                wheel_text,
                "Compressed wheel"
                if report.wheel_size_bytes is not None
                else "Supply --wheel to measure",
                "package_size.html",
            ),
            (
                "time",
                "Slowest target",
                f"{max(durations):.2f}s" if durations else "—",
                "Longest command elapsed time",
                "timing.html",
            ),
            (
                "time",
                "Highest CPU time",
                f"{max(cpu_times):.2f}s" if cpu_times else "—",
                "Single command · user + system" if cpu_times else "Not measured",
                "timing.html",
            ),
            (
                "memory",
                "Highest peak RSS",
                peak_text,
                "Largest measured process peak" if measured_peaks else "Not measured",
                "timing.html",
            ),
            (
                "size",
                "Largest build output",
                largest_text,
                "Single file · before wheel packaging"
                if report.largest_output
                else "Not available",
                "#build-information",
            ),
        ]
        if not report.extension_modules:
            cards[2] = (
                "size",
                "Build targets",
                str(len((report.native_analysis or {}).get("targets", []))),
                "Configured native targets",
                "build_targets.html"
                if (report.native_analysis or {}).get("targets")
                else "dependencies.html",
            )
        if report.wheel_contents is None:
            cards[3] = (
                "time",
                "Total command work",
                f"{sum(durations):.1f}s",
                "Sum of command durations",
                "timing.html",
            )
        if report.profile not in {"meson-python", "scikit-build-core"}:
            cards[-1] = (
                *cards[-1][:3],
                "Single build-tree file" if report.largest_output else "Not available",
                cards[-1][-1],
            )
        lines.extend(["## Key Metrics", "", '<div class="report-metrics">'])
        for metric, label, value, context, link in cards:
            lines.append(
                f'<a class="report-card report-card--{metric}" href="{link}">'
                f'<span class="report-card-label">{escape(label)}</span>'
                f'<strong class="report-card-value">{escape(value)}</strong>'
                f'<span class="report-card-context">{escape(context)}</span></a>'
            )
        lines.extend(["</div>", ""])

        # Project and build info table
        info_rows = []
        if report.project_name:
            info_rows.append(f"| Project | {report.project_name} |")
        if report.project_version:
            info_rows.append(f"| Version | {report.project_version} |")
        if report.build_machine_os or report.build_machine_cpu:
            machine_info = ""
            if report.build_machine_os:
                machine_info = report.build_machine_os
            if report.build_machine_cpu:
                if machine_info:
                    machine_info += f" ({report.build_machine_cpu})"
                else:
                    machine_info = report.build_machine_cpu
            info_rows.append(f"| Build machine | {machine_info} |")
        if report.metadata and report.metadata.build_system:
            info_rows.append(
                f"| Build system | {target_label(report.metadata.build_system)} |"
            )
            generator = report.metadata.configuration.get("generator")
            if generator:
                info_rows.append(f"| Generator | {target_label(generator)} |")
        if report.meson_buildtype:
            info_rows.append(f"| Build type | {report.meson_buildtype} |")
        if report.build_dir:
            info_rows.append(
                f"| Build directory | {target_label(str(report.build_dir))} |"
            )
        if report.wheel_path is not None:
            info_rows.append(f"| Wheel | {target_label(report.wheel_path.name)} |")
        if report.largest_output is not None:
            info_rows.append(
                f"| Largest build output | {target_label(report.largest_output['name'])} |"
            )
        info_rows.append(f"| Build rules | {report.total_build_rules} |")

        if info_rows:
            lines.extend(
                [
                    "## Build Information",
                    "",
                    "| Property | Value |",
                    "|----------|-------|",
                ]
            )
            lines.extend(info_rows)
            lines.append("")

        if report.metadata and report.metadata.notes:
            lines.extend(['!!! warning "Partial build metadata"', ""])
            lines.extend(
                "    " + target_label(note) + "\n" for note in report.metadata.notes
            )
        if report.metadata and not report.metadata.targets_available:
            lines.extend(
                [
                    "Configured target metadata is unavailable; timing and Ninja graph analysis remain available.",
                    "",
                ]
            )

        # Add Perfetto trace viewer button if trace exists
        if report.trace_json_path and report.trace_json_path.exists():
            trace_data = report.trace_json_path.read_text()
            lines.extend(
                self._generate_perfetto_section(trace_data, report.timeline_path)
            )

        if report.slowest_targets:
            lines.extend(
                [
                    "## Top 15 Slowest Targets",
                    "",
                    "| Target | Duration |",
                    "|--------|---------:|",
                ]
            )
            for target in report.slowest_targets[:15]:
                name = target_label(target["name"])
                lines.append(f"| {name} | {target['duration']:.2f}s |")
            lines.append("")

        lines.extend(["## Report Sections", ""])
        lines.extend(
            f"- [{section().name}]({section().filename}.html)"
            for section in selected_sections(report)
            if section().filename != "index"
        )

        return "\n".join(lines)

    def _generate_perfetto_section(
        self, trace_data: str, timeline_path: Path | None = None
    ) -> list[str]:
        """Generate the Perfetto trace viewer section with embedded trace data.

        Args:
            trace_data: JSON string of the trace data to embed
            timeline_path: Optional path to the timeline SVG image
        """
        # JavaScript for opening trace in Perfetto via postMessage
        # Trace data is embedded directly to work with file:// protocol
        # Escape HTML's script terminator even inside JSON string values.
        trace_data = trace_data.replace("<", "\\u003c")
        perfetto_js = f"""
<script>
const TRACE_DATA = {trace_data};

function openInPerfetto() {{
    const PERFETTO_ORIGIN = 'https://ui.perfetto.dev';
    const win = window.open(PERFETTO_ORIGIN);
    if (!win) {{
        alert('Failed to open Perfetto UI. Please allow popups for this site.');
        return;
    }}

    // Convert trace data to ArrayBuffer
    const jsonStr = JSON.stringify(TRACE_DATA);
    const encoder = new TextEncoder();
    const buffer = encoder.encode(jsonStr).buffer;

    // Ping until Perfetto is ready
    const pingTimer = setInterval(() => {{
        win.postMessage('PING', PERFETTO_ORIGIN);
    }}, 50);

    const onMessage = (evt) => {{
        if (evt.data !== 'PONG') return;
        clearInterval(pingTimer);
        window.removeEventListener('message', onMessage);

        // Send the trace
        win.postMessage({{
            perfetto: {{
                buffer: buffer,
                title: 'Build Trace',
                fileName: 'trace.json'
            }}
        }}, PERFETTO_ORIGIN);
    }};
    window.addEventListener('message', onMessage);
}}
</script>
"""
        lines = [
            "## Build Timeline",
            "",
            "View the build timeline in Perfetto UI for interactive analysis:",
            "",
            '<button onclick="openInPerfetto()" style="padding: 10px 20px; '
            "font-size: 16px; cursor: pointer; background-color: #2459ce; "
            'color: white; border: none; border-radius: 4px;">'
            "🔍 Open in Perfetto</button>",
            "",
            perfetto_js,
            "",
        ]

        # Embed generated SVG as a separate document: hover titles remain usable.
        if timeline_path and timeline_path.exists():
            lines.extend(
                [
                    ' <object type="image/svg+xml" data="timeline.svg" style="width:100%" '
                    'aria-label="Build commands plotted against elapsed time in seconds, '
                    "with one row per execution lane. Bar widths show command durations; "
                    'bars that overlap horizontally ran concurrently."></object>',
                    "[Download timeline SVG](timeline.svg)",
                    "",
                ]
            )

        return lines


@register_section
class TimingSection:
    """Detailed timing analysis section."""

    @property
    def name(self) -> str:
        return "Command timings"

    @property
    def filename(self) -> str:
        return "timing"

    def generate_markdown(self, report: BuildReport) -> str:
        lines = [
            "# Command timings",
            "",
            f"Total build time: **{report.total_build_time:.2f}s**"
            if report.total_targets and report.total_build_time is not None
            else "Total build time: **unavailable** (no common measured interval).",
            "",
            f"Total commands: **{report.total_targets}**",
            "",
        ]

        lines += [
            "Each row is one Ninja command, such as a compilation, code generator or link step. "
            "Commands producing several outputs count once.",
            "",
        ]
        if (report.native_analysis or {}).get("targets"):
            lines += [
                "For work grouped by library, executable or module, use [Build targets](build_targets.html).",
                "",
            ]

        if report.resource_summary is not None:
            summary = report.resource_summary
            lines.extend(
                [
                    f"Resource measurements matched: **{summary['matched']} / "
                    f"{report.total_targets}** commands.",
                    "",
                    '!!! info "Reading time and memory"',
                    "",
                    "    **Duration** is elapsed time; **CPU Time** is user + system time. "
                    "**Peak RSS** is the largest individual process peak in a compiler "
                    "invocation, including reaped children. Missing measurements are shown as —.",
                    "",
                    '??? info "Memory accounting and capture details"',
                    "",
                    "    Peak RSS is not the simultaneous process-tree total; "
                    "parallel LTO may use more memory.",
                    "",
                    f"    Captured invocations: **{summary['recorded']}**; "
                    f"failed: **{summary['failed']}**; unmatched successful invocations "
                    f"(including configuration probes): **{summary['unmatched']}**.",
                    "",
                ]
            )
        else:
            lines.extend(
                [
                    '!!! info "Add memory and CPU measurements"',
                    "",
                    "    Use `capture` "
                    "when building and `report --resources DIRECTORY` to include them.",
                    "",
                ]
            )

        if report.slowest_targets:
            lines.extend(
                [
                    "## Commands",
                    "",
                    "Click a column heading to sort. Initially ordered by duration.",
                    "",
                    "| Command | Duration | CPU Time | Peak RSS (MiB) |",
                    "|--------|---------:|---------:|---------------:|",
                ]
            )

            # Include every target: sorting a truncated slowest-target list
            # would hide short compilations with high memory use.
            for target in report.slowest_targets:
                lines.append(self._target_row(target))

            lines.append("")

        # Add timing distribution summary
        if report.slowest_targets:
            lines.extend(self._generate_distribution(report))

        return "\n".join(lines)

    @staticmethod
    def _target_row(target: dict[str, Any]) -> str:
        name = target_label(target["name"])
        peak = target.get("peak_process_rss_bytes")
        memory = "—" if peak is None else f"{peak / 2**20:.1f}"
        cpu = target.get("cpu_s")
        cpu_text = "—" if cpu is None else f"{cpu:.2f}s"
        return f"| {name} | {target['duration']:.2f}s | {cpu_text} | {memory} |"

    def _generate_distribution(self, report: BuildReport) -> list[str]:
        """Generate timing distribution summary."""
        durations = [t["duration"] for t in report.slowest_targets]

        if not durations:
            return []

        lines = [
            "## Timing Distribution",
            "",
        ]

        # Count targets in time buckets
        buckets = {
            "> 10s": 0,
            "5-10s": 0,
            "1-5s": 0,
            "< 1s": 0,
        }

        for d in durations:
            if d > 10:
                buckets["> 10s"] += 1
            elif d > 5:
                buckets["5-10s"] += 1
            elif d > 1:
                buckets["1-5s"] += 1
            else:
                buckets["< 1s"] += 1

        lines.extend(
            [
                "| Time Range | Count |",
                "|------------|-------|",
            ]
        )

        for bucket, count in buckets.items():
            lines.append(f"| {bucket} | {count} |")

        lines.append("")

        return lines


@register_section
class DependencySection:
    """Dependency analysis section."""

    @property
    def name(self) -> str:
        return "Dependencies"

    @property
    def filename(self) -> str:
        return "dependencies"

    def generate_markdown(self, report: BuildReport) -> str:
        lines = [
            "# Dependency Analysis",
            "",
        ]

        if not report.dependency_graph:
            lines.extend(
                [
                    "*No dependency information available.*",
                    "",
                    "To include dependency analysis, ensure `build.ninja` is present ",
                    "in the build directory.",
                ]
            )
            return "\n".join(lines)

        lines.extend(
            [
                f"Total build rules: **{report.total_build_rules}**",
                "",
                f"Total nodes in graph: **{len(report.dependency_graph)}**",
                "",
            ]
        )

        # Find targets with most dependencies
        dep_counts = [
            (target, len(deps)) for target, deps in report.dependency_graph.items()
        ]
        dep_counts.sort(key=lambda x: x[1], reverse=True)

        if dep_counts:
            lines.extend(
                [
                    "## Targets with Most Dependencies",
                    "",
                    "| Target | Dependencies |",
                    "|--------|--------------|",
                ]
            )

            for target, count in dep_counts[:20]:
                lines.append(f"| {target_label(target)} | {count} |")

            lines.append("")

        if report.graph_note:
            lines.extend([report.graph_note, ""])
        # Include graph if available
        if report.graph_svg_path:
            lines.extend(
                [
                    "## Dependency Graph",
                    "",
                    "![Build dependency graph with files and build targets represented "
                    "as boxes. Arrows run from prerequisites on the left to dependent "
                    "targets on the right. Where timing data is available, box labels "
                    "include the recorded command duration in seconds.]"
                    f"({report.graph_svg_path.name})",
                    "",
                ]
            )

        return "\n".join(lines)


@register_section
class ExtensionModulesSection:
    """Python extension modules build time analysis."""

    @property
    def name(self) -> str:
        return "Extension modules"

    @property
    def filename(self) -> str:
        return "extension_modules"

    def generate_markdown(self, report: BuildReport) -> str:
        lines = [
            "# Extension Modules",
            "",
            "Compare build cost and binary size for Python extension modules.",
            "",
        ]

        if not report.extension_modules:
            lines.extend(
                [
                    "*No extension module data available.*",
                    "",
                    "To include extension module analysis, ensure both `.ninja_log` and ",
                    "`build.ninja` are present in the build directory.",
                ]
            )
            return "\n".join(lines)

        lines.extend(
            [
                f"Total extension modules: **{len(report.extension_modules)}**",
                "",
                "Click a column heading to sort. Initially ordered by cumulative time.",
                "",
            ]
        )

        if report.meson_buildtype:
            lines.extend([f"Build type: **{report.meson_buildtype}**", ""])

        lines.extend(
            [
                '!!! info "Understanding cumulative time"',
                "",
                "    Includes all transitive dependencies. Shared dependencies may appear "
                "in several modules, so these times are not additive.",
                "",
                '??? info "How cumulative time is calculated"',
                "",
                "    Each command is counted once per module, even when it produces multiple "
                "files. Cumulative command elapsed time is neither CPU time nor build wall time.",
                "",
            ]
        )

        # A single sortable table preserves the association between build cost
        # and binary size. A fixed rank column would become stale after sorting.
        lines.extend(
            [
                "| Module | Cumulative Time | File Size (MiB) |",
                "|--------|----------------:|----------------:|",
            ]
        )

        for ext in report.extension_modules:
            name = ext["name"]
            cumulative_time = ext["cumulative_time"]
            # Link to individual extension module page
            safe_name = sanitize_filename(name)
            label = target_label(name, full_path=ext["path"])
            link = f'<a href="extensions/{quote(safe_name, safe="")}.html">{label}</a>'
            size = ext.get("file_size_mb")  # The analyzer divides bytes by 1024**2.
            size_text = "—" if size is None else f"{size:.2f}"
            lines.append(f"| {link} | {cumulative_time:.2f}s | {size_text} |")

        lines.append("")

        return "\n".join(lines)


def sanitize_filename(name: str) -> str:
    """Sanitize a module name for use as a filename.

    Dots are replaced with underscores to avoid pathlib treating them as
    file-extension separators (e.g. ``Path.with_suffix("")`` strips from the
    last dot, causing collisions for names like ``numpy._core._multiarray_umath``).

    Args:
        name: Module name like 'scipy.special.cython_special'

    Returns:
        Safe filename like 'scipy_special_cython_special'
    """
    # Replace characters that are problematic in filenames
    return name.replace(".", "_").replace("/", "_").replace("\\", "_").replace(":", "_")


def generate_extension_module_page(
    ext_module: dict[str, Any],
    graph_filename: str | None = None,
    compiler_settings: dict | None = None,
    settings_download: str | None = None,
) -> str:
    """Generate markdown content for an individual extension module page.

    Args:
        ext_module: Extension module dict with name, path, cumulative_time, file_size_mb
        graph_filename: Filename of the dependency graph SVG (if available)
        compiler_settings: Saved Meson source groups and linker parameters
        settings_download: Relative link to the settings JSON

    Returns:
        Markdown content for the page
    """
    name = ext_module["name"]
    path = ext_module["path"]
    cumulative_time = ext_module["cumulative_time"]
    file_size_mb = ext_module.get("file_size_mb")

    lines = [
        f"# {name}",
        "",
        "## Build Information",
        "",
        "| Property | Value |",
        "|----------|-------|",
        f"| Filename | {target_label(path)} |",
        f"| Build time | {cumulative_time:.2f}s |",
    ]

    if file_size_mb is not None:
        lines.append(f"| File size | {file_size_mb:.2f} MiB |")

    lines.append("")

    from .target_settings import render_target_settings

    lines.extend([render_target_settings(compiler_settings, settings_download), ""])

    if graph_filename:
        lines.extend(
            [
                "## Dependency Graph",
                "",
                f"![Build dependency graph for {name}, showing the files and "
                "intermediate targets needed to build this extension. Arrows run "
                "from prerequisites on the left toward the extension on the right. "
                "Where timing data is available, box labels include the recorded "
                f"command duration in seconds.]({graph_filename})",
                "",
            ]
        )

    return "\n".join(lines)


@register_section
class PackageSizeSection:
    """Wheel contents, grouped to make package-size reduction actionable."""

    @property
    def name(self) -> str:
        return "Package Size"

    @property
    def filename(self) -> str:
        return "package_size"

    def generate_markdown(self, report: BuildReport) -> str:
        from .package_size import render_package_size

        return render_package_size(
            report.wheel_contents, build_type=report.meson_buildtype
        ) + (
            "\n\n[Explore measured ELF sections](binary_sizes.md).\n"
            if report.binary_sizes
            else ""
        )


@register_section
class ParallelismSection:
    @property
    def name(self) -> str:
        return "Critical path & parallelism"

    @property
    def filename(self) -> str:
        return "parallelism"

    def generate_markdown(self, report: BuildReport) -> str:
        from .parallelism_page import render_parallelism

        return render_parallelism(report.parallelism)


@register_section
class HeaderSection:
    @property
    def name(self) -> str:
        return "Header dependencies"

    @property
    def filename(self) -> str:
        return "headers"

    def generate_markdown(self, report: BuildReport) -> str:
        from .header_page import render_headers

        return render_headers(report.header_exposure)


@register_section
class DiagnosticsSection:
    @property
    def name(self) -> str:
        return "Build diagnostics"

    @property
    def filename(self) -> str:
        return "diagnostics"

    def generate_markdown(self, report: BuildReport) -> str:
        from .diagnostics_page import render_diagnostics

        return render_diagnostics(
            report.diagnostics, include_installation=report.wheel_contents is not None
        )


@register_section
class BuildTargetsSection:
    name = "Build targets"
    filename = "build_targets"

    def generate_markdown(self, report: BuildReport) -> str:
        from .native_page import render_targets

        return render_targets(report.native_analysis)


def generate_all_sections(report: BuildReport) -> dict[str, str]:
    """Generate markdown for all registered sections.

    Args:
        report: BuildReport with analysis data

    Returns:
        Dict mapping filename to markdown content
    """
    sections = {}
    for section_class in selected_sections(report):
        section = section_class()
        content = section.generate_markdown(report)
        sections[section.filename] = content
    return sections


@register_section
class BinarySizeSection:
    name = "ELF section analysis"
    filename = "binary_sizes"

    def generate_markdown(self, report: BuildReport) -> str:
        from .analyzers.presentation import render_panel

        stages = {
            group["name"] for group in (report.binary_sizes or {}).get("groups", [])
        }
        note = (
            "Build outputs and wheel contents are separate stages; their sizes must not be added.\n\n"
            if {"Build outputs", "Wheel contents"} <= stages
            else ""
        )
        return "# ELF section analysis\n\n" + note + render_panel(report.binary_sizes)
