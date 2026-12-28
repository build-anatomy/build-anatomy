"""Tests for the Zensical generator module."""

from pathlib import Path

import pytest
import tomllib
from click.testing import CliRunner

from build_anatomy.cli import main
from build_anatomy.site_generator import (
    generate_zensical_config,
    generate_docs_directory,
    generate_site,
)
from build_anatomy.report import BuildReport


@pytest.mark.parametrize("content", ["", "# ninja log v7\n"])
def test_empty_log_report(tmp_path: Path, content: str) -> None:
    (tmp_path / ".ninja_log").write_text(content)
    output = tmp_path / "report"
    result = CliRunner().invoke(main, ["report", str(tmp_path), "-o", str(output)])
    assert result.exit_code == 0, result.output
    assert (output / "site/index.html").exists()
    assert (output / "docs/trace.json").read_text() == "[]"
    assert not (output / "docs/timeline.svg").exists()


@pytest.fixture
def sample_report() -> BuildReport:
    """Create a sample BuildReport for testing."""
    return BuildReport(
        title="Test Build Report",
        build_dir=Path("/test/build"),
        total_build_time=45.5,
        total_targets=100,
        slowest_targets=[
            {"name": "slow.o", "duration": 15.0},
            {"name": "medium.o", "duration": 5.0},
            {"name": "fast.o", "duration": 1.0},
        ],
        dependency_graph={
            "app": {"foo.o", "bar.o"},
            "foo.o": {"foo.c"},
        },
        total_build_rules=10,
    )


@pytest.fixture
def sample_build_dir(tmp_path: Path) -> Path:
    """Create a sample build directory with ninja files."""
    # Create .ninja_log
    log_content = """# ninja log v5
0	1000	1234567890	obj/test.o	abc123
1000	2000	1234567890	app	def456
"""
    (tmp_path / ".ninja_log").write_text(log_content)

    # Create build.ninja
    ninja_content = """
rule cc
  command = gcc -c $in -o $out

build obj/test.o: cc src/test.c
build app: link obj/test.o
"""
    (tmp_path / "build.ninja").write_text(ninja_content)

    return tmp_path


class TestGenerateZensicalConfig:
    """Tests for generate_zensical_config function."""

    def test_creates_zensical_toml(
        self, sample_report: BuildReport, tmp_path: Path
    ) -> None:
        """Test that zensical.toml is created."""
        config_path = generate_zensical_config(sample_report, tmp_path)

        assert config_path.exists()
        assert config_path.name == "zensical.toml"

    def test_config_has_site_name(
        self, sample_report: BuildReport, tmp_path: Path
    ) -> None:
        """Test that config includes site name from report title."""
        config_path = generate_zensical_config(sample_report, tmp_path)

        with open(config_path, "rb") as f:
            config = tomllib.load(f)["project"]

        assert config["site_name"] == "Test Build Report"

    def test_config_has_navigation(
        self, sample_report: BuildReport, tmp_path: Path
    ) -> None:
        """Test that config includes navigation."""
        config_path = generate_zensical_config(sample_report, tmp_path)

        with open(config_path, "rb") as f:
            config = tomllib.load(f)["project"]

        assert "nav" in config
        assert len(config["nav"]) >= 3  # At least 3 default sections

    def test_config_has_theme(self, sample_report: BuildReport, tmp_path: Path) -> None:
        """Test that config includes a theme."""
        config_path = generate_zensical_config(sample_report, tmp_path)

        with open(config_path, "rb") as f:
            config = tomllib.load(f)["project"]

        assert "theme" in config

    def test_title_is_escaped_as_toml(self, tmp_path: Path) -> None:
        title = 'Build "report" \\ test\nUnicode: 🛠'
        path = generate_zensical_config(BuildReport(title=title), tmp_path)
        assert tomllib.loads(path.read_text())["project"]["site_name"] == title

    def test_sorting_assets_are_local_and_ordered(self, tmp_path: Path) -> None:
        path = generate_zensical_config(BuildReport(), tmp_path)
        config = tomllib.loads(path.read_text())["project"]
        scripts = config["extra_javascript"]
        assert scripts.index("js/tablesort.js") < scripts.index("js/report-tables.js")
        assert all(not script.startswith("https:") for script in scripts)
        assert config["extra_css"] == ["css/report.css"]
        assert config["theme"]["palette"]["scheme"] == "default"
        assert "toggle" not in config["theme"]["palette"]

    def test_instant_navigation_needs_publication_url(self, tmp_path: Path) -> None:
        report = BuildReport()
        path = generate_zensical_config(report, tmp_path)
        config = tomllib.loads(path.read_text())["project"]
        assert "navigation.instant" not in config["theme"]["features"]
        report.site_url = "https://example.org/reports/scipy/"
        path = generate_zensical_config(report, tmp_path)
        config = tomllib.loads(path.read_text())["project"]
        assert "navigation.instant" in config["theme"]["features"]
        assert config["site_url"] == report.site_url


