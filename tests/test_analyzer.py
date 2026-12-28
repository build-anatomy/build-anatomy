"""Tests for the analyzer module."""

from pathlib import Path

import pytest

from build_anatomy.analyzer import (
    analyze_build_log,
    analyze_extension_modules,
    parse_ninja_log,
    _extract_module_name,
)
from build_anatomy.model import Action
from build_anatomy.ninja_parser import NinjaBuildFile, BuildStatement


@pytest.fixture
def sample_ninja_log(tmp_path: Path) -> Path:
    """Create a sample .ninja_log file for testing."""
    log_content = """# ninja log v5
0	500	1234567890	target2.o	def456
0	1000	1234567890	target1.o	abc123
500	2000	1234567890	target3.o	ghi789
"""
    log_file = tmp_path / ".ninja_log"
    log_file.write_text(log_content)
    return log_file


def test_parse_ninja_log(sample_ninja_log: Path) -> None:
    """Test that ninja log parsing works correctly."""
    actions = parse_ninja_log(sample_ninja_log)
    assert [a.outputs for a in actions] == [["target2.o"], ["target1.o"], ["target3.o"]]
    assert len({a.id for a in actions}) == 3
    assert actions[0].duration_ns == 500_000_000
    assert actions[0].resolution_ns == 1_000_000


def test_analyze_build_log(sample_ninja_log: Path) -> None:
    """Test build log analysis."""
    results = analyze_build_log(sample_ninja_log)

    assert results["total_targets"] == 3
    assert results["total_time"] == 2.0  # 2000ms - 0ms = 2000ms = 2s

    # target3.o should be slowest (1500ms)
    assert results["slowest_targets"][0]["name"] == "target3.o"
    assert results["slowest_targets"][0]["duration"] == 1.5


def test_analyze_empty_log(tmp_path: Path) -> None:
    """Test handling of empty log file."""
    log_file = tmp_path / ".ninja_log"
    log_file.write_text("# ninja log v5\n")

    results = analyze_build_log(log_file)

    assert results["total_targets"] == 0
    assert results["total_time"] == 0.0
    assert results["slowest_targets"] == []


def test_extract_module_name() -> None:
    """Test extracting module name from extension path."""
    # Linux .so extension
    path = "scipy/special/cython_special.cpython-312-x86_64-linux-gnu.so"
    assert _extract_module_name(path) == "scipy.special.cython_special"

    path = "mypackage/_core.cpython-311-x86_64-linux-gnu.so"
    assert _extract_module_name(path) == "mypackage._core"

    # Windows .pyd extension
    path = "scipy/special/cython_special.cpython-312-win_amd64.pyd"
    assert _extract_module_name(path) == "scipy.special.cython_special"

    # Windows path separators
    path = "scipy\\special\\cython_special.cpython-312-win_amd64.pyd"
    assert _extract_module_name(path) == "scipy.special.cython_special"


def test_analyze_extension_modules() -> None:
    """Test extension module analysis."""
    # Create a mock NinjaBuildFile
    ninja_build = NinjaBuildFile(
        build_statements=[
            # Extension module build
            BuildStatement(
                outputs=["pkg/ext.cpython-311-x86_64-linux-gnu.so"],
                rule="c_LINKER",
                inputs=["pkg/ext.cpython-311-x86_64-linux-gnu.so.p/ext.c.o"],
            ),
            # Object file build
            BuildStatement(
                outputs=["pkg/ext.cpython-311-x86_64-linux-gnu.so.p/ext.c.o"],
                rule="c_COMPILER",
                inputs=["pkg/ext.c"],
            ),
            # All target
            BuildStatement(
                outputs=["all"],
                rule="phony",
                inputs=["pkg/ext.cpython-311-x86_64-linux-gnu.so"],
            ),
        ]
    )

    actions = [
        Action(
            "link",
            outputs=["pkg/ext.cpython-311-x86_64-linux-gnu.so"],
            duration_ns=100_000_000,
        ),
        Action(
            "compile",
            outputs=["pkg/ext.cpython-311-x86_64-linux-gnu.so.p/ext.c.o"],
            duration_ns=500_000_000,
        ),
        Action("generate", outputs=["pkg/ext.c"], duration_ns=50_000_000),
    ]

    results = analyze_extension_modules(ninja_build, actions)

    assert len(results) == 1
    assert results[0]["name"] == "pkg.ext"
    assert results[0]["path"] == "pkg/ext.cpython-311-x86_64-linux-gnu.so"
    # Cumulative = 100 (link) + 500 (compile) + 50 (source gen) = 650ms = 0.65s
    assert results[0]["cumulative_time"] == 0.65
    assert results[0]["file_size_mb"] is None  # No build_dir provided


