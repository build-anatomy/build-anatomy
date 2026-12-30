"""Changed-file influence is distinct from observed timing changes."""

from copy import deepcopy
import json

import pytest

from build_anatomy.impact import (
    build_impact_index,
    comparison_impact,
    parse_changed_files,
    select_affected,
)
from build_anatomy.ci.compare import write_comparison
from build_anatomy.ninja_parser import parse_ninja_file
from tests.test_ci import manifest


def fixture_index(root, text=None, records=None):
    root.mkdir(exist_ok=True, parents=True)
    source = root / "source"
    builddir = root / "build"
    builddir.mkdir()
    (builddir / "meson-info").mkdir()
    (builddir / "meson-info/meson-info.json").write_text(
        json.dumps({"directories": {"source": str(source), "build": str(builddir)}})
    )
    (builddir / "build.ninja").write_text(
        text
        or """rule cc
  deps = gcc
build generated.h | other.h: gen ../source/generate.py
build a.o: cc ../source/lib/a.cpp || generated.h
build b.o: cc ../source/lib/a.cpp
build lib.a: archive a.o b.o
build module.so: link lib.a
build unrelated.o: cc ../source/other.cpp || ../source/order.h |@ ../source/check.py
build unrelated.so: link unrelated.o
build build.ninja: REGENERATE_BUILD ../source/lib/meson.build
"""
    )
    ninja = parse_ninja_file(builddir / "build.ninja")
    records = (
        records
        if records is not None
        else {
            "a.o": ["../source/lib/common.h", "generated.h"],
            "b.o": ["../source/lib/common.h"],
            "unrelated.o": ["../source/other.h"],
        }
    )
    ninja.compiler_deps = {
        "inputs": records,
        "statuses": dict.fromkeys(records, "VALID"),
    }
    (builddir / "meson-info/intro-targets.json").write_text(
        json.dumps(
            [
                {
                    "defined_in": str(source / "lib/meson.build"),
                    "filename": [str(builddir / "module.so")],
                }
            ]
        )
    )
    return build_impact_index(
        builddir, ninja, [{"name": "module", "path": "module.so"}]
    )


def changes(path, status="M", old=None):
    return [
        dict(
            status=status,
            old_path=None if status == "A" else old or path,
            new_path=None if status == "D" else path,
        )
    ]


def test_source_headers_generator_variants_and_multioutput(tmp_path):
    index = fixture_index(tmp_path)
    for path in ("lib/common.h", "lib/a.cpp"):
        result = select_affected(index, changes(path), "head")
        assert set(result["outputs"]) == {"a.o", "b.o", "lib.a", "module.so"}
        assert result["outputs"]["module.so"]["inputs"] == [path]
    result = select_affected(index, changes("generate.py"), "base")
    assert set(result["outputs"]) == {
        "generated.h",
        "other.h",
        "a.o",
        "lib.a",
        "module.so",
    }
    assert result["files"][0]["commands"] == 4  # Two generator outputs, one command.
    assert "build.ninja" not in result["outputs"]


def test_order_only_and_validations_do_not_imply_content_influence(tmp_path):
    index = fixture_index(tmp_path)
    for path in ("order.h", "check.py"):
        result = select_affected(index, changes(path), "head")
        assert result["outputs"] == {}
        assert result["files"][0]["commands"] == 0


def test_build_configuration_scope_is_explicitly_qualified(tmp_path):
    index = fixture_index(tmp_path)
    result = select_affected(index, changes("lib/meson.build"), "head")
    assert "module.so" in result["outputs"]
    assert "a.o" in result["outputs"]
    assert "unrelated.o" not in result["outputs"]
    assert result["status"] == "partial"
    assert result["outputs"]["a.o"]["configuration"] == ["lib/meson.build"]
    assert "outside that scope" in " ".join(result["notes"])
    global_result = select_affected(index, changes("meson.options"), "head")
    assert "unrelated.o" in global_result["outputs"]
    assert "all commands" in " ".join(global_result["notes"])