class TestGenerateDocsDirectory:
    """Tests for generate_docs_directory function."""

    def test_creates_docs_directory(
        self, sample_report: BuildReport, tmp_path: Path
    ) -> None:
        """Test that docs/ directory is created."""
        docs_dir = generate_docs_directory(sample_report, tmp_path)

        assert docs_dir.exists()
        assert docs_dir.name == "docs"

    def test_creates_index_md(self, sample_report: BuildReport, tmp_path: Path) -> None:
        """Test that index.md is created."""
        docs_dir = generate_docs_directory(sample_report, tmp_path)

        index_file = docs_dir / "index.md"
        assert index_file.exists()

        content = index_file.read_text()
        assert "Test Build Report" in content

    def test_creates_timing_md(
        self, sample_report: BuildReport, tmp_path: Path
    ) -> None:
        """Test that timing.md is created."""
        docs_dir = generate_docs_directory(sample_report, tmp_path)

        timing_file = docs_dir / "timing.md"
        assert timing_file.exists()

        content = timing_file.read_text()
        assert "Command timings" in content

    def test_creates_dependencies_md(
        self, sample_report: BuildReport, tmp_path: Path
    ) -> None:
        """Test that dependencies.md is created."""
        docs_dir = generate_docs_directory(sample_report, tmp_path)

        deps_file = docs_dir / "dependencies.md"
        assert deps_file.exists()

        content = deps_file.read_text()
        assert "Dependency Analysis" in content

    def test_copies_graph_svg(self, tmp_path: Path) -> None:
        """Test that graph SVG is copied if available."""
        # Create a fake SVG file
        graph_svg = tmp_path / "deps.svg"
        graph_svg.write_text("<svg></svg>")

        report = BuildReport(
            title="Test",
            graph_svg_path=graph_svg,
        )

        output_dir = tmp_path / "output"
        output_dir.mkdir()

        docs_dir = generate_docs_directory(report, output_dir)

        copied_svg = docs_dir / "deps.svg"
        assert copied_svg.exists()


class TestGenerateSite:
    """Tests for generate_site function."""

    def test_creates_output_directory(
        self, sample_report: BuildReport, tmp_path: Path
    ) -> None:
        """Test that output directory is created."""
        output_dir = tmp_path / "report"

        generate_site(sample_report, output_dir, build=False)

        assert output_dir.exists()

    def test_generates_zensical_toml(
        self, sample_report: BuildReport, tmp_path: Path
    ) -> None:
        """Test that zensical.toml is generated."""
        output_dir = tmp_path / "report"

        generate_site(sample_report, output_dir, build=False)

        assert (output_dir / "zensical.toml").exists()

    def test_generates_docs_directory(
        self, sample_report: BuildReport, tmp_path: Path
    ) -> None:
        """Test that docs/ is generated."""
        output_dir = tmp_path / "report"

        generate_site(sample_report, output_dir, build=False)

        assert (output_dir / "docs").exists()
        assert (output_dir / "docs" / "index.md").exists()

    def test_build_creates_site_directory(
        self, sample_report: BuildReport, tmp_path: Path
    ) -> None:
        """Test that zensical build creates site/."""
        output_dir = tmp_path / "report"

        site_path = generate_site(sample_report, output_dir, build=True)

        assert site_path.exists()
        assert (site_path / "index.html").exists()
        assert (site_path / "js/tablesort.js").exists()
        assert (site_path / "js/report-tables.js").exists()
        assert "Tristen Brown" in (site_path / "js/tablesort-LICENSE.txt").read_text()
        assert "js/report-tables.js" in (site_path / "timing.html").read_text()
        assert (site_path / "css/report.css").exists()
        assert "css/report.css" in (site_path / "index.html").read_text()


