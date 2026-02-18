"""Tests for the analyzer module."""

from pathlib import Path

import pytest

from ninja_buildalyzer.analyzer import analyze_build_log, parse_ninja_log


@pytest.fixture
def sample_ninja_log(tmp_path: Path) -> Path:
    """Create a sample .ninja_log file for testing."""
    log_content = """# ninja log v5
0	1000	1234567890	target1.o	abc123
0	500	1234567890	target2.o	def456
500	2000	1234567890	target3.o	ghi789
"""
    log_file = tmp_path / ".ninja_log"
    log_file.write_text(log_content)
    return log_file


def test_parse_ninja_log(sample_ninja_log: Path) -> None:
    """Test that ninja log parsing works correctly."""
    df = parse_ninja_log(sample_ninja_log)

    assert len(df) == 3
    assert "target1.o" in df["target"].values
    assert "target2.o" in df["target"].values
    assert "target3.o" in df["target"].values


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
