"""Diagnostics distinguish missing ordering from intentional build variants."""

import json
import zipfile

import pytest

from ninja_buildalyzer.diagnostics import (
    analyze_diagnostics,
    missing_generated_ordering,
    repeated_compilation,
    unexpected_installed_files,
)
from ninja_buildalyzer.diagnostics_page import render_diagnostics
from ninja_buildalyzer.ninja_parser import parse_ninja_file
from ninja_buildalyzer.report import BuildReport
from ninja_buildalyzer.site_generator import generate_docs_directory
from ninja_buildalyzer.wheel_size import analyze_wheel


def compdb(root, entries):
    records = []
    for source, output, flags in entries:
        records.append(
            {
                "directory": str(root),
                "file": source,
                "output": output,
                "arguments": [
                    "c++",
                    *flags,
                    "-MD",
                    "-MF",
                    output + ".d",
                    "-MQ" + output,
                    "-o",
                    output,
                    "-c",
                    source,
                ],
            }
        )
    (root / "compile_commands.json").write_text(json.dumps(records))
    return records


def build(root, text):
    (root / "build.ninja").write_text(text)
    return parse_ninja_file(root / "build.ninja")


def command(index, outputs, seconds):
    return {"id": index, "outputs": outputs, "duration_ms": seconds * 1000}


def test_repeated_settings_timing_and_consumers(tmp_path):
    ninja = build(
        tmp_path,
        "build one.o: cc source.cpp\nbuild two.o: cc source.cpp\nbuild three.o: cc source.cpp\nbuild mod.so: link one.o\nbuild lib.a: archive two.o\n",
    )
    compdb(
        tmp_path,
        [
            ("source.cpp", "one.o", ["-O3", "-fPIC"]),
            ("./source.cpp", "two.o", ["-O3", "-fPIC"]),
            ("source.cpp", "three.o", ["-O2", "-DOTHER"]),
        ],
    )
    result = repeated_compilation(
        tmp_path, ninja, [command(0, ["one.o"], 10), command(1, ["two.o"], 12)]
    )
    (finding,) = result["findings"]
    assert finding["source"] == "source.cpp"
    assert finding["configurations"] == 2
    assert finding["matching_groups"] == 1
    assert finding["work_s"] == 22
    assert finding["repeated_work_s"] == 10
    assert finding["measured_commands"] == 2
    outputs = {item["output"]: item for item in finding["outputs"]}
    assert outputs["one.o"]["consumers"] == ["mod.so"]
    assert outputs["two.o"]["consumers"] == ["lib.a"]
    assert outputs["three.o"]["duration_s"] is None


@pytest.mark.parametrize(
    "flags",
    [
        (["-Ifirst", "-Isecond"], ["-Isecond", "-Ifirst"]),
        (["-fPIC"], []),
        (["-DABI=1"], ["-DABI=2"]),
    ],
)
def test_semantic_flag_differences_are_preserved(tmp_path, flags):
    compdb(tmp_path, [("same.cpp", "a.o", flags[0]), ("same.cpp", "b.o", flags[1])])
    (finding,) = repeated_compilation(tmp_path, None, [])["findings"]
    assert finding["configurations"] == 2
    assert finding["matching_groups"] == 0
    assert finding["work_s"] is None


def test_duplicate_database_entries_and_multioutput_command_are_not_repeated_work(
    tmp_path,
):
    ninja = build(tmp_path, "build a.o | b.o: cc same.cpp\n")
    records = compdb(tmp_path, [("same.cpp", "a.o", []), ("same.cpp", "b.o", [])])
    (tmp_path / "compile_commands.json").write_text(json.dumps(records + records))
    assert not repeated_compilation(tmp_path, ninja, [command(0, ["a.o", "b.o"], 10)])[
        "findings"
    ]


def test_identical_basename_is_not_identical_source(tmp_path):
    compdb(tmp_path, [("one/util.cpp", "a.o", []), ("two/util.cpp", "b.o", [])])
    assert not repeated_compilation(tmp_path, None, [])["findings"]