def test_analyze_extension_modules_windows() -> None:
    """Test extension module analysis with Windows .pyd files."""
    ninja_build = NinjaBuildFile(
        build_statements=[
            BuildStatement(
                outputs=["pkg/ext.cpython-311-win_amd64.pyd"],
                rule="c_LINKER",
                inputs=["pkg/ext.cpython-311-win_amd64.pyd.p/ext.c.obj"],
            ),
            BuildStatement(
                outputs=["pkg/ext.cpython-311-win_amd64.pyd.p/ext.c.obj"],
                rule="c_COMPILER",
                inputs=["pkg/ext.c"],
            ),
            BuildStatement(
                outputs=["all"],
                rule="phony",
                inputs=["pkg/ext.cpython-311-win_amd64.pyd"],
            ),
        ]
    )

    actions = [
        Action(
            "link",
            outputs=["pkg/ext.cpython-311-win_amd64.pyd"],
            duration_ns=100_000_000,
        ),
        Action(
            "compile",
            outputs=["pkg/ext.cpython-311-win_amd64.pyd.p/ext.c.obj"],
            duration_ns=500_000_000,
        ),
    ]

    results = analyze_extension_modules(ninja_build, actions)

    assert len(results) == 1
    assert results[0]["name"] == "pkg.ext"
    assert results[0]["path"] == "pkg/ext.cpython-311-win_amd64.pyd"
    assert results[0]["file_size_mb"] is None  # No build_dir provided


def test_analyze_extension_modules_empty() -> None:
    """Test extension module analysis with no extensions."""
    ninja_build = NinjaBuildFile(
        build_statements=[
            BuildStatement(
                outputs=["all"],
                rule="phony",
                inputs=["some_lib.a"],
            ),
        ]
    )

    actions = []

    results = analyze_extension_modules(ninja_build, actions)
    assert results == []


def test_multioutput_command_counted_once(tmp_path: Path) -> None:
    from build_anatomy.graph import get_build_times_from_log
    from build_anatomy.tracing import generate_trace_json
    import json

    log = tmp_path / ".ninja_log"
    ext = "pkg/ext.cpython-314-aarch64-linux-gnu.so"
    log.write_text(
        "# ninja log v7\n"
        "0\t100\t0\tgen.c\taaa\n"
        "0\t100\t0\tgen.h\taaa\n"
        f"100\t150\t0\t{ext}\tbbb\n"
    )
    build = NinjaBuildFile(
        build_statements=[
            BuildStatement(["gen.c", "gen.h"], "generator", ["input"]),
            BuildStatement([ext], "link", ["gen.c", "gen.h"]),
            BuildStatement(["all"], "phony", [ext]),
        ]
    )
    df = parse_ninja_log(log)
    result = analyze_extension_modules(build, df)
    assert result[0]["cumulative_time"] == 0.15
    summary = analyze_build_log(log)
    events = json.loads(generate_trace_json(log, tmp_path).read_text())
    assert summary["total_targets"] == len(events) == 2
    assert sum(t["duration"] for t in summary["slowest_targets"]) == pytest.approx(0.15)
    assert get_build_times_from_log(summary) == {"gen.c": 0.1, "gen.h": 0.1, ext: 0.05}


@pytest.mark.parametrize(
    "filename",
    [
        "ext.cp314-win_amd64.pyd",
        "ext.cp314t-win_arm64.pyd",
        "ext.abi3.so",
        "ext.pypy311-pp73-x86_64-linux-gnu.so",
        "ext.so",
        "ext.pyd",
    ],
)
def test_extension_filename_fallback(filename: str) -> None:

    path = f"pkg/{filename}"
    build = NinjaBuildFile(
        build_statements=[
            BuildStatement([path], "link", ["ext.o"]),
            BuildStatement(["modules"], "phony", [path]),
            BuildStatement(["all"], "phony", ["modules"]),
        ]
    )
    df = [Action("link", outputs=[path], duration_ns=10_000_000)]
    result = analyze_extension_modules(build, df)
    assert len(result) == 1
    assert result[0]["name"] == "pkg.ext"
    assert result[0]["path"] == path


def test_extension_metadata_excludes_native_libraries(tmp_path: Path) -> None:
    import json

    info = tmp_path / "meson-info"
    info.mkdir()
    targets = [
        {
            "type": "shared module",
            "installed": True,
            "filename": [str(tmp_path / "pkg/ext.so")],
        },
        {
            "type": "shared library",
            "installed": True,
            "filename": [str(tmp_path / "libnative.so")],
        },
        {
            "type": "shared module",
            "installed": False,
            "filename": [str(tmp_path / "test.so")],
        },
    ]
    (info / "intro-targets.json").write_text(json.dumps(targets))
    result = analyze_extension_modules(
        NinjaBuildFile(),
        [],
        tmp_path,
    )
    assert [ext["name"] for ext in result] == ["pkg.ext"]


def test_cumulative_work_keeps_repeated_outputs_and_excludes_child_scopes():
    from build_anatomy.model.actions import action_indexes, cumulative_work_ns

    actions = [
        Action("first", outputs=["a.o", "a.meta"], duration_ns=10),
        Action("second", outputs=["a.o"], duration_ns=20),
        Action("configured", outputs=["b.o"]),
        Action("reused", outputs=["c.o"], state="reused"),
        Action("zero", outputs=["empty.o"], duration_ns=0),
        Action("frontend", outputs=["a.o"], duration_ns=5, parent_id="first"),
    ]
    by_id, by_output = action_indexes(actions)
    assert cumulative_work_ns(by_id, by_output, ["a.o", "a.meta"]) == 30
    assert by_output["a.o"] == {"first", "second"}
    assert "zero" in by_id and "configured" not in by_id and "reused" not in by_id
