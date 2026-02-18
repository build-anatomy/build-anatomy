"""Tests for the report module."""

from datetime import datetime
from pathlib import Path

import pytest

from ninja_buildalyzer.report import (
    BuildReport,
    SummarySection,
    TimingSection,
    DependencySection,
    generate_all_sections,
    get_registered_sections,
)


@pytest.fixture
def sample_log_analysis() -> dict:
    """Sample log analysis results."""
    return {
        "total_time": 45.5,
        "total_targets": 100,
        "slowest_targets": [
            {"name": "slow_target.o", "duration": 15.0},
            {"name": "medium_target.o", "duration": 5.0},
            {"name": "fast_target.o", "duration": 1.0},
            {"name": "faster_target.o", "duration": 0.5},
            {"name": "fastest_target.o", "duration": 0.1},
        ],
    }


@pytest.fixture
def sample_ninja_build():
    """Mock NinjaBuildFile object."""

    class MockNinjaBuild:
        build_statements = [1, 2, 3, 4, 5]  # 5 statements

        def build_dependency_graph(self):
            return {
                "app": {"foo.o", "bar.o"},
                "foo.o": {"foo.c"},
                "bar.o": {"bar.c", "header.h"},
            }

    return MockNinjaBuild()


class TestBuildReport:
    """Tests for BuildReport class."""

    def test_default_values(self) -> None:
        """Test default BuildReport creation."""
        report = BuildReport()

        assert report.title == "Build Report"
        assert report.build_dir is None
        assert report.total_build_time == 0.0
        assert report.total_targets == 0
        assert report.slowest_targets == []
        assert report.dependency_graph == {}

    def test_from_analysis_with_log(self, sample_log_analysis: dict) -> None:
        """Test creating report from log analysis."""
        report = BuildReport.from_analysis(
            log_analysis=sample_log_analysis,
            title="Test Report",
        )

        assert report.title == "Test Report"
        assert report.total_build_time == 45.5
        assert report.total_targets == 100
        assert len(report.slowest_targets) == 5

    def test_from_analysis_with_ninja_build(self, sample_ninja_build) -> None:
        """Test creating report from ninja build."""
        report = BuildReport.from_analysis(
            ninja_build=sample_ninja_build,
        )

        assert len(report.dependency_graph) == 3
        assert report.total_build_rules == 5

    def test_from_analysis_full(
        self, sample_log_analysis: dict, sample_ninja_build
    ) -> None:
        """Test creating report with all data."""
        build_dir = Path("/test/build")
        report = BuildReport.from_analysis(
            log_analysis=sample_log_analysis,
            ninja_build=sample_ninja_build,
            build_dir=build_dir,
            title="Full Report",
        )

        assert report.title == "Full Report"
        assert report.build_dir == build_dir
        assert report.total_build_time == 45.5
        assert len(report.dependency_graph) == 3


class TestSummarySection:
    """Tests for SummarySection."""

    def test_properties(self) -> None:
        """Test section properties."""
        section = SummarySection()
        assert section.name == "Summary"
        assert section.filename == "index"

    def test_generate_markdown(self, sample_log_analysis: dict) -> None:
        """Test markdown generation."""
        report = BuildReport.from_analysis(
            log_analysis=sample_log_analysis,
            title="Test Build",
        )
        section = SummarySection()

        markdown = section.generate_markdown(report)

        assert "# Test Build" in markdown
        assert "Key Metrics" in markdown
        assert "45.50s" in markdown
        assert "100" in markdown
        assert "Top 15 Slowest Targets" in markdown
        assert "slow_target.o" in markdown

    def test_generate_markdown_with_build_dir(self) -> None:
        """Test markdown includes build dir when set."""
        report = BuildReport(
            title="Test",
            build_dir=Path("/path/to/build"),
        )
        section = SummarySection()

        markdown = section.generate_markdown(report)

        assert "/path/to/build" in markdown

    def test_generate_markdown_empty_report(self) -> None:
        """Test markdown generation with empty report."""
        report = BuildReport()
        section = SummarySection()

        markdown = section.generate_markdown(report)

        # Should still produce valid markdown
        assert "# Build Report" in markdown
        assert "0.00s" in markdown