def test_absolute_manifest_outputs_match_compilation_database(tmp_path):
    first, second = str(tmp_path / "a.o"), str(tmp_path / "b.o")
    ninja = build(
        tmp_path,
        f"build {first}: cc source.c\nbuild {second}: cc source.c\nbuild app: link {first} {second}\n",
    )
    compdb(tmp_path, [("source.c", "a.o", []), ("source.c", "b.o", [])])
    (finding,) = repeated_compilation(
        tmp_path, ninja, [command(0, [first], 1), command(1, [second], 2)]
    )["findings"]
    assert finding["work_s"] == 3
    assert finding["repeated_work_s"] == 1
    assert all(item["consumers"] == ["app"] for item in finding["outputs"])


def test_unknown_response_files_are_not_equivalent(tmp_path):
    compdb(
        tmp_path,
        [("same.cpp", "a.o", ["@flags.rsp"]), ("same.cpp", "b.o", ["@flags.rsp"])],
    )
    (finding,) = repeated_compilation(tmp_path, None, [])["findings"]
    assert finding["unknown_configurations"] == 2
    assert finding["matching_groups"] == 0


def test_shell_commands_and_output_inference(tmp_path):
    records = [
        {
            "directory": str(tmp_path),
            "file": "space source.c",
            "command": f"cc -O3 -o '{name}.o' -c 'space source.c'",
        }
        for name in ("one", "two")
    ]
    (tmp_path / "compile_commands.json").write_text(json.dumps(records))
    (finding,) = repeated_compilation(tmp_path, None, [])["findings"]
    assert finding["configurations"] == 1


def test_missing_and_invalid_compilation_database_are_not_clean_results(tmp_path):
    assert repeated_compilation(tmp_path, None, [])["status"] == "unavailable"
    (tmp_path / "compile_commands.json").write_text("{")
    assert repeated_compilation(tmp_path, None, [])["status"] == "unavailable"
    (tmp_path / "compile_commands.json").write_text('[{"file":"no-output.c"}]')
    assert repeated_compilation(tmp_path, None, [])["status"] == "partial"


def ordering_build(root, consumer="", extra=""):
    ninja = build(
        root,
        "rule cc\n  deps = gcc\nbuild generated.c | generated.h: generate\n"
        + f"build obj.o: cc source.c {consumer}\n"
        + extra,
    )
    ninja.compiler_deps = {"statuses": {"obj.o": "VALID"}, "error": None}
    ninja.build_statements[1].discovered_deps = ["generated.h"]
    return ninja


def test_discovered_edge_does_not_hide_missing_ordering(tmp_path):
    ninja = ordering_build(tmp_path)
    # The augmented graph used for critical-path modeling has the edge; the
    # diagnostic must check the graph as declared by the build author instead.
    assert "generated.h" in ninja.get_dependencies("obj.o")
    (finding,) = missing_generated_ordering(ninja)["findings"]
    assert finding == {
        "consumer": "obj.o",
        "input": "generated.h",
        "producer": "generated.c",
        "producer_rule": "generate",
    }


@pytest.mark.parametrize(
    "consumer,extra",
    [
        ("generated.c", ""),
        ("| generated.h", ""),
        ("|| generated.c", ""),
        ("|| alias", "build alias: phony generated.h\n"),
        ("|| middle", "build middle: gen generated.c\n"),
    ],
)
def test_direct_transitive_phony_and_multioutput_ordering_are_sufficient(
    tmp_path, consumer, extra
):
    assert not missing_generated_ordering(ordering_build(tmp_path, consumer, extra))[
        "findings"
    ]


def test_validation_does_not_establish_ordering(tmp_path):
    assert missing_generated_ordering(ordering_build(tmp_path, "|@ generated.h"))[
        "findings"
    ]


