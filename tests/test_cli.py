"""Tests for the CLI module."""

from pathlib import Path

import pytest
from click.testing import CliRunner

from build_anatomy import __version__
from build_anatomy.cli import main, resolve_build_paths


@pytest.mark.parametrize("command", ["analyze", "graph"])
def test_directory_as_file_argument_is_usage_error(
    tmp_path: Path, command: str
) -> None:
    result = CliRunner().invoke(main, [command, str(tmp_path)])
    assert result.exit_code == 2
    assert "is a directory" in result.output


@pytest.fixture
def sample_build_dir(tmp_path: Path) -> Path:
    """Create a sample build directory with ninja files."""
    # Create .ninja_log
    log_content = """# ninja log v5
0	500	1234567890	target2.o	def456
0	1000	1234567890	target1.o	abc123
"""
    (tmp_path / ".ninja_log").write_text(log_content)

    # Create build.ninja
    ninja_content = """# Build file
build target1.o: cc source1.c
build target2.o: cc source2.c
"""
    (tmp_path / "build.ninja").write_text(ninja_content)

    return tmp_path


@pytest.fixture
def sample_ninja_log(tmp_path: Path) -> Path:
    """Create a standalone .ninja_log file."""
    log_content = """# ninja log v5
0	1000	1234567890	target1.o	abc123
"""
    log_file = tmp_path / "standalone.ninja_log"
    log_file.write_text(log_content)
    return log_file


class TestResolveBuildPaths:
    """Tests for resolve_build_paths function."""

    def test_with_log_file_only(self, sample_ninja_log: Path) -> None:
        """Test resolving with direct log file path."""
        ninja_log, build_ninja = resolve_build_paths(str(sample_ninja_log), None)

        assert ninja_log == sample_ninja_log
        assert build_ninja is None

    def test_with_build_dir(self, sample_build_dir: Path) -> None:
        """Test resolving from build directory."""
        ninja_log, build_ninja = resolve_build_paths(None, str(sample_build_dir))

        assert ninja_log == sample_build_dir / ".ninja_log"
        assert build_ninja == sample_build_dir / "build.ninja"

    def test_build_dir_overrides_log_file(
        self, sample_build_dir: Path, sample_ninja_log: Path
    ) -> None:
        """Test that build_dir's .ninja_log takes precedence."""
        ninja_log, build_ninja = resolve_build_paths(
            str(sample_ninja_log), str(sample_build_dir)
        )

        # build_dir's log should override the explicit log_file
        assert ninja_log == sample_build_dir / ".ninja_log"
        assert build_ninja == sample_build_dir / "build.ninja"

    def test_empty_build_dir_with_log_file(
        self, tmp_path: Path, sample_ninja_log: Path
    ) -> None:
        """Test build dir without ninja files falls back to log_file."""
        empty_dir = tmp_path / "empty"
        empty_dir.mkdir()

        ninja_log, build_ninja = resolve_build_paths(
            str(sample_ninja_log), str(empty_dir)
        )

        assert ninja_log == sample_ninja_log
        assert build_ninja is None

    def test_no_inputs_raises_error(self) -> None:
        """Test that no inputs raises UsageError."""
        import click

        with pytest.raises(click.UsageError, match="No ninja files found"):
            resolve_build_paths(None, None)

    def test_empty_build_dir_no_log_file_raises_error(self, tmp_path: Path) -> None:
        """Test that empty build dir without log file raises error."""
        import click

        empty_dir = tmp_path / "empty"
        empty_dir.mkdir()

        with pytest.raises(click.UsageError, match="No ninja files found"):
            resolve_build_paths(None, str(empty_dir))