class TestTimingSection:
    """Tests for TimingSection."""

    def test_properties(self) -> None:
        """Test section properties."""
        section = TimingSection()
        assert section.name == "Timing"
        assert section.filename == "timing"

    def test_generate_markdown(self, sample_log_analysis: dict) -> None:
        """Test markdown generation."""
        report = BuildReport.from_analysis(log_analysis=sample_log_analysis)
        section = TimingSection()

        markdown = section.generate_markdown(report)

        assert "# Timing Analysis" in markdown
        assert "45.50s" in markdown
        assert "Slowest Targets" in markdown
        assert "slow_target.o" in markdown
        assert "Timing Distribution" in markdown

    def test_timing_distribution_buckets(self) -> None:
        """Test timing distribution buckets."""
        report = BuildReport(
            slowest_targets=[
                {"name": "a", "duration": 15.0},  # > 10s
                {"name": "b", "duration": 7.0},   # 5-10s
                {"name": "c", "duration": 3.0},   # 1-5s
                {"name": "d", "duration": 0.5},   # < 1s
            ]
        )
        section = TimingSection()

        markdown = section.generate_markdown(report)

        assert "> 10s" in markdown
        assert "5-10s" in markdown
        assert "1-5s" in markdown
        assert "< 1s" in markdown

    def test_long_target_names_truncated(self) -> None:
        """Test that long target names are truncated."""
        long_name = "a" * 100
        report = BuildReport(
            slowest_targets=[{"name": long_name, "duration": 1.0}]
        )
        section = TimingSection()

        markdown = section.generate_markdown(report)

        # Should be truncated with ellipsis
        assert "..." in markdown
        assert long_name not in markdown


class TestDependencySection:
    """Tests for DependencySection."""

    def test_properties(self) -> None:
        """Test section properties."""
        section = DependencySection()
        assert section.name == "Dependencies"
        assert section.filename == "dependencies"

    def test_generate_markdown_no_deps(self) -> None:
        """Test markdown when no dependency data."""
        report = BuildReport()
        section = DependencySection()

        markdown = section.generate_markdown(report)

        assert "# Dependency Analysis" in markdown
        assert "No dependency information available" in markdown

    def test_generate_markdown_with_deps(self, sample_ninja_build) -> None:
        """Test markdown with dependency data."""
        report = BuildReport.from_analysis(ninja_build=sample_ninja_build)
        section = DependencySection()

        markdown = section.generate_markdown(report)

        assert "# Dependency Analysis" in markdown
        assert "Total build rules" in markdown
        assert "Targets with Most Dependencies" in markdown

    def test_generate_markdown_with_graph(self, sample_ninja_build) -> None:
        """Test markdown includes graph when available."""
        report = BuildReport.from_analysis(ninja_build=sample_ninja_build)
        report.graph_svg_path = Path("deps.svg")
        section = DependencySection()

        markdown = section.generate_markdown(report)

        assert "Dependency Graph" in markdown
        assert "deps.svg" in markdown


class TestSectionRegistry:
    """Tests for section registry."""

    def test_default_sections_registered(self) -> None:
        """Test that default sections are registered."""
        sections = get_registered_sections()

        # Should have at least the 3 default sections
        assert len(sections) >= 3

        section_names = [s().name for s in sections]
        assert "Summary" in section_names
        assert "Timing" in section_names
        assert "Dependencies" in section_names


class TestGenerateAllSections:
    """Tests for generate_all_sections function."""

    def test_generates_all_registered_sections(
        self, sample_log_analysis: dict
    ) -> None:
        """Test that all sections are generated."""
        report = BuildReport.from_analysis(log_analysis=sample_log_analysis)

        sections = generate_all_sections(report)

        assert "index" in sections
        assert "timing" in sections
        assert "dependencies" in sections

    def test_section_content_is_markdown(
        self, sample_log_analysis: dict
    ) -> None:
        """Test that section content is valid markdown."""
        report = BuildReport.from_analysis(log_analysis=sample_log_analysis)

        sections = generate_all_sections(report)

        for filename, content in sections.items():
            assert isinstance(content, str)
            # All sections should start with a heading
            assert content.startswith("#")
