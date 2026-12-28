"""Portable contract checks: schemas, codecs and source/environment semantics."""

from dataclasses import asdict

import pytest

from build_anatomy.model import BuildRun, Summary
from build_anatomy.model.context import from_metadata
from build_anatomy.storage import encode_run, decode_run, validate_document


def test_partial_context_round_trip():
    run = BuildRun()
    assert decode_run(encode_run(run)) == run
    assert run.measured_at is None and run.source.revision is None
    validate_document("summary", asdict(Summary(run.id)))


@pytest.mark.parametrize(
    "field,value",
    [
        ("format_version", 2),
        ("id", "not-uuid"),
        ("measured_at", "yesterday"),
        ("typo", True),
        ("status", "probably"),
    ],
)
def test_invalid_context(field, value):
    data = asdict(BuildRun())
    data[field] = value
    with pytest.raises(ValueError):
        decode_run(data)


def test_cross_machine_context_and_stable_attempt():
    metadata = dict(
        profile="cmake",
        status="success",
        source={"sha": "a" * 40},
        environment={"architecture": "x86_64", "system": "Linux"},
        output_machine={"cpu_family": "aarch64", "system": "Linux"},
    )
    first, second = from_metadata(metadata), from_metadata(metadata)
    assert first.id == second.id
    assert first.environment.build.architecture == "x86_64"
    assert first.environment.output.architecture == "aarch64"
    assert decode_run(encode_run(first)) == first


def test_execution_identity_and_unknown_work(tmp_path):
    from build_anatomy.analyzer import parse_ninja_log
    from build_anatomy.model.actions import collect_actions, action_totals
    from build_anatomy.model import Action

    log = tmp_path / ".ninja_log"
    log.write_text(
        "# ninja log v5\n0\t5\t0\ta.o\tx\n0\t5\t0\ta.rmeta\tx\n6\t9\t0\ta.o\tx\n"
    )
    actions, resources, _ = collect_actions(parse_ninja_log(log), {})
    assert len(actions) == 2
    assert len({a.id for a in actions}) == 2
    assert sorted(a.outputs for a in actions) == [["a.o"], ["a.o", "a.rmeta"]]
    assert action_totals(actions, resources)["action_work_ns"] == 8_000_000
    fresh = Action(id="reused", state="reused", outputs=["crate.rlib"])
    assert action_totals([fresh], [])["executor_elapsed_ns"] is None
    assert action_totals([fresh], [])["action_work_ns"] is None
    for action in [*actions, fresh]:
        validate_document("action", asdict(action))


def test_scopes_and_missing_resource_values():
    from build_anatomy.model import Action, ResourceObservation
    from build_anatomy.model.actions import action_totals

    parent = Action("compile", duration_ns=100, start_ns=0, end_ns=100, clock="one")
    child = Action("frontend", parent_id="compile", duration_ns=60)
    resources = [
        ResourceObservation(
            "r",
            action_id="compile",
            association="accepted",
            compiler_cpu_ns=0,
            peak_process_rss_bytes=1024,
        )
    ]
    totals = action_totals([parent, child], resources)
    assert totals["action_work_ns"] == 100
    assert totals["compiler_cpu_ns"] == 0
    assert totals["measured_actions"] == 1
    assert action_totals([parent], [])["compiler_cpu_ns"] is None
    assert (
        action_totals([Action("reused", state="reused")], [])["executor_elapsed_ns"]
        is None
    )


def test_source_resolution_date_is_not_measurement_time():
    from build_anatomy.model.context import from_metadata

    metadata = {"resolved_at": "2026-12-01T10:00:00+00:00"}
    assert from_metadata(metadata).measured_at is None
    metadata["started_ns"] = 1_000_000_000
    assert from_metadata(metadata).measured_at == "1970-01-01T00:00:01+00:00"
