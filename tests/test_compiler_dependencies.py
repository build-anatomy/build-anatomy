"""Compiler dependency snapshots and their effect on the scheduling model."""

import json
import shutil
import subprocess
import sys
from types import SimpleNamespace

import pytest

from ninja_buildalyzer.compiler_dependencies import (
    SNAPSHOT,
    capture_dependencies,
    dependency_coverage,
    load_dependencies,
    parse_deps,
)
from ninja_buildalyzer.ninja_parser import parse_ninja_file
from ninja_buildalyzer.parallelism import analyze_parallelism
from ninja_buildalyzer.parallelism_page import render_parallelism
from ninja_buildalyzer.report import BuildReport
from tests.test_parallelism import log


MANIFEST = """rule cc
  command = cc -c $in -o $out
  deps = gcc
  depfile = $out.d
build generated.h: gen
build obj.o: cc source.c
build independent: other
build app: link obj.o
"""


def manifest(tmp_path, text=MANIFEST):
    (tmp_path / "build.ninja").write_text(text)
    (tmp_path / ".ninja_log").write_text("# ninja log v5\n")
    return parse_ninja_file(tmp_path / "build.ninja")


def record(
    output="obj.o", inputs=("generated.h", "/usr/include/stdlib.h"), status="VALID"
):
    return (
        f"{output}: #deps {len(inputs)}, deps mtime 12345 ({status})\n"
        + "".join(f"    {path}\n" for path in inputs)
        + "\n"
    )


def fake_ninja(monkeypatch, text=None, error=""):
    calls = []

    def run(args, **kwargs):
        calls.append((args, kwargs))
        return SimpleNamespace(stdout=record() if text is None else text, stderr=error)

    monkeypatch.setattr("ninja_buildalyzer.compiler_dependencies.subprocess.run", run)
    monkeypatch.setenv("NINJA", "/some path/ninja")
    return calls


def test_generated_header_changes_critical_path_and_slack(tmp_path, monkeypatch):
    build = manifest(tmp_path)
    timings = log(
        ("generated.h", 0, 10),
        ("obj.o", 10, 40),
        ("independent", 0, 35),
        ("app", 40, 45),
    )
    before = analyze_parallelism(timings, build)
    assert before["model"]["critical_path_s"] == 35
    calls = fake_ninja(monkeypatch)
    capture_dependencies(tmp_path, build)
    load_dependencies(tmp_path, build)
    after = analyze_parallelism(timings, build)
    assert after["model"]["critical_path_s"] == 45
    assert after["model"]["selected_path"] == [0, 1, 3]
    assert after["commands"][2]["slack_s"] == 10
    assert after["commands"][1]["start_gap_s"] == 0
    assert after["elapsed_s"] == before["elapsed_s"] == 45
    coverage = after["model"]["compiler_dependencies"]
    assert coverage["status"] == "complete"
    assert coverage["valid"] == coverage["expected"] == coverage["added_edges"] == 1
    assert not coverage["notes"]
    assert build.get_dependencies("obj.o") == {"source.c", "generated.h"}
    assert "generated.h" in build.get_all_dependencies("app")
    assert "/usr/include/stdlib.h" not in build.build_dependency_graph()["obj.o"]
    assert json.loads((tmp_path / SNAPSHOT).read_text())["records"]["obj.o"][
        "inputs"
    ] == ["generated.h", "/usr/include/stdlib.h"]
    assert calls[0][0] == ["/some path/ninja", "-f", "build.ninja", "-t", "deps"]
    assert calls[0][1]["cwd"] == tmp_path
    assert (
        "compiler-discovered dependencies are not included"
        not in render_parallelism(after)
    )


@pytest.mark.parametrize("status", ["STALE", "MISSING"])
def test_unusable_records_do_not_add_edges(tmp_path, monkeypatch, status):
    build = manifest(tmp_path)
    fake_ninja(monkeypatch, "" if status == "MISSING" else record(status=status))
    load_dependencies(tmp_path, build)
    assert build.get_dependencies("obj.o") == {"source.c"}
    coverage = dependency_coverage(build, {0, 1, 2, 3})
    assert coverage["status"] == "incomplete"
    assert coverage[status.lower()] == 1
    assert "incomplete" in " ".join(coverage["notes"])


