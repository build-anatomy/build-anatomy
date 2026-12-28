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
