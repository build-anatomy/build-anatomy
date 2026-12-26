"""Tests for the vendored Ninja log converter and trace export."""

import json
from pathlib import Path

import pytest

from ninja_buildalyzer.tracing import generate_trace_json


@pytest.mark.parametrize("version", [5, 6, 7])
def test_log_versions(tmp_path: Path, version: int) -> None:
    """Keep the first record and group outputs from the same command."""
    log_path = tmp_path / ".ninja_log"
    log_path.write_text(
        f"# ninja log v{version}\n"
        "0\t100\t0\tgenerated.c\t1234567890abcdef\n"
        "0\t100\t0\tgenerated.h\t1234567890abcdef\n"
        "100\t300\t0\tcompiled.o\tfedcba0987654321\n"
    )

    trace_path = generate_trace_json(log_path, tmp_path)
    events = sorted(json.loads(trace_path.read_text()), key=lambda e: e["ts"])

    assert len(events) == 2
    assert events[0]["name"] == "generated.c, generated.h"
    assert events[0]["ts"] == 0
    assert events[0]["dur"] == 100_000
    assert events[1]["name"] == "compiled.o"
    assert events[1]["ts"] == 100_000
    assert events[1]["dur"] == 200_000
    assert events[0]["tid"] == events[1]["tid"]
