"""Tests for the graph visualization module."""

from pathlib import Path

import pytest
from click.testing import CliRunner

from build_anatomy.cli import main
from build_anatomy.graph import (
    generate_dot,
    get_build_times_from_log,
    render_graph,
    _shorten_path,
    _get_node_label,
    _get_node_attrs,
)
from build_anatomy.ninja_parser import parse_ninja_file


@pytest.fixture
def sample_ninja_file(tmp_path: Path) -> Path:
    """Create a sample build.ninja file."""
    content = """# Sample build file

rule cc
  command = gcc -c $in -o $out

rule link
  command = gcc $in -o $out

build obj/foo.o: cc src/foo.c
build obj/bar.o: cc src/bar.c | header.h
build obj/baz.o: cc src/baz.c

build app: link obj/foo.o obj/bar.o obj/baz.o
"""
    ninja_file = tmp_path / "build.ninja"
    ninja_file.write_text(content)
    return ninja_file


@pytest.fixture
def sample_build_dir(tmp_path: Path) -> Path:
    """Create a sample build directory with both ninja files."""
    # Create build.ninja
    ninja_content = """
rule cc
  command = gcc -c $in -o $out

build obj/test.o: cc src/test.c
build app: link obj/test.o
"""
    (tmp_path / "build.ninja").write_text(ninja_content)

    # Create .ninja_log
    log_content = """# ninja log v5
0	1000	1234567890	obj/test.o	abc123
1000	1500	1234567890	app	def456
"""
    (tmp_path / ".ninja_log").write_text(log_content)

    return tmp_path


class TestGenerateDot:
    """Tests for generate_dot function."""

    def test_full_graph(self, sample_ninja_file: Path) -> None:
        """Test generating full dependency graph."""
        ninja_build = parse_ninja_file(sample_ninja_file)
        dot = generate_dot(ninja_build)

        source = dot.source
        # Should contain nodes for all targets
        assert "app" in source
        assert "obj/foo.o" in source
        assert "src/foo.c" in source

    def test_target_subgraph(self, sample_ninja_file: Path) -> None:
        """Test generating graph for specific target."""
        ninja_build = parse_ninja_file(sample_ninja_file)
        dot = generate_dot(ninja_build, target="obj/bar.o")

        source = dot.source
        # Should contain bar.o and its deps
        assert "obj/bar.o" in source
        assert "src/bar.c" in source
        assert "header.h" in source
        # Should NOT contain unrelated targets
        assert "obj/foo.o" not in source

    def test_max_depth(self, sample_ninja_file: Path) -> None:
        """Test max_depth limits dependency traversal."""
        ninja_build = parse_ninja_file(sample_ninja_file)
        dot = generate_dot(ninja_build, target="app", max_depth=1)

        source = dot.source
        # Should have app and its direct deps
        assert "app" in source
        assert "obj/foo.o" in source
        # Should NOT have transitive deps (depth > 1)
        assert "src/foo.c" not in source

    def test_with_build_times(self, sample_ninja_file: Path) -> None:
        """Test adding build time annotations."""
        ninja_build = parse_ninja_file(sample_ninja_file)
        build_times = {"obj/foo.o": 5.5, "app": 0.5}

        dot = generate_dot(ninja_build, build_times=build_times)

        source = dot.source
        # Should have time annotation
        assert "5.50s" in source

    def test_empty_graph(self, tmp_path: Path) -> None:
        """Test with empty build file."""
        ninja_file = tmp_path / "build.ninja"
        ninja_file.write_text("# Empty\n")

        ninja_build = parse_ninja_file(ninja_file)
        dot = generate_dot(ninja_build)

        # Should produce valid empty graph
        assert dot.source is not None


class TestShortenPath:
    """Tests for _shorten_path function."""

    def test_short_path_unchanged(self) -> None:
        """Test that short paths are not modified."""
        assert _shorten_path("foo.o") == "foo.o"
        assert _shorten_path("a/b/c") == "a/b/c"

    def test_long_path_shortened(self) -> None:
        """Test that long paths are shortened."""
        result = _shorten_path("a/b/c/d/e/f.o")
        assert result == ".../d/e/f.o"

    def test_custom_max_parts(self) -> None:
        """Test custom max_parts parameter."""
        result = _shorten_path("a/b/c/d/e.o", max_parts=2)
        assert result == ".../d/e.o"


class TestGetNodeLabel:
    """Tests for _get_node_label function."""

    def test_without_build_time(self) -> None:
        """Test label without build time."""
        label = _get_node_label("foo.o", None)
        assert label == "foo.o"

    def test_with_build_time(self) -> None:
        """Test label with build time."""
        label = _get_node_label("foo.o", {"foo.o": 2.5})
        assert "foo.o" in label
        assert "2.50s" in label

    def test_missing_build_time(self) -> None:
        """Test when target not in build_times dict."""
        label = _get_node_label("foo.o", {"bar.o": 1.0})
        assert label == "foo.o"
        assert "s)" not in label


