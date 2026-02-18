"""Build report data model and markdown generation."""

from __future__ import annotations

import json
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path
from typing import Any, Protocol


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

    # Metadata
    title: str = "Build Report"
    build_dir: Path | None = None
    generated_at: datetime = field(default_factory=datetime.now)

    # Timing analysis (from .ninja_log)
    total_build_time: float = 0.0
    total_targets: int = 0
    slowest_targets: list[dict[str, Any]] = field(default_factory=list)

    # Dependency analysis (from build.ninja)
    dependency_graph: dict[str, set[str]] = field(default_factory=dict)
    total_build_rules: int = 0

    # Extension module analysis
    extension_modules: list[dict[str, Any]] = field(default_factory=list)

    # Meson build configuration
    meson_buildtype: str | None = None

    # Generated assets
    graph_svg_path: Path | None = None

    @classmethod
    def from_analysis(
        cls,
        log_analysis: dict[str, Any] | None = None,
        ninja_build: Any | None = None,
        build_dir: Path | None = None,
        title: str = "Build Report",
    ) -> "BuildReport":
        """Create a BuildReport from analysis results.

        Args:
            log_analysis: Results from analyze_build_log()
            ninja_build: Parsed NinjaBuildFile object
            build_dir: Path to build directory
            title: Report title

        Returns:
            Populated BuildReport
        """
        report = cls(title=title, build_dir=build_dir)

        if log_analysis:
            report.total_build_time = log_analysis.get("total_time", 0.0)
            report.total_targets = log_analysis.get("total_targets", 0)
            report.slowest_targets = log_analysis.get("slowest_targets", [])

        if ninja_build:
            report.dependency_graph = ninja_build.build_dependency_graph()
            report.total_build_rules = len(ninja_build.build_statements)

            # Analyze extension modules if we have both ninja_build and log data
            if log_analysis and log_analysis.get("slowest_targets"):
                from .analyzer import analyze_extension_modules, parse_ninja_log

                # We need the raw DataFrame, so re-parse if we have build_dir
                if build_dir:
                    log_path = build_dir / ".ninja_log"
                    if log_path.exists():
                        log_df = parse_ninja_log(log_path)
                        report.extension_modules = analyze_extension_modules(
                            ninja_build, log_df, build_dir
                        )

        # Read Meson buildtype if available
        if build_dir:
            buildoptions_path = build_dir / "meson-info" / "intro-buildoptions.json"
            if buildoptions_path.exists():
                try:
                    with open(buildoptions_path) as f:
                        options = json.load(f)
                    for opt in options:
                        if opt.get("name") == "buildtype":
                            report.meson_buildtype = opt.get("value")
                            break
                except (json.JSONDecodeError, KeyError):
                    pass

        return report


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
        lines = [
            f"# {report.title}",
            "",
            f"*Generated: {report.generated_at.strftime('%Y-%m-%d %H:%M:%S')}*",
            "",
        ]

        if report.build_dir:
            lines.extend([f"**Build directory:** `{report.build_dir}`", ""])

        lines.extend(
            [
                "## Key Metrics",
                "",
                "| Metric | Value |",
                "|--------|-------|",
                f"| Total build time | {report.total_build_time:.2f}s |",
                f"| Total targets built | {report.total_targets} |",
                f"| Total build rules | {report.total_build_rules} |",
                "",
            ]
        )

        if report.slowest_targets:
            lines.extend(
                [
                    "## Top 15 Slowest Targets",
                    "",
                ]
            )
            for i, target in enumerate(report.slowest_targets[:15], 1):
                lines.append(f"{i}. `{target['name']}` ({target['duration']:.2f}s)")
            lines.append("")

        lines.extend(
            [
                "## Report Sections",
                "",
                "- [Timing Analysis](timing.html)",
                "- [Dependency Analysis](dependencies.html)",
                "- [Extension Modules](extension_modules.html)",
            ]
        )

        return "\n".join(lines)


