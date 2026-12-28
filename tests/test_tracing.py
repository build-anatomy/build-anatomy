"""Tests for the vendored Ninja log converter and trace export."""

import json
from pathlib import Path

import pytest

from build_anatomy.tracing import generate_trace_json
from build_anatomy.analyzer import analyze_build_log, parse_ninja_log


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


@pytest.mark.parametrize(
    "showall, expected_count, expected_time",
    [
        (False, 2, 0.2),
        (True, 3, 1.2),
    ],
)
def test_incremental_summary_matches_trace(
    tmp_path: Path,
    showall: bool,
    expected_count: int,
    expected_time: float,
) -> None:
    log = tmp_path / ".ninja_log"
    log.write_text(
        "# ninja log v7\n"
        "0\t1000\t0\ta.o\taaa\n"
        "0\t100\t0\ta.o\taaa\n"
        "100\t200\t0\tb.o\tbbb\n"
    )
    summary = analyze_build_log(log, showall=showall)
    events = json.loads(generate_trace_json(log, tmp_path, showall=showall).read_text())
    assert len(events) == summary["total_targets"] == expected_count
    assert summary["total_time"] == expected_time
    span = max(e["ts"] + e["dur"] for e in events) - min(e["ts"] for e in events)
    assert span / 1e6 == expected_time
    assert sorted(e["dur"] / 1e6 for e in events) == sorted(
        t["duration"] for t in summary["slowest_targets"]
    )
    assert all(
        a["ts"] + a["dur"] <= b["ts"]
        for a, b in zip(
            sorted(events, key=lambda e: e["ts"]),
            sorted(events, key=lambda e: e["ts"])[1:],
        )
    )


def test_same_command_at_different_times(tmp_path: Path) -> None:
    log = tmp_path / ".ninja_log"
    log.write_text("# ninja log v7\n0\t10\t0\ta\taaa\n10\t20\t0\tb\taaa\n")
    df = parse_ninja_log(log)
    assert len({a.id for a in df}) == 2
    assert len(json.loads(generate_trace_json(log, tmp_path).read_text())) == 2


def test_trace_resource_details_use_only_accepted_measurements():
    from build_anatomy.model import Action, ResourceObservation
    from build_anatomy.tracing import action_events

    action = Action("compile", outputs=["a.o"], start_ns=0, end_ns=1_000_000_000)
    record = ResourceObservation(
        "capture",
        action_id="compile",
        association="accepted",
        compiler_cpu_ns=500_000_000,
        peak_process_rss_bytes=2**20,
    )
    (event,) = action_events([action], [record])
    assert event["args"] == {"Compiler CPU (s)": 0.5, "Peak process RSS (MiB)": 1}
    record.association = "unmatched"
    assert action_events([action], [record])[0]["args"] == {}