def test_deleted_renamed_and_submodule_inputs(tmp_path):
    before = fixture_index(tmp_path / "before")
    after = deepcopy(before)
    after["source_inputs"]["new.cpp"] = after["source_inputs"].pop("lib/a.cpp")
    rename = changes("new.cpp", "R100", "lib/a.cpp")
    assert select_affected(before, rename, "base")["outputs"]
    assert select_affected(after, rename, "head")["outputs"]
    assert select_affected(before, changes("generate.py", "D"), "base")["outputs"]
    assert not select_affected(after, changes("generate.py", "D"), "head")["outputs"]
    submodule = changes("lib")
    assert "a.o" in select_affected(before, submodule, "head")["outputs"]


def test_snapshot_is_portable_and_system_inputs_are_omitted(tmp_path):
    one = fixture_index(
        tmp_path / "one",
        records={"a.o": ["/usr/include/stdlib.h", "../source/lib/common.h"]},
    )
    two = fixture_index(
        tmp_path / "two",
        records={"a.o": ["/usr/include/stdlib.h", "../source/lib/common.h"]},
    )
    assert one == two
    assert not any("/usr/" in p for p in one["source_inputs"])
    assert one["status"] == "partial"  # b.o has no dependency record.
    assert select_affected(one, changes("lib/common.h"), "head")["status"] == "partial"


def test_unknown_diff_or_revision_has_no_false_empty_selection(tmp_path):
    index = fixture_index(tmp_path)
    assert (
        comparison_impact({}, {"impact_index": index}, {"impact_index": index})[
            "status"
        ]
        == "unavailable"
    )
    assert (
        comparison_impact(
            {"changed_files": changes("lib/a.cpp")}, {}, {"impact_index": index}
        )["status"]
        == "unavailable"
    )
    index["source_root_known"] = False
    assert (
        select_affected(index, changes("lib/a.cpp"), "head")["status"] == "unavailable"
    )


def test_parse_git_diff_names_and_renames():
    parsed = parse_changed_files(
        b"M\0a file\nname.h\0R095\0old.h\0new.h\0D\0deleted.h\0A\0new.cpp\0"
    )
    assert parsed == [
        {"status": "M", "old_path": "a file\nname.h", "new_path": "a file\nname.h"},
        {"status": "R095", "old_path": "old.h", "new_path": "new.h"},
        {"status": "D", "old_path": "deleted.h", "new_path": None},
        {"status": "A", "old_path": None, "new_path": "new.cpp"},
    ]
    assert parse_changed_files(b"") == []
    with pytest.raises(ValueError):
        parse_changed_files(b"R100\0old.h\0")


def test_focused_comparison_keeps_evidence_and_all_results(tmp_path):
    index = fixture_index(tmp_path / "builddata")

    def result(a, b, noise):
        return dict(
            status="success",
            sha="a" * 40,
            metrics=dict(
                impact_index=index,
                targets=[
                    dict(name="a.o", outputs=["a.o"], duration=100, cpu_s=a),
                    dict(name="b.o", outputs=["b.o"], duration=5, cpu_s=b),
                    dict(
                        name="unrelated.o",
                        outputs=["unrelated.o"],
                        duration=600,
                        cpu_s=noise,
                    ),
                ],
                extensions=[],
            ),
        )

    data = {"base": result(100, 50, 500), "head": result(103, 20, 900)}
    meta = {**manifest(), "changed_files": changes("lib/common.h")}
    write_comparison(tmp_path / "site", meta, data)
    text = (tmp_path / "site/index.html").read_text()
    from build_anatomy.ci.comparison_model import make_model

    model = make_model(meta, data)
    selected = [r for r in model["rows"] if r["affected"]]
    assert {r["name"] for r in selected} == {"a.o", "b.o"}
    assert all(r["inputs"] == ["lib/common.h"] for r in selected)
    assert "unrelated.o" in text and 'data-affected="false"' in text
    assert (
        json.loads((tmp_path / "site/comparison.json").read_text())["results"] == data
    )
    assert (tmp_path / "site/impact.json").exists()