class TestAnalyzeCommand:
    """Tests for the analyze CLI command."""

    def test_analyze_with_log_file(self, sample_ninja_log: Path) -> None:
        """Test analyze command with direct log file."""
        runner = CliRunner()
        result = runner.invoke(main, ["analyze", str(sample_ninja_log)])

        assert result.exit_code == 0
        assert "Build Analysis for:" in result.output
        assert "Total targets:" in result.output

    def test_analyze_with_build_dir(self, sample_build_dir: Path) -> None:
        """Test analyze command with --build-dir option."""
        runner = CliRunner()
        result = runner.invoke(main, ["analyze", "-d", str(sample_build_dir)])

        assert result.exit_code == 0
        assert "Build Analysis for:" in result.output
        assert ".ninja_log" in result.output

    def test_analyze_with_build_dir_long_option(self, sample_build_dir: Path) -> None:
        """Test analyze command with --build-dir long option."""
        runner = CliRunner()
        result = runner.invoke(main, ["analyze", "--build-dir", str(sample_build_dir)])

        assert result.exit_code == 0
        assert "Build Analysis for:" in result.output

    def test_analyze_no_args_shows_error(self) -> None:
        """Test that analyze without arguments shows usage error."""
        runner = CliRunner()
        result = runner.invoke(main, ["analyze"])

        assert result.exit_code != 0
        assert "No ninja files found" in result.output

    def test_analyze_top_option(self, sample_build_dir: Path) -> None:
        """Test analyze command with --top option."""
        runner = CliRunner()
        result = runner.invoke(
            main, ["analyze", "-d", str(sample_build_dir), "-n", "5"]
        )

        assert result.exit_code == 0
        assert "Top 5 slowest targets:" in result.output


class TestMainGroup:
    """Tests for the main CLI group."""

    def test_version_option(self) -> None:
        """Test --version option."""
        runner = CliRunner()
        result = runner.invoke(main, ["--version"])

        assert result.exit_code == 0
        assert f"version {__version__}\n" in result.output

    def test_help_option(self) -> None:
        """Test --help option."""
        runner = CliRunner()
        result = runner.invoke(main, ["--help"])

        assert result.exit_code == 0
        assert "Analyze build performance" in result.output


def test_report_passes_wheel_size(sample_build_dir: Path, monkeypatch) -> None:
    import zipfile

    wheel = sample_build_dir / "example.whl"
    with zipfile.ZipFile(wheel, "w") as archive:
        archive.writestr("example/__init__.py", "# wheel contents\n")
    reports = []

    def generate(report, output, **kwargs):
        reports.append(report)
        return output

    monkeypatch.setattr("build_anatomy.site_generator.generate_site", generate)
    result = CliRunner().invoke(
        main,
        [
            "report",
            str(sample_build_dir),
            "--no-graph",
            "--wheel",
            str(wheel),
            "--ninja-jobs",
            "8",
        ],
    )
    assert result.exit_code == 0, result.output
    assert reports[0].wheel_path == wheel
    assert reports[0].wheel_size_bytes == wheel.stat().st_size
    assert reports[0].parallelism["configured_jobs"] == 8


def test_help_and_version_do_not_import_analysis_stack():
    import subprocess
    import sys

    # Fail on the import itself; startup tests must not use timing thresholds.
    script = """
import sys
class Block:
    def find_spec(self, name, *args):
        if name.split('.')[0] in {'pandas', 'numpy', 'rich', 'graphviz', 'jsonschema', 'pyarrow', 'zensical'} or name in {'build_anatomy.analyzer', 'build_anatomy.pipeline', 'build_anatomy.site_generator'}:
            raise AssertionError('Unexpected eager import: ' + name)
sys.meta_path.insert(0, Block())
from build_anatomy.cli import main
main()
"""
    for args in (["--help"], ["--version"], ["report", "--help"], ["build", "--help"]):
        result = subprocess.run(
            [sys.executable, "-c", script, *args], capture_output=True, text=True
        )
        assert result.returncode == 0, result.stderr


def test_literal_brackets_and_click_color(tmp_path):
    path = tmp_path / "[green]literal[/green]"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("# ninja log v7\n0\t5\t0\tx.o\ta\n")
    from click.testing import CliRunner
    from build_anatomy.cli import main

    plain = CliRunner().invoke(main, ["analyze", str(path)])
    colored = CliRunner().invoke(main, ["analyze", str(path)], color=True)
    assert plain.exit_code == colored.exit_code == 0
    assert str(path) in plain.output and str(path) in colored.output
    assert "\x1b[" not in plain.output and "\x1b[" in colored.output
