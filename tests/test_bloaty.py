"""Adapter checks use captured CSV and controlled subprocesses, not Bloaty."""

from pathlib import Path
import sys

import pytest

from build_anatomy.analyzers.bloaty import (
    Config,
    Runner,
    ToolError,
    parse_csv,
    run_bounded,
    validate_config,
)

FIXTURE = Path(__file__).parent / "fixtures/bloaty"


def test_captured_csv():
    sections = parse_csv((FIXTURE / "sections.csv").read_text(), "sections")
    assert any(r.label == ".text" and r.file_bytes > 0 for r in sections)
    assert any(
        r.label == ".bss" and r.vm_bytes > 0 and r.file_bytes == 0 for r in sections
    )
    symbols = parse_csv((FIXTURE / "symbols.csv").read_text(), "symbols")
    assert any(r.label == "long combine<int, long>(int, long)" for r in symbols)
    assert any(r.kind == "other" for r in symbols)
    stripped = parse_csv((FIXTURE / "stripped-symbols.csv").read_text(), "symbols")
    assert all(r.kind != "symbol" for r in stripped)


def test_duplicate_labels_and_zero():
    rows = parse_csv("sections,filesize,vmsize\nx,0,9\nx,4,0\ny,0,0\n", "sections")
    assert [(r.label, r.file_bytes, r.vm_bytes) for r in rows] == [
        ("x", 4, 9),
        ("y", 0, 0),
    ]


@pytest.mark.parametrize(
    "text",
    [
        "",
        "sections,filesize\nx,1",
        "sections,filesize,vmsize\nx,-1,0",
        "sections,filesize,vmsize\nx,1k,0",
        "sections,filesize,vmsize",
        'sections,filesize,vmsize\n"broken,1,2',
    ],
)
def test_invalid_csv(text):
    with pytest.raises(ToolError):
        parse_csv(text, "sections")


@pytest.mark.parametrize(
    "code,timeout,limit,reason",
    [
        ("import time; time.sleep(10)", 0.05, 1000, "timeout"),
        ("raise SystemExit(4)", 5, 1000, "nonzero_exit"),
        ("import sys; sys.stderr.write('x'*100000)", 5, 100, "output_limit"),
    ],
)
def test_subprocess_limits(code, timeout, limit, reason):
    with pytest.raises(ToolError, match=reason):
        run_bounded([sys.executable, "-c", code], timeout, max_output=limit)


def test_missing_tool_and_config(monkeypatch):
    monkeypatch.setenv("PATH", "")
    with pytest.raises(ValueError, match="not on PATH"):
        Runner(Config())
    for values in ({"unknown": 1}, {"max_candidates": 0}, {"timeout_seconds": True}):
        with pytest.raises(ValueError):
            validate_config(values)
