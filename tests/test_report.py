"""Tests for the report module."""

from pathlib import Path
from html import unescape
import zipfile

import pytest

from build_anatomy.report import (
    BuildReport,
    SummarySection,
    TimingSection,
    DependencySection,
    ExtensionModulesSection,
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

    from build_anatomy.ninja_parser import BuildStatement

    class MockNinjaBuild:
        compiler_deps = None
        build_statements = [BuildStatement([f"out{i}"], "cc", []) for i in range(5)]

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

    def test_artifact_sizes_include_all_command_outputs(self, tmp_path: Path) -> None:
        wheel = tmp_path / "example.whl"
        with zipfile.ZipFile(wheel, "w") as archive:
            archive.writestr("example/data.bin", b"w" * 1_000_000)
        (tmp_path / "small.o").write_bytes(b"o" * 10)
        (tmp_path / "large.a").write_bytes(b"a" * 2**20)
        report = BuildReport.from_analysis(
            log_analysis={
                "slowest_targets": [
                    {
                        "name": "small.o, large.a, cleaned.o",
                        "outputs": ["small.o", "large.a", "cleaned.o"],
                        "duration": 3.0,
                        "cpu_s": 5.0,
                    }
                ]
            },
            build_dir=tmp_path,
            wheel_path=wheel,
        )
        assert report.wheel_size_bytes == wheel.stat().st_size
        assert report.wheel_contents["installed_bytes"] == 1_000_000
        assert report.largest_output == {"name": "large.a", "size_bytes": 2**20}
        markdown = SummarySection().generate_markdown(report)
        assert "1.00 MB" in markdown
        assert "1.00 MiB" in markdown
        assert "3.00s" in markdown
        assert "5.00s" in markdown
        assert "large.a" in markdown
        assert "example.whl" in markdown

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
        assert "slow_target.o" in unescape(markdown)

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
        assert "0.00s" not in markdown
        assert "—" in markdown

    def test_memory_card_uses_largest_measured_target(self) -> None:
        report = BuildReport(
            total_targets=3,
            slowest_targets=[
                {"name": "first.o", "duration": 2.0, "peak_process_rss_bytes": 2**30},
                {
                    "name": "second.o",
                    "duration": 1.0,
                    "peak_process_rss_bytes": 2 * 2**30,
                },
                {"name": "unknown.o", "duration": 0.5},
            ],
        )
        markdown = SummarySection().generate_markdown(report)
        assert "2.00 GiB" in markdown
        assert "3.00 GiB" not in markdown
        assert "Largest measured process peak" in markdown
        assert "targets measured" not in markdown
        assert markdown.index("report-metrics") < markdown.index("## Build Information")

    def test_unmeasured_memory_card_is_not_zero(self) -> None:
        markdown = SummarySection().generate_markdown(BuildReport())
        assert '<strong class="report-card-value">—</strong>' in markdown
        assert "Not measured" in markdown

    def test_title_with_project_name_and_version(self) -> None:
        """Test title includes project name and version."""
        report = BuildReport(
            project_name="NumPy",
            project_version="2.5.0",
        )
        section = SummarySection()

        markdown = section.generate_markdown(report)

        assert "# NumPy 2.5.0 - Build Report" in markdown

    def test_title_truncates_version_at_plus(self) -> None:
        """Test that version string is truncated at '+' character."""
        report = BuildReport(
            project_name="NumPy",
            project_version="2.5.0.dev0+git20260119.4dae4e5",
        )
        section = SummarySection()

        markdown = section.generate_markdown(report)

        # Should truncate at '+'
        assert "# NumPy 2.5.0.dev0 - Build Report" in markdown
        # Should NOT contain the git hash part
        assert "git20260119" not in markdown.split("\n")[0]

    def test_title_with_project_name_only(self) -> None:
        """Test title with project name but no version."""
        report = BuildReport(
            project_name="SciPy",
        )
        section = SummarySection()

        markdown = section.generate_markdown(report)

        assert "# SciPy - Build Report" in markdown

    def test_build_information_table(self) -> None:
        """Test Build Information table contains all expected fields."""
        report = BuildReport(
            project_name="NumPy",
            project_version="2.5.0",
            build_machine_os="linux",
            build_machine_cpu="x86_64",
            meson_buildtype="debugoptimized",
            build_dir=Path("/path/to/build"),
        )
        section = SummarySection()

        markdown = section.generate_markdown(report)

        assert "## Build Information" in markdown
        assert "| Project | NumPy |" in markdown
        assert "| Version | 2.5.0 |" in markdown
        assert "| Build machine | linux (x86_64) |" in markdown
        assert "| Build type | debugoptimized |" in markdown
        assert 'title="/path/to/build">/path/to/build</code>' in markdown

    def test_build_information_table_partial_data(self) -> None:
        """Test Build Information table with only some fields set."""
        report = BuildReport(
            project_name="NumPy",
            meson_buildtype="release",
        )
        section = SummarySection()

        markdown = section.generate_markdown(report)

        assert "## Build Information" in markdown
        assert "| Project | NumPy |" in markdown
        assert "| Build type | release |" in markdown
        # Version and machine info should not appear
        assert "| Version |" not in markdown
        assert "| Build machine |" not in markdown

    def test_build_information_table_os_only(self) -> None:
        """Test Build Information shows OS without CPU if only OS is set."""
        report = BuildReport(
            build_machine_os="darwin",
        )
        section = SummarySection()

        markdown = section.generate_markdown(report)

        assert "| Build machine | darwin |" in markdown

    def test_build_information_table_cpu_only(self) -> None:
        """Test Build Information shows CPU if only CPU is set."""
        report = BuildReport(
            build_machine_cpu="aarch64",
        )
        section = SummarySection()

        markdown = section.generate_markdown(report)

        assert "| Build machine | aarch64 |" in markdown


class TestTimingSection:
    """Tests for TimingSection."""

    def test_properties(self) -> None:
        """Test section properties."""
        section = TimingSection()
        assert section.name == "Command timings"
        assert section.filename == "timing"

    def test_generate_markdown(self, sample_log_analysis: dict) -> None:
        """Test markdown generation."""
        report = BuildReport.from_analysis(log_analysis=sample_log_analysis)
        section = TimingSection()

        markdown = section.generate_markdown(report)

        assert "# Command timings" in markdown
        assert "45.50s" in markdown
        assert "## Commands" in markdown
        assert "slow_target.o" in unescape(markdown)
        assert "Timing Distribution" in markdown

    def test_timing_distribution_buckets(self) -> None:
        """Test timing distribution buckets."""
        report = BuildReport(
            slowest_targets=[
                {"name": "a", "duration": 15.0},  # > 10s
                {"name": "b", "duration": 7.0},  # 5-10s
                {"name": "c", "duration": 3.0},  # 1-5s
                {"name": "d", "duration": 0.5},  # < 1s
            ]
        )
        section = TimingSection()

        markdown = section.generate_markdown(report)

        assert "> 10s" in markdown
        assert "5-10s" in markdown
        assert "1-5s" in markdown
        assert "< 1s" in markdown

    def test_long_target_names_preserved(self) -> None:
        """Full names remain available for display, copying and hover."""
        long_name = "a" * 100
        report = BuildReport(slowest_targets=[{"name": long_name, "duration": 1.0}])
        section = TimingSection()

        markdown = section.generate_markdown(report)

        assert f'title="{long_name}">{long_name}</code>' in markdown

    def test_sortable_table_includes_targets_outside_slowest_fifty(self) -> None:
        report = BuildReport(
            slowest_targets=[
                {"name": f"slow_{i}.o", "duration": 10.0} for i in range(50)
            ]
            + [
                {
                    "name": "large.o",
                    "duration": 0.1,
                    "peak_process_rss_bytes": 3 * 2**30,
                    "cpu_s": 0.05,
                }
            ]
        )
        markdown = TimingSection().generate_markdown(report)
        assert markdown.count("| Command | Duration |") == 1
        assert "large.o</code> | 0.10s | 0.05s | 3072.0 |" in markdown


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


class TestExtensionModulesSection:
    """Tests for ExtensionModulesSection."""

    def test_properties(self) -> None:
        """Test section properties."""
        section = ExtensionModulesSection()
        assert section.name == "Extension modules"
        assert section.filename == "extension_modules"

    def test_generate_markdown_no_data(self) -> None:
        """Test markdown when no extension module data."""
        report = BuildReport()
        section = ExtensionModulesSection()

        markdown = section.generate_markdown(report)

        assert "# Extension Modules" in markdown
        assert "No extension module data available" in markdown

    def test_generate_markdown_with_data(self) -> None:
        """Test markdown with extension module data."""
        report = BuildReport(
            extension_modules=[
                {
                    "name": "scipy.special.cython_special",
                    "path": "scipy/special/cython_special.cpython-314-x86_64-linux-gnu.so",
                    "cumulative_time": 45.5,
                    "file_size_mb": None,
                },
                {
                    "name": "scipy.linalg._fblas",
                    "path": "scipy/linalg/_fblas.cpython-314-x86_64-linux-gnu.so",
                    "cumulative_time": 30.0,
                    "file_size_mb": None,
                },
            ]
        )
        section = ExtensionModulesSection()

        markdown = section.generate_markdown(report)

        assert "# Extension Modules" in markdown
        assert "Total extension modules: **2**" in markdown
        assert "scipy.special.cython_special" in unescape(markdown)
        assert "45.50s" in markdown
        assert "scipy.linalg._fblas" in unescape(markdown)
        assert "30.00s" in markdown

    def test_generate_markdown_with_file_sizes(self) -> None:
        """Time and size stay in one row, with module-page links preserved."""
        report = BuildReport(
            extension_modules=[
                {
                    "name": "scipy.special.cython_special",
                    "path": "path1.so",
                    "cumulative_time": 45.5,
                    "file_size_mb": 2.5,
                },
                {
                    "name": "scipy.linalg._fblas",
                    "path": "path2.so",
                    "cumulative_time": 30.0,
                    "file_size_mb": 5.0,
                },
            ],
            meson_buildtype="debugoptimized",
        )
        section = ExtensionModulesSection()

        markdown = section.generate_markdown(report)

        assert markdown.count("| Module | Cumulative Time | File Size (MiB) |") == 1
        assert "Build type: **debugoptimized**" in markdown
        assert "| 30.00s | 5.00 |" in markdown
        assert "| 45.50s | 2.50 |" in markdown
        assert markdown.count("extensions/scipy_special_cython_special.html") == 1

    def test_long_module_names_preserved(self) -> None:
        """Keep the complete module name and expose the file path on hover."""
        long_name = "a." * 30 + "module"
        report = BuildReport(
            extension_modules=[
                {
                    "name": long_name,
                    "path": "path.so",
                    "cumulative_time": 1.0,
                    "file_size_mb": None,
                }
            ]
        )
        section = ExtensionModulesSection()

        markdown = section.generate_markdown(report)

        assert f'title="path.so">{long_name}</code>' in markdown


class TestSectionRegistry:
    """Tests for section registry."""

    def test_default_sections_registered(self) -> None:
        """Test that default sections are registered."""
        sections = get_registered_sections()

        # Should have at least the 4 default sections
        assert len(sections) >= 4

        section_names = [s().name for s in sections]
        assert "Summary" in section_names
        assert "Command timings" in section_names
        assert "Dependencies" in section_names
        assert "Extension modules" in section_names


class TestGenerateAllSections:
    """Tests for generate_all_sections function."""

    def test_generates_all_registered_sections(self, sample_log_analysis: dict) -> None:
        """Test that all sections are generated."""
        report = BuildReport.from_analysis(log_analysis=sample_log_analysis)

        sections = generate_all_sections(report)

        assert "index" in sections
        assert "timing" in sections
        assert "dependencies" in sections
        assert "extension_modules" not in sections
        assert "package_size" not in sections

    def test_section_content_is_markdown(self, sample_log_analysis: dict) -> None:
        """Test that section content is valid markdown."""
        report = BuildReport.from_analysis(log_analysis=sample_log_analysis)

        sections = generate_all_sections(report)

        for filename, content in sections.items():
            assert isinstance(content, str)
            # All sections should start with a heading
            assert content.startswith("#")


def test_trace_labels_cannot_terminate_embedded_script():
    import json

    trace = json.dumps([{"name": "</script><script>alert(1)</script>"}])
    section = "\n".join(SummarySection()._generate_perfetto_section(trace))
    assert "<script>alert(1)" not in section
    assert "\\u003c/script>" in section
