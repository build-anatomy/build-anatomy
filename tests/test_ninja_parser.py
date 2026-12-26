"""Tests for the ninja parser module."""

from pathlib import Path

import pytest

from ninja_buildalyzer.ninja_parser import (
    NinjaBuildFile,
    parse_ninja_file,
    _parse_build_line,
    _split_ninja_list,
    _iter_logical_lines,
)


@pytest.fixture
def sample_ninja_file(tmp_path: Path) -> Path:
    """Create a sample build.ninja file."""
    content = """# This is a build file
ninja_required_version = 1.8.2

rule cc
  command = gcc -c $in -o $out
  description = Compiling $out

rule link
  command = gcc $in -o $out
  description = Linking $out

build obj/foo.o: cc src/foo.c
build obj/bar.o: cc src/bar.c | header.h
build obj/baz.o: cc src/baz.c || generated.h
build obj/qux.o: cc src/qux.c | header.h || generated.h

build app: link obj/foo.o obj/bar.o obj/baz.o obj/qux.o
"""
    ninja_file = tmp_path / "build.ninja"
    ninja_file.write_text(content)
    return ninja_file


@pytest.fixture
def complex_ninja_file(tmp_path: Path) -> Path:
    """Create a more complex build.ninja file with multiple outputs."""
    content = """# Complex build file

rule gen
  command = generator $in $out

rule cc
  command = gcc -c $in -o $out

build gen1.c gen1.h: gen input.def
build obj/gen1.o: cc gen1.c | gen1.h
build obj/main.o: cc src/main.c | gen1.h

build app: link obj/gen1.o obj/main.o
"""
    ninja_file = tmp_path / "build.ninja"
    ninja_file.write_text(content)
    return ninja_file


class TestParseBuildLine:
    """Tests for _parse_build_line function."""

    def test_simple_build(self) -> None:
        """Test parsing a simple build statement."""
        stmt = _parse_build_line("build output.o: cc input.c")

        assert stmt is not None
        assert stmt.outputs == ["output.o"]
        assert stmt.rule == "cc"
        assert stmt.inputs == ["input.c"]
        assert stmt.implicit_deps == []
        assert stmt.order_only_deps == []

    def test_multiple_inputs(self) -> None:
        """Test parsing build with multiple inputs."""
        stmt = _parse_build_line("build app: link foo.o bar.o baz.o")

        assert stmt is not None
        assert stmt.outputs == ["app"]
        assert stmt.rule == "link"
        assert stmt.inputs == ["foo.o", "bar.o", "baz.o"]

    def test_implicit_dependencies(self) -> None:
        """Test parsing build with implicit dependencies."""
        stmt = _parse_build_line("build output.o: cc input.c | header.h common.h")

        assert stmt is not None
        assert stmt.inputs == ["input.c"]
        assert stmt.implicit_deps == ["header.h", "common.h"]
        assert stmt.order_only_deps == []

    def test_order_only_dependencies(self) -> None:
        """Test parsing build with order-only dependencies."""
        stmt = _parse_build_line("build output.o: cc input.c || generated.h")

        assert stmt is not None
        assert stmt.inputs == ["input.c"]
        assert stmt.implicit_deps == []
        assert stmt.order_only_deps == ["generated.h"]

    def test_all_dependency_types(self) -> None:
        """Test parsing build with all dependency types."""
        stmt = _parse_build_line("build output.o: cc input.c | header.h || generated.h")

        assert stmt is not None
        assert stmt.inputs == ["input.c"]
        assert stmt.implicit_deps == ["header.h"]
        assert stmt.order_only_deps == ["generated.h"]

    def test_multiple_outputs(self) -> None:
        """Test parsing build with multiple outputs."""
        stmt = _parse_build_line("build out1.c out1.h: gen input.def")

        assert stmt is not None
        assert stmt.outputs == ["out1.c", "out1.h"]
        assert stmt.rule == "gen"
        assert stmt.inputs == ["input.def"]

    def test_no_inputs(self) -> None:
        """Test parsing build with no inputs (phony target)."""
        stmt = _parse_build_line("build PHONY: phony")

        assert stmt is not None
        assert stmt.outputs == ["PHONY"]
        assert stmt.rule == "phony"
        assert stmt.inputs == []


class TestSplitNinjaList:
    """Tests for _split_ninja_list function."""

    def test_empty_string(self) -> None:
        """Test splitting empty string."""
        assert _split_ninja_list("") == []

    def test_single_item(self) -> None:
        """Test splitting single item."""
        assert _split_ninja_list("foo.c") == ["foo.c"]

    def test_multiple_items(self) -> None:
        """Test splitting multiple items."""
        assert _split_ninja_list("foo.c bar.c baz.c") == ["foo.c", "bar.c", "baz.c"]