class TestGetNodeAttrs:
    """Tests for _get_node_attrs function."""

    def test_no_build_times(self) -> None:
        """Test attributes without build times."""
        attrs = _get_node_attrs("foo.o", None)
        assert attrs == {}

    def test_slow_target(self) -> None:
        """Test attributes for slow target (>10s)."""
        attrs = _get_node_attrs("foo.o", {"foo.o": 15.0})
        assert attrs["fillcolor"] == "#ff6b6b"

    def test_medium_target(self) -> None:
        """Test attributes for medium target (5-10s)."""
        attrs = _get_node_attrs("foo.o", {"foo.o": 7.0})
        assert attrs["fillcolor"] == "#ffd93d"

    def test_fast_target(self) -> None:
        """Test attributes for fast target (1-5s)."""
        attrs = _get_node_attrs("foo.o", {"foo.o": 2.0})
        assert attrs["fillcolor"] == "#6bcb77"

    def test_very_fast_target(self) -> None:
        """Test attributes for very fast target (<1s)."""
        attrs = _get_node_attrs("foo.o", {"foo.o": 0.5})
        assert attrs == {}


class TestRenderGraph:
    """Tests for render_graph function."""

    def test_render_dot_format(self, sample_ninja_file: Path, tmp_path: Path) -> None:
        """Test rendering to DOT format."""
        ninja_build = parse_ninja_file(sample_ninja_file)
        dot = generate_dot(ninja_build)

        output = render_graph(dot, tmp_path / "output", format="dot")

        assert output.exists()
        assert output.suffix == ".dot"
        content = output.read_text()
        assert "digraph" in content

    def test_render_svg_format(self, sample_ninja_file: Path, tmp_path: Path) -> None:
        """Test rendering to SVG format."""
        ninja_build = parse_ninja_file(sample_ninja_file)
        dot = generate_dot(ninja_build)

        output = render_graph(dot, tmp_path / "output", format="svg")

        assert output.exists()
        assert output.suffix == ".svg"


class TestGetBuildTimesFromLog:
    """Tests for get_build_times_from_log function."""

    def test_extract_times(self) -> None:
        """Test extracting build times from analysis results."""
        log_analysis = {
            "slowest_targets": [
                {"name": "foo.o", "duration": 5.0},
                {"name": "bar.o", "duration": 3.0},
            ]
        }

        times = get_build_times_from_log(log_analysis)

        assert times["foo.o"] == 5.0
        assert times["bar.o"] == 3.0

    def test_empty_analysis(self) -> None:
        """Test with empty analysis results."""
        times = get_build_times_from_log({})
        assert times == {}


class TestGraphCommand:
    """Tests for the graph CLI command."""

    def test_graph_with_ninja_file(
        self, sample_ninja_file: Path, tmp_path: Path
    ) -> None:
        """Test graph command with direct ninja file."""
        runner = CliRunner()
        output_path = tmp_path / "test_output"

        result = runner.invoke(
            main,
            [
                "graph",
                str(sample_ninja_file),
                "-o",
                str(output_path),
                "-f",
                "dot",
            ],
        )

        assert result.exit_code == 0
        assert "Graph saved to:" in result.output

    def test_graph_with_build_dir(self, sample_build_dir: Path, tmp_path: Path) -> None:
        """Test graph command with --build-dir."""
        runner = CliRunner()
        output_path = tmp_path / "test_output"

        result = runner.invoke(
            main,
            [
                "graph",
                "-d",
                str(sample_build_dir),
                "-o",
                str(output_path),
                "-f",
                "dot",
            ],
        )

        assert result.exit_code == 0
        assert "Graph saved to:" in result.output

    def test_graph_with_target(self, sample_ninja_file: Path, tmp_path: Path) -> None:
        """Test graph command with --target option."""
        runner = CliRunner()
        output_path = tmp_path / "test_output"

        result = runner.invoke(
            main,
            [
                "graph",
                str(sample_ninja_file),
                "-t",
                "app",
                "-o",
                str(output_path),
                "-f",
                "dot",
            ],
        )

        assert result.exit_code == 0

    def test_graph_with_times(self, sample_build_dir: Path, tmp_path: Path) -> None:
        """Test graph command with --with-times option."""
        runner = CliRunner()
        output_path = tmp_path / "test_output"

        result = runner.invoke(
            main,
            [
                "graph",
                "-d",
                str(sample_build_dir),
                "--with-times",
                "-o",
                str(output_path),
                "-f",
                "dot",
            ],
        )

        assert result.exit_code == 0

    def test_graph_no_args_shows_error(self) -> None:
        """Test that graph without arguments shows error."""
        runner = CliRunner()
        result = runner.invoke(main, ["graph"])

        assert result.exit_code != 0
        assert "No build.ninja file found" in result.output


def test_cmake_aliases_are_not_graphviz_ports(tmp_path):
    ninja = tmp_path / "build.ninja"
    ninja.write_text(
        "build Catch2$:$:Catch2: phony libCatch2.a\nbuild app: link Catch2$:$:Catch2\n"
    )
    dot = generate_dot(parse_ninja_file(ninja))
    assert "Catch2::Catch2" in dot.source
    assert all(":" not in line for line in dot.source.splitlines() if " -> " in line)
    assert render_graph(dot, tmp_path / "aliases").is_file()