def test_only_relevant_commands_count_toward_coverage(tmp_path, monkeypatch):
    build = manifest(tmp_path, MANIFEST + "build unused.o: cc unused.c\n")
    fake_ninja(monkeypatch)
    load_dependencies(tmp_path, build)
    result = analyze_parallelism(log(("generated.h", 0, 1), ("obj.o", 1, 3)), build)
    assert result["model"]["compiler_dependencies"]["status"] == "complete"
    assert result["model"]["compiler_dependencies"]["expected"] == 1


def test_unmeasured_prerequisite_still_needs_coverage(tmp_path, monkeypatch):
    build = manifest(tmp_path)
    fake_ninja(monkeypatch, "")
    load_dependencies(tmp_path, build)
    result = analyze_parallelism(log(("app", 0, 5)), build)
    assert result["model"]["compiler_dependencies"]["missing"] == 1


def test_edge_override_and_standalone_depfile_coverage(tmp_path, monkeypatch):
    build = manifest(
        tmp_path,
        MANIFEST
        + "build standalone.o: cc other.c\n  deps =\n  depfile = standalone.d\n",
    )
    fake_ninja(monkeypatch)
    load_dependencies(tmp_path, build)
    assert build.build_statements[1].depfile == "obj.o.d"
    assert build.build_statements[-1].deps == ""
    coverage = dependency_coverage(build, {1, 4})
    assert coverage["valid"] == 1
    assert coverage["depfile_only"] == 1
    assert "standalone depfiles" in coverage["notes"][0]


def test_parser_preserves_paths_spaces_colons_and_zero_dependencies():
    paths = (
        "folder with spaces/header.h",
        " leading.h",
        "trailing.h ",
        "C:/sdk/header.h",
        r"C:\sdk\header.h",
    )
    parsed = parse_deps(record("C:/obj space/file.o", paths) + record("empty", ()))
    assert parsed["C:/obj space/file.o"]["inputs"] == list(paths)
    assert parsed["empty"]["inputs"] == []


@pytest.mark.parametrize(
    "text",
    [
        "surprise\n",
        "a: deps not found\n",
        "a: #deps 1, deps mtime 1 (VALID)\n\n",
        record() + record(),
        "a: #deps 0, deps mtime 1 (NEW_FORMAT)\n",
    ],
)
def test_parser_rejects_bad_or_incomplete_dump(text):
    with pytest.raises(ValueError):
        parse_deps(text)


@pytest.mark.parametrize("failure", ["unavailable", "failed", "malformed", "warning"])
def test_collection_failure_becomes_coverage_warning(tmp_path, monkeypatch, failure):
    build = manifest(tmp_path)
    fake_ninja(
        monkeypatch,
        "unexpected" if failure == "malformed" else None,
        "recovering deps log" if failure == "warning" else "",
    )
    if failure in {"unavailable", "failed"}:

        def fail(*args, **kwargs):
            if failure == "unavailable":
                raise FileNotFoundError("no ninja")
            raise subprocess.CalledProcessError(1, args[0], stderr="bad manifest")

        monkeypatch.setattr(
            "ninja_buildalyzer.compiler_dependencies.subprocess.run", fail
        )
    load_dependencies(tmp_path, build)
    coverage = dependency_coverage(build, {1})
    assert coverage["status"] == "incomplete"
    assert coverage["notes"][1].startswith("Dependency collection:")
    assert not (tmp_path / SNAPSHOT).exists()


@pytest.mark.parametrize("changed", [".ninja_log", "rules.ninja", "dynamic.dd"])
def test_changed_log_include_or_dyndep_refreshes_snapshot(
    tmp_path, monkeypatch, changed
):
    (tmp_path / "rules.ninja").write_text("# included\n")
    (tmp_path / "dynamic.dd").write_text(
        "ninja_dyndep_version = 1\nbuild obj.o: dyndep\n"
    )
    build = manifest(
        tmp_path,
        MANIFEST.replace(
            "build obj.o: cc source.c",
            "build obj.o: cc source.c\n  dyndep = dynamic.dd",
        )
        + "include rules.ninja\n",
    )
    calls = fake_ninja(monkeypatch)
    capture_dependencies(tmp_path, build)
    load_dependencies(tmp_path, build)
    load_dependencies(tmp_path, build)
    assert len(calls) == 1
    with (tmp_path / changed).open("a") as stream:
        stream.write("# changed\n")
    build = parse_ninja_file(tmp_path / "build.ninja")
    load_dependencies(tmp_path, build)
    assert len(calls) == 2