def test_impact_index_is_exported_by_local_reports(tmp_path):
    from build_anatomy.report import BuildReport
    from build_anatomy.site_generator import generate_docs_directory

    index = fixture_index(tmp_path / "inputs")
    docs = generate_docs_directory(BuildReport(impact_index=index), tmp_path / "report")
    assert json.loads((docs / "impact-index.json").read_text()) == index


def test_focused_matching_across_python_tags_preserves_evidence(tmp_path):
    base_index = fixture_index(tmp_path / "inputs")
    # The source edge is unchanged; only the extension's CPython build tag varies.
    head_index = deepcopy(base_index)
    old = "module.cpython-315-linux.so"
    new = "module.cpython-313-linux.so"
    for index, name in ((base_index, old), (head_index, new)):
        for command in index["commands"]:
            if command["outputs"] == ["module.so"]:
                command["outputs"] = [name]
    from build_anatomy.impact_page import render_impact

    base = dict(
        impact_index=base_index,
        extensions=[dict(name="module", path=old, file_size_mb=3)],
        targets=[],
    )
    head = dict(
        impact_index=head_index,
        extensions=[dict(name="module", path=new, file_size_mb=4)],
        targets=[],
    )
    text, impact = render_impact(
        {"changed_files": changes("lib/common.h")}, base, head, ("main", "head"), True
    )
    assert "(added)" not in text and "(removed)" not in text
    assert "+1.0 (+33.3%)" in text
    assert "lib/common.h" in text
    assert old in impact["sides"]["base"]["outputs"]


def test_configuration_candidates_do_not_swamp_dependency_evidence(tmp_path):
    index = fixture_index(tmp_path)
    diff = (
        changes("meson.build")
        + changes("subprojects/meson.build")
        + changes("lib/common.h")
    )
    result = comparison_impact(
        {"changed_files": diff}, {"impact_index": index}, {"impact_index": index}
    )
    side = result["sides"]["head"]
    assert set(side["outputs"]) == {"a.o", "b.o", "lib.a", "module.so"}
    assert "unrelated.o" in side["candidates"]
    assert side["outputs"]["a.o"]["direct_inputs"] == ["lib/common.h"]
    assert side["outputs"]["module.so"]["direct_inputs"] == []
    only = comparison_impact(
        {"changed_files": changes("meson.build")},
        {"impact_index": index},
        {"impact_index": index},
    )
    assert not only["sides"]["head"]["outputs"]


def test_observed_global_flags_order_roots_and_missing_arguments(tmp_path):
    from build_anatomy.buildsystems import read_metadata
    from build_anatomy.impact_signatures import action_settings
    from build_anatomy.impact import observed_changes

    indices = []
    for side in ("base", "head"):
        root = tmp_path / side
        index = fixture_index(root)
        metadata = read_metadata(root / "build")
        records = [
            dict(
                output=f"{stem}.o",
                directory=str(root / "build"),
                arguments=[
                    "g++",
                    "-Ifirst",
                    "-Isecond",
                    "-DVALUE=1",
                    "-c",
                    str(root / "source/lib/a.cpp"),
                    "-o",
                    f"{stem}.o",
                ],
            )
            for stem in ("a", "b", "unrelated")
        ]
        settings = action_settings(
            root / "build", metadata, {"compile_commands": records}
        )
        for cmd in index["commands"]:
            cmd["settings"] = settings.get(cmd["outputs"][0])
        indices.append(index)
    assert indices[0] == indices[1]
    result, _ = observed_changes(*indices)
    assert not result["head"]
    for cmd in indices[1]["commands"]:
        if cmd["settings"]:
            cmd["settings"] = cmd["settings"] | {"arguments": "changed"}
    result, _ = observed_changes(*indices)
    assert {"a.o", "b.o", "unrelated.o", "module.so", "unrelated.so"} <= result[
        "head"
    ].keys()
    records[0]["arguments"][1:3] = ["-Isecond", "-Ifirst"]
    reordered = action_settings(root / "build", metadata, {"compile_commands": records})
    assert reordered["a.o"] != settings["a.o"]
    for response in ("@unavailable.rsp", "-Wl,@unavailable.rsp"):
        records[0]["arguments"] = ["g++", response]
        assert (
            action_settings(root / "build", metadata, {"compile_commands": records})[
                "a.o"
            ]
            is None
        )


