"""Portable replay cannot consult the original filesystem or execute builds."""

from dataclasses import asdict
import gzip
import hashlib
import json
from pathlib import Path
import shutil
import zipfile

import pytest
from click.testing import CliRunner

from build_anatomy.cli import main
from build_anatomy.model import BuildRun, Action
from build_anatomy.pipeline import (
    BuildInputs,
    read_inputs,
    analyze,
    comparison_values,
    read_run,
    render,
)
from build_anatomy.storage.archive import save, load, summarize


def fixture(root):
    root.mkdir()
    (root / "build.ninja").write_text(
        "build mod.o: cc mod.c\nbuild pkg/mod.cpython-313-aarch64-linux-gnu.so: link mod.o\n"
    )
    (root / ".ninja_log").write_text(
        "# ninja log v7\n0\t50\t0\tmod.o\tx\n50\t70\t0\tpkg/mod.cpython-313-aarch64-linux-gnu.so\ty\n"
    )
    (root / "mod.o").write_bytes(b"object")
    (root / "pkg").mkdir()
    (root / "pkg/mod.cpython-313-aarch64-linux-gnu.so").write_bytes(b"library")
    (root / "compile_commands.json").write_text(
        json.dumps(
            [
                dict(
                    directory=str(root),
                    file="mod.c",
                    output="mod.o",
                    arguments=["cc", "-O3", "-c", "mod.c", "-o", "mod.o"],
                )
            ]
        )
    )
    wheel = root / "sample.whl"
    with zipfile.ZipFile(wheel, "w") as archive:
        archive.writestr("pkg/mod.cpython-313-aarch64-linux-gnu.so", b"stripped")
    return read_inputs(BuildInputs(root, wheel=wheel, profile="meson-python"))


def test_relocation_without_evidence(tmp_path, monkeypatch):
    root = tmp_path / "original"
    snapshot = fixture(root)
    expected = analyze(snapshot)
    archive = save(snapshot.run, tmp_path / "archive")
    relocated = tmp_path / "relocated"
    archive.rename(relocated)
    shutil.rmtree(root)
    original_open = Path.open

    def no_original(path, *args, **kwargs):
        assert not path.is_relative_to(root), f"Replay opened original path: {path}"
        return original_open(path, *args, **kwargs)

    monkeypatch.setattr(Path, "open", no_original)
    replay = read_run(relocated)
    actual = analyze(replay)
    assert comparison_values(actual) == comparison_values(expected)
    assert actual.diagnostics == expected.diagnostics
    assert actual.header_exposure == expected.header_exposure
    assert actual.wheel_contents == expected.wheel_contents
    assert actual.largest_output == expected.largest_output
    assert replay.run.id == snapshot.run.id
    assert asdict(summarize(replay.run)) == asdict(summarize(snapshot.run))
    render(replay, actual, tmp_path / "report", include_graph=False, build=False)
    assert json.loads((tmp_path / "report/docs/trace.json").read_text())
    assert CliRunner().invoke(main, ["validate", str(relocated)]).exit_code == 0
    assert CliRunner().invoke(main, ["analyze", "--run", str(relocated)]).exit_code == 0


def rewrite_entry(root, name, data):
    path = root / (name + ".jsonl.gz")
    path.write_bytes(gzip.compress(data))
    doc = json.loads((root / "run.json").read_text())
    doc["inventory"][name]["sha256"] = hashlib.sha256(path.read_bytes()).hexdigest()
    (root / "run.json").write_text(json.dumps(doc))


@pytest.mark.parametrize(
    "kind,match",
    [
        ("digest", "checksum"),
        ("version", "Unsupported"),
        ("path", "inventory contract"),
        ("truncated", "truncated"),
        ("reference", "unknown parent"),
        ("count", "count mismatch"),
        ("summary", "aggregates"),
        ("duplicate", "duplicate ID"),
    ],
)
def test_invalid_archives(tmp_path, kind, match):
    run = BuildRun(actions=[Action("one")])
    root = save(run, tmp_path / "run")
    doc = json.loads((root / "run.json").read_text())
    if kind == "digest":
        (root / "actions.jsonl.gz").write_bytes(b"bad")
    elif kind == "version":
        doc["format_version"] = 999
    elif kind == "path":
        doc["inventory"]["actions"]["path"] = "../outside"
    elif kind == "count":
        doc["inventory"]["actions"]["count"] = 20
    elif kind == "summary":
        value = json.loads((root / "summary.json").read_text())
        value["run_id"] = "c4322b78-e040-48d3-938f-aed0a8259bcb"
        (root / "summary.json").write_text(json.dumps(value))
        doc["inventory"]["summary"]["sha256"] = hashlib.sha256(
            (root / "summary.json").read_bytes()
        ).hexdigest()
    if kind in {"version", "path", "count", "summary"}:
        (root / "run.json").write_text(json.dumps(doc))
    if kind == "truncated":
        rewrite_entry(root, "actions", b'{"id":')
    elif kind == "reference":
        record = asdict(Action("one", parent_id="missing"))
        rewrite_entry(root, "actions", json.dumps(record).encode() + b"\n")
    elif kind == "duplicate":
        record = json.dumps(asdict(Action("one"))).encode() + b"\n"
        rewrite_entry(root, "actions", record * 2)
        doc = json.loads((root / "run.json").read_text())
        doc["inventory"]["actions"]["count"] = 2
        (root / "run.json").write_text(json.dumps(doc))
    with pytest.raises(ValueError, match=match):
        load(root)


def test_partial_archive_and_atomic_failure(tmp_path):
    run = BuildRun()
    archive = save(run, tmp_path / "partial")
    summary = summarize(load(archive))
    assert summary.executor_elapsed_ns is None
    assert summary.compiler_cpu_ns is None
    assert not (archive / "evidence").exists()
    run.actions = [Action("broken", duration_ns=-1)]
    with pytest.raises(ValueError):
        save(run, tmp_path / "failed")
    assert not (tmp_path / "failed").exists()
    assert not list(tmp_path.glob(".run-*"))


def test_distinct_clocks_do_not_invent_elapsed_time(tmp_path):
    snapshot = fixture(tmp_path / "build")
    snapshot.run.actions[0].clock = "different-invocation"
    archive = save(snapshot.run, tmp_path / "run")
    report = analyze(read_run(archive))
    assert report.total_build_time is None
    assert comparison_values(report)["duration"] is None
    result = CliRunner().invoke(main, ["analyze", "--run", str(archive)])
    assert result.exit_code == 0, result.output
    assert "unavailable" in result.output


def test_unknown_configured_target_reference(tmp_path):
    from build_anatomy.model.artifacts import Target

    run = BuildRun(
        targets=[Target("one", "lib", "static library", [], dependencies=["missing"])]
    )
    with pytest.raises(ValueError, match="unknown configured target reference"):
        save(run, tmp_path / "invalid")
    assert not (tmp_path / "invalid").exists()
