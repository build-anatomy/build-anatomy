"""Optional evidence stays portable without changing build observation identity."""

from copy import deepcopy
from dataclasses import asdict
import json

import pytest

from build_anatomy.analyzers.bloaty import Config, SECTION_KEY, COMPILEUNIT_KEY
from build_anatomy.analyzers.evidence import (
    make_wheel_evidence,
    load_wheel_evidence,
    validate_wheel_evidence,
)
from build_anatomy.storage import validate_document
from build_anatomy.storage.archive import observation_digest, save, load
from build_anatomy.wheel_snapshot import load_wheel, encode_snapshot, decode_snapshot
from tests.test_archive import fixture
from tests.test_wheel_standalone import make_wheel


def extension(size=7):
    return {
        SECTION_KEY: {
            "producer": "test",
            "data": dict(
                status="ok",
                reason=None,
                tool=dict(name="bloaty", version="1.1", sha256="1" * 64),
                options=dict(source="sections", limit=0, sort="file", demangle="full"),
                input_sha256="2" * 64,
                input_file_bytes=size,
                elf={"class": 64, "machine": 183},
                rows=[
                    dict(label=".text", file_bytes=size, vm_bytes=size, kind="section"),
                    dict(label=".bss", file_bytes=0, vm_bytes=8192, kind="section"),
                ],
            ),
        }
    }


def test_archive_enrichment_preserves_identity(tmp_path, monkeypatch):
    run = fixture(tmp_path / "build").run
    before_id, before_digest = run.id, observation_digest(run)
    original = save(run, tmp_path / "original")
    run.artifacts[0].extensions = extension(run.artifacts[0].file_bytes)
    units = deepcopy(run.artifacts[0].extensions[SECTION_KEY])
    units["data"]["options"].update(source="compileunits", limit=20, sort="vm")
    for row in units["data"]["rows"]:
        row.update(kind="compileunit", label="source/" + row["label"] + ".cc")
    run.artifacts[0].extensions[COMPILEUNIT_KEY] = units
    enriched = save(run, tmp_path / "enriched")
    assert run.id == before_id and observation_digest(run) == before_digest
    monkeypatch.setenv("PATH", "")
    restored = load(enriched)
    assert restored.artifacts[0].extensions == run.artifacts[0].extensions
    assert (
        original.joinpath("artifacts.jsonl.gz").read_bytes()
        != enriched.joinpath("artifacts.jsonl.gz").read_bytes()
    )
    # Existing opaque examples and unknown future versions remain valid.
    artifact = asdict(run.artifacts[0])
    artifact["extensions"] = {
        "bloaty.sections/1": {"producer": "old", "data": {"sections": []}},
        "build-anatomy.bloaty.sections/2": {"producer": "future", "data": {}},
    }
    validate_document("artifact", artifact)


def test_sidecar_roundtrip_and_rejection(tmp_path, monkeypatch):
    path = make_wheel(
        tmp_path / "pkg-1-py3-none-any.whl",
        {"pkg/a.so": b"library", "other/a.so": b"library"},
    )
    wheel = load_wheel(path)
    members = [
        dict(path=m.path, file_bytes=m.uncompressed_bytes, extensions=extension())
        for m in wheel.members
    ]
    document = make_wheel_evidence(wheel, members, Config(), 0)
    sidecar = tmp_path / "sidecar.json"
    sidecar.write_text(json.dumps(document))
    snapshot = encode_snapshot(wheel)
    path.unlink()
    monkeypatch.setenv("PATH", "")
    assert load_wheel_evidence(sidecar, decode_snapshot(snapshot)) == document
    for mutation in (
        "digest",
        "path",
        "duplicate",
        "size",
        "coverage",
        "rows",
        "status",
        "negative",
        "omit",
    ):
        bad = deepcopy(document)
        if mutation == "digest":
            bad["wheel"]["sha256"] = "0" * 64
        elif mutation == "path":
            bad["members"][0]["path"] = "unknown.so"
        elif mutation == "duplicate":
            bad["members"].append(bad["members"][0])
        elif mutation == "size":
            bad["members"][0]["file_bytes"] += 1
        elif mutation == "coverage":
            bad["coverage"]["analyzed_files"] = 0
        elif mutation == "rows":
            bad["members"][0]["extensions"][SECTION_KEY]["data"]["rows"][0][
                "file_bytes"
            ] += 1
        elif mutation == "status":
            bad["members"][0]["extensions"][SECTION_KEY]["data"]["status"] = "failed"
        elif mutation == "negative":
            bad["members"][0]["extensions"][SECTION_KEY]["data"]["rows"][0][
                "vm_bytes"
            ] = -1
        elif mutation == "omit":
            bad["members"] = []
            bad["coverage"] = {key: 0 for key in bad["coverage"]}
        with pytest.raises(ValueError):
            validate_wheel_evidence(bad, wheel)
