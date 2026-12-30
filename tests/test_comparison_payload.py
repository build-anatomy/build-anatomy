from copy import deepcopy
import json

import pytest

from build_anatomy.comparison_payload import (
    split_document,
    join_documents,
    write_public,
    read_public,
    check_manifest,
)


def document(count=1):
    return dict(
        metadata=dict(
            measurement_id="76c9829d-a886-430c-beb0-d63bb281f2dc",
            source=dict(sha="a" * 40),
            kind="package",
            run_id=23,
            environment=dict(architecture="aarch64"),
            flags=dict(
                optimization="3",
                debug=False,
                target_overrides={"/private/source.c": "-O2"},
            ),
            command=["cc", "/private/source.c"],
            token="secret",
        ),
        metrics=dict(
            duration=1.2,
            cpu_s=2.1,
            measured_targets=1,
            targets=[dict(name=f"mod-{i}.o", duration=0.1) for i in range(count)],
        ),
    )


def test_bounded_summary_and_allowlist():
    a, _ = split_document(document())
    b, details = split_document(document(1000))
    assert len(json.dumps(b)) - len(json.dumps(a)) < 30
    serialized = json.dumps([a, b, details])
    assert (
        "/private/" not in serialized
        and "secret" not in serialized
        and "command" not in serialized
    )
    assert a["compiler_cpu_ns"] == 2_100_000_000


@pytest.mark.parametrize("change", ["run", "revision", "digest", "version"])
def test_mismatched_comparison_pair(change):
    summary, details = split_document(document())
    details = deepcopy(details)
    if change == "run":
        details["run_id"] = "f7bc6c1b-cadc-41bd-beb1-f7a82332532b"
    elif change == "revision":
        details["revision"] = "b" * 40
    elif change == "digest":
        details["data"]["targets"][0]["duration"] = 999
    else:
        details["detail_version"] = 2
    with pytest.raises(ValueError):
        join_documents(summary, details)


def test_display_only_and_manifest_validation(tmp_path):
    (tmp_path / "index.html").write_text("retained old report")
    assert not check_manifest(tmp_path, {})
    original = document()
    write_public(tmp_path, original)
    assert read_public(tmp_path)["metrics"]["cpu_s"] == 2.1
    assert check_manifest(tmp_path, original["metadata"])
    with pytest.raises(ValueError, match="publication manifest"):
        check_manifest(tmp_path, dict(original["metadata"], run_id=24))
    (tmp_path / "comparison-details.json").unlink()
    with pytest.raises(ValueError, match="Incomplete"):
        check_manifest(tmp_path, original["metadata"])


def test_impact_evidence_roundtrip_and_private_arguments(tmp_path):
    from tests.test_impact import fixture_index

    value = document()
    value["metrics"]["impact_index"] = fixture_index(tmp_path)
    summary, details = split_document(value)
    restored = join_documents(summary, details)["metrics"]["impact_index"]
    assert restored == value["metrics"]["impact_index"]
    assert str(tmp_path) not in json.dumps(details)
    legacy = deepcopy(value)
    legacy["metrics"]["impact_index"] = {"schema_version": 1, "commands": []}
    assert (
        join_documents(*split_document(legacy))["metrics"]["impact_index"][
            "schema_version"
        ]
        == 1
    )
    value["metrics"]["impact_index"]["commands"][0]["settings"] = dict(
        arguments="raw flags", context="private"
    )
    with pytest.raises(ValueError):
        split_document(value)