def test_dyndep_ordering_is_included(tmp_path):
    (tmp_path / "dynamic.dd").write_text(
        "ninja_dyndep_version = 1\nbuild obj.o: dyndep | generated.h\n"
    )
    ninja = ordering_build(tmp_path, extra="  dyndep = dynamic.dd\n")
    assert not missing_generated_ordering(ninja)["findings"]


def test_dependency_coverage_is_visible(tmp_path):
    ninja = ordering_build(tmp_path)
    ninja.compiler_deps["statuses"] = {}
    ninja.build_statements[1].discovered_deps = []
    result = missing_generated_ordering(ninja)
    assert result["status"] == "partial"
    assert result["coverage"]["missing"] == 1
    assert result["notes"]


def test_missing_dyndep_does_not_claim_complete_ordering_check(tmp_path):
    ninja = ordering_build(tmp_path)
    ninja.missing_dyndeps = ["removed.dd"]
    result = missing_generated_ordering(ninja)
    assert result["status"] == "partial"
    assert "unavailable declarations" in result["notes"][0]


def test_installation_checks_use_metadata_and_verified_content(tmp_path):
    wheel = tmp_path / "sample.whl"
    files = {
        "pkg/build/object.o": b"object",
        "pkg/include/support.a": b"static library",
        "pkg/cache/__pycache__/m.pyc": b"bytecode",
        "pkg/meson-private/coredata.dat": b"private",
        "pkg/debug/symbols.pdb": b"debug",
        "pkg/lib.so": b"identical binary",
        "pkg/other/lib.so.1": b"identical binary",
        "pkg/different.so": b"different binary",
        "pkg/include/api.h": b"header",
        "pkg/source.cpp": b"source",
        "pkg/tests/test.py": b"test",
        "pkg/data/input.npy": b"data",
    }
    with zipfile.ZipFile(wheel, "w", compression=zipfile.ZIP_DEFLATED) as archive:
        for name, contents in files.items():
            archive.writestr(name, contents)
    contents = analyze_wheel(wheel)
    result = unexpected_installed_files(contents, wheel)
    assert len(result["findings"]) == 5
    assert result["flagged_files"] == 7
    (duplicate,) = result["duplicates"]
    assert duplicate["files"] == ["pkg/lib.so", "pkg/other/lib.so.1"]
    assert duplicate["repeated_bytes"] == len(b"identical binary")
    assert sum(group["installed_bytes"] for group in result["findings"]) == sum(
        len(files[name]) for name in list(files)[:5]
    )
    assert not (tmp_path / "pkg").exists()


def test_missing_wheel_and_duplicate_static_libraries(tmp_path):
    assert unexpected_installed_files(None, None)["status"] == "unavailable"
    wheel = tmp_path / "static.whl"
    with zipfile.ZipFile(wheel, "w") as archive:
        archive.writestr("pkg/a.a", b"same")
        archive.writestr("pkg/b.a", b"same")
    contents = analyze_wheel(wheel)
    assert unexpected_installed_files(contents, wheel)["flagged_files"] == 2
    wheel.unlink()
    assert unexpected_installed_files(contents, wheel)["status"] == "partial"


def test_report_integration_and_safe_rendering(tmp_path):
    compdb(
        tmp_path,
        [
            ("evil|<script>alert(1)</script>.cpp", "a.o", []),
            ("evil|<script>alert(1)</script>.cpp", "b.o", []),
        ],
    )
    report = BuildReport.from_analysis(build_dir=tmp_path)
    assert report.diagnostics["compilation"]["findings"]
    docs = generate_docs_directory(report, tmp_path / "report")
    text = (docs / "diagnostics.md").read_text()
    assert "<script>" not in text
    assert "&#124;" in text
    assert "Build diagnostics" in (docs / "diagnostics.md").read_text()
    assert json.loads((docs / "diagnostics.json").read_text())["compilation"][
        "findings"
    ]
    assert "unavailable" in render_diagnostics(analyze_diagnostics())