class TestParseNinjaFile:
    """Tests for parse_ninja_file function."""

    def test_parse_rules(self, sample_ninja_file: Path) -> None:
        """Test that rules are parsed correctly."""
        result = parse_ninja_file(sample_ninja_file)

        assert "cc" in result.rules
        assert "link" in result.rules
        assert "command" in result.rules["cc"]
        assert "gcc -c $in -o $out" in result.rules["cc"]["command"]

    def test_parse_variables(self, sample_ninja_file: Path) -> None:
        """Test that global variables are parsed."""
        result = parse_ninja_file(sample_ninja_file)

        assert "ninja_required_version" in result.variables
        assert result.variables["ninja_required_version"] == "1.8.2"

    def test_parse_build_statements(self, sample_ninja_file: Path) -> None:
        """Test that build statements are parsed."""
        result = parse_ninja_file(sample_ninja_file)

        assert len(result.build_statements) == 5

        # Find the app build statement
        app_stmt = next(
            (s for s in result.build_statements if "app" in s.outputs), None
        )
        assert app_stmt is not None
        assert app_stmt.rule == "link"
        assert len(app_stmt.inputs) == 4

    def test_implicit_deps_parsed(self, sample_ninja_file: Path) -> None:
        """Test that implicit dependencies are parsed."""
        result = parse_ninja_file(sample_ninja_file)

        bar_stmt = next(
            (s for s in result.build_statements if "obj/bar.o" in s.outputs), None
        )
        assert bar_stmt is not None
        assert "header.h" in bar_stmt.implicit_deps

    def test_order_only_deps_parsed(self, sample_ninja_file: Path) -> None:
        """Test that order-only dependencies are parsed."""
        result = parse_ninja_file(sample_ninja_file)

        baz_stmt = next(
            (s for s in result.build_statements if "obj/baz.o" in s.outputs), None
        )
        assert baz_stmt is not None
        assert "generated.h" in baz_stmt.order_only_deps


class TestNinjaBuildFile:
    """Tests for NinjaBuildFile methods."""

    def test_get_dependencies(self, sample_ninja_file: Path) -> None:
        """Test getting direct dependencies."""
        result = parse_ninja_file(sample_ninja_file)

        deps = result.get_dependencies("obj/qux.o")
        assert "src/qux.c" in deps
        assert "header.h" in deps
        assert "generated.h" in deps

    def test_get_dependencies_nonexistent(self, sample_ninja_file: Path) -> None:
        """Test getting dependencies for nonexistent target."""
        result = parse_ninja_file(sample_ninja_file)

        deps = result.get_dependencies("nonexistent")
        assert deps == set()

    def test_get_all_dependencies(self, sample_ninja_file: Path) -> None:
        """Test getting transitive dependencies."""
        result = parse_ninja_file(sample_ninja_file)

        deps = result.get_all_dependencies("app")
        assert "obj/foo.o" in deps
        assert "obj/bar.o" in deps
        assert "src/foo.c" in deps
        assert "src/bar.c" in deps

    def test_get_dependents(self, sample_ninja_file: Path) -> None:
        """Test getting targets that depend on a target."""
        result = parse_ninja_file(sample_ninja_file)

        dependents = result.get_dependents("obj/foo.o")
        assert "app" in dependents

    def test_build_dependency_graph(self, sample_ninja_file: Path) -> None:
        """Test building complete dependency graph."""
        result = parse_ninja_file(sample_ninja_file)

        graph = result.build_dependency_graph()

        assert "app" in graph
        assert "obj/foo.o" in graph["app"]
        assert "obj/bar.o" in graph["app"]

        assert "obj/foo.o" in graph
        assert "src/foo.c" in graph["obj/foo.o"]

    def test_multiple_outputs(self, complex_ninja_file: Path) -> None:
        """Test handling of multiple outputs from single build."""
        result = parse_ninja_file(complex_ninja_file)

        # Both outputs should be in the graph
        graph = result.build_dependency_graph()
        assert "gen1.c" in graph
        assert "gen1.h" in graph

        # Both should have the same dependencies
        assert graph["gen1.c"] == graph["gen1.h"]
        assert "input.def" in graph["gen1.c"]


def test_escaped_paths_and_implicit_outputs() -> None:
    stmt = _parse_build_line(
        "build dir/foo$ bar.o C$:/out$$.o | generated.h: cc "
        "src/foo$ bar.c | dep$ file.h || stamp |@ check"
    )
    assert stmt.outputs == ["dir/foo bar.o", "C:/out$.o", "generated.h"]
    assert stmt.implicit_outputs == ["generated.h"]
    assert stmt.inputs == ["src/foo bar.c"]
    assert stmt.implicit_deps == ["dep file.h"]
    assert stmt.order_only_deps == ["stamp"]
    assert stmt.validations == ["check"]
    build = NinjaBuildFile(build_statements=[stmt])
    assert "check" not in build.get_dependencies("generated.h")
    assert "|" not in build.build_dependency_graph()