@register_section
class TimingSection:
    """Detailed timing analysis section."""

    @property
    def name(self) -> str:
        return "Timing"

    @property
    def filename(self) -> str:
        return "timing"

    def generate_markdown(self, report: BuildReport) -> str:
        lines = [
            "# Timing Analysis",
            "",
            f"Total build time: **{report.total_build_time:.2f}s**",
            "",
            f"Total targets: **{report.total_targets}**",
            "",
        ]

        if report.slowest_targets:
            lines.extend(
                [
                    "## Slowest Targets",
                    "",
                    "| Rank | Target | Duration |",
                    "|------|--------|----------|",
                ]
            )

            for i, target in enumerate(report.slowest_targets[:50], 1):
                name = target["name"]
                # Truncate long names
                if len(name) > 60:
                    name = "..." + name[-57:]
                duration = target["duration"]
                lines.append(f"| {i} | `{name}` | {duration:.2f}s |")

            lines.append("")

        # Add timing distribution summary
        if report.slowest_targets:
            lines.extend(self._generate_distribution(report))

        return "\n".join(lines)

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
                name = target
                if len(name) > 50:
                    name = "..." + name[-47:]
                lines.append(f"| `{name}` | {count} |")

            lines.append("")

        # Include graph if available
        if report.graph_svg_path:
            lines.extend(
                [
                    "## Dependency Graph",
                    "",
                    f"![Dependency Graph]({report.graph_svg_path.name})",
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
            "Cumulative build time for Python extension modules (`.cpython-*.so`).",
            "This includes the time to build all transitive dependencies.",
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
                "## Extension Modules by Cumulative Build Time",
                "",
                "| Rank | Module | Cumulative Time |",
                "|------|--------|----------------|",
            ]
        )

        for i, ext in enumerate(report.extension_modules, 1):
            name = ext["name"]
            display_name = name
            # Truncate long names from the left
            if len(display_name) > 50:
                display_name = "..." + display_name[-47:]
            cumulative_time = ext["cumulative_time"]
            # Link to individual extension module page
            safe_name = sanitize_filename(name)
            link = f"[`{display_name}`](extensions/{safe_name}.html)"
            lines.append(f"| {i} | {link} | {cumulative_time:.2f}s |")

        lines.append("")

        # Add file size table if file sizes are available
        modules_with_size = [
            ext
            for ext in report.extension_modules
            if ext.get("file_size_mb") is not None
        ]
        if modules_with_size:
            lines.extend(
                [
                    "## Extension Modules by File Size",
                    "",
                ]
            )

            if report.meson_buildtype:
                lines.extend(
                    [
                        f"Meson buildtype: **{report.meson_buildtype}**",
                        "",
                    ]
                )

            lines.extend(
                [
                    "| Rank | Module | File Size |",
                    "|------|--------|----------|",
                ]
            )

            # Sort by file size descending
            sorted_by_size = sorted(
                modules_with_size,
                key=lambda x: x["file_size_mb"],
                reverse=True,
            )

            for i, ext in enumerate(sorted_by_size, 1):
                name = ext["name"]
                display_name = name
                if len(display_name) > 50:
                    display_name = "..." + display_name[-47:]
                file_size_mb = ext["file_size_mb"]
                # Link to individual extension module page
                safe_name = sanitize_filename(name)
                link = f"[`{display_name}`](extensions/{safe_name}.html)"
                lines.append(f"| {i} | {link} | {file_size_mb:.2f} MB |")

            lines.append("")

        return "\n".join(lines)


def sanitize_filename(name: str) -> str:
    """Sanitize a module name for use as a filename.

    Args:
        name: Module name like 'scipy.special.cython_special'

    Returns:
        Safe filename like 'scipy.special.cython_special'
    """
    # Replace characters that are problematic in filenames
    return name.replace("/", "_").replace("\\", "_").replace(":", "_")


def generate_extension_module_page(
    ext_module: dict[str, Any],
    graph_filename: str | None = None,
) -> str:
    """Generate markdown content for an individual extension module page.

    Args:
        ext_module: Extension module dict with name, path, cumulative_time, file_size_mb
        graph_filename: Filename of the dependency graph SVG (if available)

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
        f"| Filename | `{path}` |",
        f"| Build time | {cumulative_time:.2f}s |",
    ]

    if file_size_mb is not None:
        lines.append(f"| File size | {file_size_mb:.2f} MB |")

    lines.append("")

    if graph_filename:
        lines.extend(
            [
                "## Dependency Graph",
                "",
                f"![Dependency graph for {name}]({graph_filename})",
                "",
            ]
        )

    return "\n".join(lines)


def generate_all_sections(report: BuildReport) -> dict[str, str]:
    """Generate markdown for all registered sections.

    Args:
        report: BuildReport with analysis data

    Returns:
        Dict mapping filename to markdown content
    """
    sections = {}
    for section_class in _section_registry:
        section = section_class()
        content = section.generate_markdown(report)
        sections[section.filename] = content
    return sections