class TestReportCommand:
    """Tests for the report CLI command."""

    def test_report_command_basic(self, sample_build_dir: Path, tmp_path: Path) -> None:
        """Test basic report command execution."""
        runner = CliRunner()
        output_dir = tmp_path / "report"

        result = runner.invoke(
            main,
            [
                "report",
                str(sample_build_dir),
                "-o",
                str(output_dir),
            ],
        )

        assert result.exit_code == 0
        assert "Report generated:" in result.output
        assert (output_dir / "site" / "index.html").exists()

    def test_report_command_with_title(
        self, sample_build_dir: Path, tmp_path: Path
    ) -> None:
        """Test report command with custom title."""
        runner = CliRunner()
        output_dir = tmp_path / "report"

        result = runner.invoke(
            main,
            [
                "report",
                str(sample_build_dir),
                "-o",
                str(output_dir),
                "-t",
                "My Custom Title",
            ],
        )

        assert result.exit_code == 0

        # Check that title is in generated content
        index_content = (output_dir / "docs" / "index.md").read_text()
        assert "My Custom Title" in index_content

    def test_report_command_no_graph(
        self, sample_build_dir: Path, tmp_path: Path
    ) -> None:
        """Test report command with --no-graph option."""
        runner = CliRunner()
        output_dir = tmp_path / "report"

        result = runner.invoke(
            main,
            [
                "report",
                str(sample_build_dir),
                "-o",
                str(output_dir),
                "--no-graph",
            ],
        )

        assert result.exit_code == 0
        # Should not have generated a graph
        assert not (output_dir / "docs" / "deps.svg").exists()

    def test_report_command_empty_dir_fails(self, tmp_path: Path) -> None:
        """Test that report fails with empty directory."""
        runner = CliRunner()
        empty_dir = tmp_path / "empty"
        empty_dir.mkdir()

        result = runner.invoke(
            main,
            [
                "report",
                str(empty_dir),
            ],
        )

        assert result.exit_code != 0
        assert "No ninja files found" in result.output

    def test_report_help(self) -> None:
        """Test report command help."""
        runner = CliRunner()
        result = runner.invoke(main, ["report", "--help"])

        assert result.exit_code == 0
        assert "Generate a Zensical website" in result.output
        assert "--output-dir" in result.output
        assert "--title" in result.output
        assert "--serve" in result.output


def test_renderer_uses_own_interpreter(tmp_path, sample_report, monkeypatch):
    import sys
    from build_anatomy.site_generator import serve_site

    # Neither the console executable nor a same-named report-local module is trusted.
    decoy = tmp_path / "zensical"
    decoy.write_text("#!/bin/sh\nexit 99\n")
    decoy.chmod(0o755)
    (tmp_path / "zensical.py").write_text('raise RuntimeError("decoy imported")')
    monkeypatch.setenv("PATH", str(tmp_path))
    assert (generate_site(sample_report, tmp_path) / "index.html").exists()
    decoy.unlink()
    assert (generate_site(sample_report, tmp_path) / "index.html").exists()
    calls = []
    monkeypatch.setattr(
        "build_anatomy.site_generator.subprocess.run",
        lambda args, **kw: calls.append((args, kw)),
    )
    serve_site(tmp_path, port=8765)
    assert calls[0][0][:4] == [sys.executable, "-I", "-m", "zensical"]
    assert calls[0][0][-1] == "localhost:8765"
    assert calls[0][1]["cwd"] == tmp_path


@pytest.mark.parametrize("policy", [None, False, True])
def test_graph_policy_covers_extension_pages(tmp_path, monkeypatch, policy):
    from build_anatomy.pipeline import BuildInputs, read_inputs, analyze, render

    (tmp_path / "build.ninja").write_text(
        "rule link\n  command = cc\nbuild pkg/mod.cpython-311.so: link obj.o\nbuild all: phony pkg/mod.cpython-311.so\n"
    )
    snapshot = read_inputs(BuildInputs(tmp_path))
    report = analyze(snapshot)
    output = tmp_path / "report"
    (output / "docs/extensions").mkdir(parents=True)
    (output / "docs/deps.svg").write_text("stale")
    (output / "docs/extensions/pkg_mod.svg").write_text("stale")

    def missing(name):
        if policy is False:
            pytest.fail("Disabled graphs must not probe dot")
        return None

    monkeypatch.setattr("shutil.which", missing)
    if policy is True:
        with pytest.raises(RuntimeError, match="Graphviz"):
            render(snapshot, report, output, include_graph=policy, build=False)
    else:
        render(snapshot, report, output, include_graph=policy, build=False)
        assert not (output / "docs/deps.svg").exists()
        assert not list((output / "docs/extensions").glob("*.svg"))
        assert (
            report.graph_note is not None
            if policy is None
            else report.graph_note is None
        )
