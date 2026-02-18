"""Build report data model and markdown generation."""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path
from typing import Any, Callable, Protocol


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

        lines.extend([
            "## Key Metrics",
            "",
            f"| Metric | Value |",
            f"|--------|-------|",
            f"| Total build time | {report.total_build_time:.2f}s |",
            f"| Total targets built | {report.total_targets} |",
            f"| Total build rules | {report.total_build_rules} |",
            "",
        ])

        if report.slowest_targets:
            lines.extend([
                "## Top 15 Slowest Targets",
                "",
            ])
            for i, target in enumerate(report.slowest_targets[:15], 1):
                lines.append(
                    f"{i}. `{target['name']}` ({target['duration']:.2f}s)"
                )
            lines.append("")

        lines.extend([
            "## Report Sections",
            "",
            "- [Timing Analysis](timing.html)",
            "- [Dependency Analysis](dependencies.html)",
        ])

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
            lines.extend([
                "## Slowest Targets",
                "",
                "| Rank | Target | Duration |",
                "|------|--------|----------|",
            ])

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

        lines.extend([
            "| Time Range | Count |",
            "|------------|-------|",
        ])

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
            lines.extend([
                "*No dependency information available.*",
                "",
                "To include dependency analysis, ensure `build.ninja` is present ",
                "in the build directory.",
            ])
            return "\n".join(lines)

        lines.extend([
            f"Total build rules: **{report.total_build_rules}**",
            "",
            f"Total nodes in graph: **{len(report.dependency_graph)}**",
            "",
        ])

        # Find targets with most dependencies
        dep_counts = [
            (target, len(deps))
            for target, deps in report.dependency_graph.items()
        ]
        dep_counts.sort(key=lambda x: x[1], reverse=True)

        if dep_counts:
            lines.extend([
                "## Targets with Most Dependencies",
                "",
                "| Target | Dependencies |",
                "|--------|--------------|",
            ])

            for target, count in dep_counts[:20]:
                name = target
                if len(name) > 50:
                    name = "..." + name[-47:]
                lines.append(f"| `{name}` | {count} |")

            lines.append("")

        # Include graph if available
        if report.graph_svg_path:
            lines.extend([
                "## Dependency Graph",
                "",
                f"![Dependency Graph]({report.graph_svg_path.name})",
                "",
            ])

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