def test_removed_producer_and_ambiguous_outputs(tmp_path):
    from build_anatomy.impact import observed_changes

    old = fixture_index(tmp_path)
    new = deepcopy(old)
    new["commands"][0]["outputs"] = ["replacement.h"]
    found, _ = observed_changes(old, new)
    assert "Removed build output" in found["base"]["generated.h"]
    assert "Changed build producer feeds this target" in found["head"]["module.so"]
    new["commands"].append(deepcopy(new["commands"][1]))
    _, notes = observed_changes(old, new)
    assert any("Ambiguous" in note for note in notes)


def test_missing_depfiles_do_not_manufacture_graph_changes(tmp_path):
    before = fixture_index(tmp_path / "before", records={})
    after = fixture_index(tmp_path / "after")
    result = comparison_impact(
        {"changed_files": changes("meson.build")},
        {"impact_index": before},
        {"impact_index": after},
    )
    assert not result["sides"]["head"]["outputs"]
    assert any("Incomplete discovered" in note for note in result["notes"])


def test_configuration_placeholders_are_not_generators(tmp_path):
    from build_anatomy.impact import observed_changes

    indices = []
    for side in ("base", "head"):
        text = f"""build ../source/generate.py /env/{side}/bin/pythran: phony
build generated.cpp: CUSTOM_COMMAND ../source/generate.py | /env/{side}/bin/pythran
build generated.o: cpp_COMPILER generated.cpp
build module.so: cpp_LINKER generated.o
build all: phony module.so
"""
        index = fixture_index(tmp_path / side, text, {"generated.o": ["generated.cpp"]})
        indices.append(index)
        affected = select_affected(index, changes("generate.py"), side)
        assert set(affected["outputs"]) == {"generated.cpp", "generated.o", "module.so"}
        assert all("/env/" not in o for c in index["commands"] for o in c["outputs"])
    found, _ = observed_changes(*indices)
    assert not found["base"] and not found["head"]
    # Genuine generator changes must still reach the compiled extension.
    indices[1]["commands"][0]["explicit_inputs"].append("source:new-template.in")
    found, _ = observed_changes(*indices)
    assert set(found["head"]) == {"generated.cpp", "generated.o", "module.so"}


def test_legacy_placeholders_do_not_select_unrelated_generated_targets(tmp_path):
    from build_anatomy.impact import observed_changes

    indices = []
    for side in ("base", "head"):
        index = fixture_index(tmp_path / side)
        # Reproduce older saved indices: a configuration-input placeholder
        # claims generate.py and loses its direct source-input association.
        producer = index["source_inputs"].pop("generate.py")[0]
        index["commands"][producer]["dependencies"].append(len(index["commands"]))
        index["commands"].append(
            dict(
                rule="phony",
                outputs=[f"private:{side}-generate.py", f"private:{side}-tool"],
                dependencies=[],
                inputs=[],
                explicit_inputs=[],
                settings=None,
            )
        )
        indices.append(index)
        affected = select_affected(index, changes("generate.py"), side)
        assert "generated.h" in affected["outputs"]
        assert "module.so" in affected["outputs"]
        assert "unrelated.so" not in affected["outputs"]
    found, _ = observed_changes(*indices)
    assert not found["base"] and not found["head"]
    report = comparison_impact(
        {"changed_files": changes("meson.build")},
        {"impact_index": indices[0]},
        {"impact_index": indices[1]},
    )
    assert not report["sides"]["head"]["outputs"]