def test_no_compiler_rules_do_not_require_ninja(tmp_path, monkeypatch):
    build = manifest(tmp_path, "build file: gen\n")
    calls = fake_ninja(monkeypatch)
    capture_dependencies(tmp_path, build)
    load_dependencies(tmp_path, build)
    assert calls == []
    assert dependency_coverage(build, {0})["status"] == "complete"


def test_obsolete_snapshot_is_not_used_when_ninja_is_unavailable(tmp_path, monkeypatch):
    build = manifest(tmp_path)
    fake_ninja(monkeypatch)
    capture_dependencies(tmp_path, build)
    load_dependencies(tmp_path, build)
    (tmp_path / ".ninja_log").write_text("# ninja log v5\n# another build\n")

    def fail(*args, **kwargs):
        raise FileNotFoundError("no ninja")

    monkeypatch.setattr("ninja_buildalyzer.compiler_dependencies.subprocess.run", fail)
    load_dependencies(tmp_path, build)
    assert build.get_dependencies("obj.o") == {"source.c"}
    assert dependency_coverage(build, {1})["missing"] == 1


@pytest.mark.parametrize(
    "corruption", ["invalid-json", "invalid-record", "future-schema"]
)
def test_unreadable_snapshot_is_refreshed(tmp_path, monkeypatch, corruption):
    build = manifest(tmp_path)
    calls = fake_ninja(monkeypatch)
    capture_dependencies(tmp_path, build)
    load_dependencies(tmp_path, build)
    path = tmp_path / SNAPSHOT
    saved = json.loads(path.read_text())
    if corruption == "invalid-record":
        saved["records"]["obj.o"]["inputs"] = None
    elif corruption == "future-schema":
        saved["schema_version"] = 999
    path.write_text("{" if corruption == "invalid-json" else json.dumps(saved))
    load_dependencies(tmp_path, build)
    assert len(calls) == 2
    assert dependency_coverage(build, {1})["status"] == "complete"


def test_ninja_snapshot_and_report_survive_object_cleanup(tmp_path, monkeypatch):
    ninja = shutil.which("ninja")
    if not ninja:
        pytest.skip("Ninja is required for the real dependency-database test")
    # A tiny compiler stand-in avoids requiring a C toolchain. Ninja itself
    # ingests/deletes the depfile and creates its real binary .ninja_deps log.
    helper = tmp_path / "compile.py"
    helper.write_text(
        "from pathlib import Path\nPath('obj.o').write_text('object')\nPath('obj.o.d').write_text('obj.o: generated.h\\n')\n"
    )
    (tmp_path / "generated.h").write_text("header")
    manifest(
        tmp_path,
        f'rule cc\n  command = "{sys.executable}" "{helper}"\n  deps = gcc\n  depfile = $out.d\nbuild obj.o: cc\n',
    )
    subprocess.run([ninja], cwd=tmp_path, check=True, capture_output=True)
    assert not (tmp_path / "obj.o.d").exists()
    snapshot = capture_dependencies(tmp_path, ninja=ninja)
    assert snapshot["records"]["obj.o"]["status"] == "VALID"
    assert snapshot["records"]["obj.o"]["inputs"] == ["generated.h"]
    original_log = (tmp_path / ".ninja_log").read_bytes()
    (tmp_path / "obj.o").unlink()
    (tmp_path / ".ninja_deps").unlink()
    calls = fake_ninja(monkeypatch)
    build = parse_ninja_file(tmp_path / "build.ninja")
    report = BuildReport.from_analysis(None, build, tmp_path)
    assert calls == []
    assert report.parallelism["model"]["compiler_dependencies"]["status"] == "complete"
    assert report.parallelism["model"]["compiler_dependencies"]["valid"] == 1
    assert (tmp_path / ".ninja_log").read_bytes() == original_log


def test_read_only_collection_does_not_create_snapshot(tmp_path, monkeypatch):
    build = manifest(tmp_path)
    fake_ninja(monkeypatch)
    before = {p.name: p.read_bytes() for p in tmp_path.iterdir()}
    load_dependencies(tmp_path, build)
    assert dependency_coverage(build, {1})['status'] == 'complete'
    assert before == {p.name: p.read_bytes() for p in tmp_path.iterdir()}