def test_variable_expansion_preserves_path_boundaries(tmp_path: Path) -> None:
    path = tmp_path / "build.ninja"
    path.write_text(
        "dir = source dir\nname = foo\nwith.dot = ${dir}/foo.c\n"
        "literal = $$name\n"
        "build $name.o: cc ${with.dot} $literal\n"
        "build $name.o: cc $dir/bar.c\n  name = local\n"
    )
    result = parse_ninja_file(path)
    assert result.build_statements[0].inputs == ["source dir/foo.c", "$name"]
    assert result.build_statements[0].outputs == ["foo.o"]
    assert result.build_statements[1].outputs == ["local.o"]
    assert result.build_statements[1].inputs == ["source dir/bar.c"]


def test_include_and_subninja_scopes(tmp_path: Path) -> None:
    (tmp_path / "sub").mkdir()
    path = tmp_path / "build.ninja"
    path.write_text(
        "name = parent\ninclude shared.ninja\n"
        "subninja sub/child.ninja\nbuild $name.o: cc $name.c\n"
    )
    (tmp_path / "shared.ninja").write_text("name = shared\n")
    (tmp_path / "sub/child.ninja").write_text(
        "name = child\ninclude child-shared.ninja\nbuild $name.o: cc $name.c\n"
    )
    # Includes are relative to the build directory, not sub/.
    (tmp_path / "child-shared.ninja").write_text("name = local\n")
    result = parse_ninja_file(path)
    assert [s.outputs for s in result.build_statements] == [["local.o"], ["shared.o"]]
    assert result.variables["name"] == "shared"


def test_edge_bindings_use_enclosing_scope(tmp_path: Path) -> None:
    path = tmp_path / "build.ninja"
    path.write_text("x = outer\nbuild $x.o: cc $y.c\n  x = local\n  y = $x\n")
    stmt = parse_ninja_file(path).build_statements[0]
    assert stmt.outputs == ["local.o"]
    assert stmt.inputs == ["outer.c"]


def test_continuations_and_literal_dollars() -> None:
    assert list(_iter_logical_lines("build out: cc $\n  a.c $\n  b.c\n")) == [
        "build out: cc a.c b.c"
    ]
    assert list(_iter_logical_lines("name = foo$$\nother = bar\n")) == [
        "name = foo$$",
        "other = bar",
    ]
    assert _split_ninja_list("a$ b.c c$:d.c foo$$.c") == ["a b.c", "c:d.c", "foo$.c"]


def test_dyndep_extends_existing_edges(tmp_path: Path) -> None:
    path = tmp_path / "build.ninja"
    path.write_text(
        "build foo.o: fortran foo.f90 || deps.dd\n  dyndep = deps.dd\n"
        "build bar.o: fortran bar.f90 || deps.dd\n  dyndep = deps.dd\n"
    )
    (tmp_path / "deps.dd").write_text(
        "ninja_dyndep_version = 1\n"
        "build foo.o | foo.mod: dyndep\n"
        "build bar.o: dyndep | foo.mod\n"
    )
    result = parse_ninja_file(path)
    assert len(result.build_statements) == 2
    assert result.build_statements[0].outputs == ["foo.o", "foo.mod"]
    assert "foo.f90" in result.get_all_dependencies("bar.o")


def test_scoped_lazy_rule_dyndep(tmp_path: Path) -> None:
    path = tmp_path / "build.ninja"
    path.write_text(
        "rule cc\n  command = cc\n  dyndep = $out.$suffix\n"
        "build foo.o: cc foo.c\nsubninja sub.ninja\nsuffix = dd\n"
    )
    (tmp_path / "sub.ninja").write_text(
        "rule cc\n  command = other\n  dyndep = child.dd\nbuild child.o: cc child.c\n"
    )
    (tmp_path / "foo.o.dd").write_text("build foo.o: dyndep | root.h\n")
    (tmp_path / "child.dd").write_text("build child.o: dyndep | child.h\n")
    result = parse_ninja_file(path)
    assert "root.h" in result.get_dependencies("foo.o")
    assert "child.h" in result.get_dependencies("child.o")


def test_missing_dyndep_warns(tmp_path: Path) -> None:
    path = tmp_path / "build.ninja"
    path.write_text("build foo.o: cc foo.c\n  dyndep = missing.dd\n")
    with pytest.warns(UserWarning, match="Missing Ninja dyndep file"):
        parse_ninja_file(path)


def test_recursive_include_rejected(tmp_path: Path) -> None:
    path = tmp_path / "build.ninja"
    path.write_text("include build.ninja\n")
    with pytest.raises(ValueError, match="Recursive Ninja include"):
        parse_ninja_file(path)
