"""Invalidation exposure must not be mistaken for header parsing time."""

import json

import pytest

from ninja_buildalyzer.header_exposure import (
    HeaderPaths,
    analyze_headers,
    compare_headers,
    comparison_summary,
)
from ninja_buildalyzer.header_page import (
    render_headers,
    render_header_comparison,
    render_component,
)
from ninja_buildalyzer.ninja_parser import parse_ninja_file
from ninja_buildalyzer.report import BuildReport
from ninja_buildalyzer.site_generator import generate_docs_directory


def analyze(
    root, manifest, records=None, measurements=None, extensions=None, statuses=None
):
    root.mkdir(exist_ok=True, parents=True)
    (root / "build.ninja").write_text("rule cc\n  deps = gcc\n" + manifest)
    build = parse_ninja_file(root / "build.ninja")
    records = records or {}
    build.compiler_deps = {
        "inputs": records,
        "statuses": statuses or dict.fromkeys(records, "VALID"),
    }
    return analyze_headers(root, build, measurements or [], extensions or [])


def measured(outputs, duration, cpu=None):
    result = {"outputs": outputs, "name": ", ".join(outputs), "duration": duration}
    if cpu is not None:
        result["cpu_s"] = cpu
    return result


def by_path(data):
    return {h["path"]: h for h in data["headers"]}


def test_union_shared_library_multioutput_and_variants(tmp_path):
    data = analyze(
        tmp_path,
        """build a.o | extra.o: cc same.cpp
build b.o: cc same.cpp
build c.o: cc other.cpp
build lib.a: archive a.o b.o
build one.so: link lib.a
build two.so: link lib.a c.o
""",
        {
            "a.o": ["same.cpp", "boost/a.hpp", "boost/b.hpp"],
            "b.o": ["same.cpp", "boost/a.hpp"],
            "c.o": ["other.cpp", "local.h"],
        },
        [
            measured(["a.o", "extra.o"], 10, 8),
            measured(["b.o"], 20, 16),
            measured(["c.o"], 5, 4),
        ],
        [{"name": "one", "path": "one.so"}, {"name": "two", "path": "two.so"}],
    )
    a = by_path(data)["boost/a.hpp"]
    assert a["compilation_units"] == 2  # Separate copies count; extra output doesn't.
    assert a["cpu_s"] == 24
    assert a["duration_s"] == 30
    assert a["extension_count"] == 2
    boost = next(g for g in data["groups"] if g["dependency"] == "Boost")
    assert boost["headers"] == 2
    assert boost["cpu_s"] == 24  # Not 24 + 8 from summing header rows.
    assert len(data["units"]) == 3
    assert not any(h["path"] == "same.cpp" for h in data["headers"])
    assert data["status"] == "complete"


def test_generated_source_invalidation_excludes_order_only_and_validations(tmp_path):
    data = analyze(
        tmp_path,
        """build generated.cpp: generate config.h
build generated.h: generate schema
build a.o: cc generated.cpp || order.h |@ validate.h
build mod.so: link a.o
""",
        {"a.o": ["generated.cpp", "generated.h", "/usr/include/c++/15/vector"]},
        [measured(["a.o"], 7, 6)],
        [{"name": "mod", "path": "mod.so"}],
    )
    headers = by_path(data)
    assert headers["config.h"]["cpu_s"] == 6
    assert headers["generated.h"]["generated"]
    assert headers["generated.h"]["producer"] == ["generated.h"]
    assert headers["c++/15/vector"]["kind"] == "system"  # Extensionless include.
    assert not {"order.h", "validate.h", "generated.cpp"} & headers.keys()
    assert all(h["extension_count"] == 1 for h in headers.values())


def test_order_only_extension_does_not_count_as_relinked(tmp_path):
    data = analyze(
        tmp_path,
        "build a.o: cc a.cpp\nbuild mod.so: link || a.o\n",
        {"a.o": ["x.h"]},
        [measured(["a.o"], 2)],
        [{"name": "mod", "path": "mod.so"}],
    )
    assert by_path(data)["x.h"]["extension_count"] == 0


def test_partial_measurements_zero_cpu_and_unmeasured_units(tmp_path):
    data = analyze(
        tmp_path,
        "build a.o: cc a.cpp\nbuild b.o: cc b.cpp\nbuild c.o: cc c.cpp\n",
        {"a.o": ["x.h"], "b.o": ["x.h"], "c.o": ["x.h"]},
        [measured(["a.o"], 3, 0), measured(["b.o"], 4)],
    )
    h = by_path(data)["x.h"]
    assert h["compilation_units"] == 3
    assert h["cpu_s"] == 0 and h["cpu_measured_units"] == 1
    assert h["duration_s"] == 7 and h["timed_units"] == 2
    assert data["units"][2]["cpu_s"] is None
    assert "1/3 measured" in render_headers(data)


def test_included_source_and_same_basename_are_preserved(tmp_path):
    data = analyze(
        tmp_path,
        "build a.o: cc a.cpp\nbuild b.o: cc b.cpp\n",
        {
            "a.o": ["a.cpp", "include/one/x.h", "included.cpp"],
            "b.o": ["b.cpp", "include/two/x.h"],
        },
    )
    assert set(by_path(data)) == {"include/one/x.h", "include/two/x.h", "included.cpp"}
    assert all(h["compilation_units"] == 1 for h in data["headers"])


def test_missing_stale_and_standalone_depfiles_are_not_complete(tmp_path):
    data = analyze(
        tmp_path,
        "rule other\n  depfile = $out.d\nbuild a.o: cc a.cpp\nbuild b.o: cc b.cpp\nbuild c.o: other c.cpp\n",
        statuses={"a.o": "STALE"},
    )
    assert data["status"] == "partial"
    assert (
        data["coverage"]["stale"]
        == data["coverage"]["missing"]
        == data["coverage"]["depfile_only"]
        == 1
    )
    assert not data["headers"]
    assert "No valid discovered" in " ".join(data["notes"])


def test_cycle_reports_unavailable(tmp_path):
    data = analyze(
        tmp_path, "build a.o: cc a.cpp | b.h\nbuild b.h: gen a.o\n", {"a.o": ["b.h"]}
    )
    assert data["status"] == "unavailable"
    assert "cycle" in render_headers(data)
    assert comparison_summary(data) is None


def test_ambiguous_measurements_are_unknown(tmp_path):
    data = analyze(
        tmp_path,
        "build a.o: cc a.cpp\n",
        {"a.o": ["x.h"]},
        [measured(["a.o"], 1, 1), measured(["a.o"], 2, 2)],
    )
    assert by_path(data)["x.h"]["cpu_s"] is None


@pytest.mark.parametrize(
    "path,group",
    [
        ("/env/include/boost/math/distributions.hpp", "Boost"),
        ("/env/include/eigen3/Eigen/Core", "Eigen"),
        ("/env/include/pybind11/pybind11.h", "pybind11"),
        (
            "/env/lib/python3.14/site-packages/nanobind/include/nanobind/nb.h",
            "nanobind",
        ),
        (
            "/env/lib/python3.14/site-packages/numpy/_core/include/numpy/ndarraytypes.h",
            "NumPy C API",
        ),
        ("/env/include/python3.14/Python.h", "Python C API"),
        ("/src/subprojects/duccfft/ducc0/fft/fft.h", "ducc0"),
        ("/src/subprojects/newlib/lib.h", "newlib (vendored)"),
        ("/usr/include/stdlib.h", "System / toolchain"),
    ],
)
def test_dependency_grouping(tmp_path, path, group):
    assert HeaderPaths(tmp_path).describe(path)["dependency"] == group


def test_portable_source_build_and_external_identities(tmp_path):
    def paths(root):
        root.mkdir()
        (root / "meson-info").mkdir()
        (root / "meson-info/meson-info.json").write_text(
            json.dumps(
                {
                    "directories": {
                        "source": str(root / "src"),
                        "build": str(root / "build"),
                    }
                }
            )
        )
        return HeaderPaths(root)

    first, second = paths(tmp_path / "before"), paths(tmp_path / "after")
    for suffix in ("/src/subprojects/boost/boost/a.h", "/build/generated.h"):
        assert (
            first.describe(str(tmp_path / "before") + suffix)["key"]
            == second.describe(str(tmp_path / "after") + suffix)["key"]
        )
    assert (
        first.describe("/tmp/first/include/pybind11/a.h")["key"]
        == second.describe("/tmp/second/include/pybind11/a.h")["key"]
    )
    assert (
        first.describe("/usr/include/c++/14/vector")["key"]
        != first.describe("/usr/include/c++/15/vector")["key"]
    )


def test_two_external_installations_not_merged(tmp_path):
    data = analyze(
        tmp_path,
        "build a.o: cc a.cpp\n",
        {"a.o": ["/env/one/include/boost/a.h", "/env/two/include/boost/a.h"]},
    )
    assert len(data["headers"]) == 2
    assert len({h["key"] for h in data["headers"]}) == 2


def test_pr_new_headers_and_increased_fanout(tmp_path):
    manifest = "build a.o: cc a.cpp\nbuild b.o: cc b.cpp\n"
    old = analyze(
        tmp_path / "old", manifest, {"a.o": ["existing.h"], "b.o": ["removed.h"]}
    )
    new = analyze(
        tmp_path / "new",
        manifest,
        {"a.o": ["existing.h", "new.h"], "b.o": ["existing.h"]},
    )
    before, after = comparison_summary(old), comparison_summary(new)
    delta = compare_headers(before, after)
    changes = {c["path"]: c for c in delta["changes"]}
    assert changes["existing.h"]["added"] == 1 and changes["existing.h"]["removed"] == 0
    assert changes["new.h"]["before"] == 0 and changes["new.h"]["after"] == 1
    assert changes["removed.h"]["removed"] == 1
    assert "Added units" in render_header_comparison(before, after)
    assert "not available" in render_header_comparison(None, after)
    before["status"] = "partial"
    assert "coverage is partial" in render_header_comparison(before, after)


def test_page_safe_payload_and_download(tmp_path):
    data = analyze(
        tmp_path,
        "build a.o: cc a.cpp\n",
        {"a.o": ["</script><img src=x onerror=alert(1)>.h"]},
    )
    markdown = render_headers(data)
    assert "<img src=x" not in markdown
    assert "header-data" not in markdown
    detail = render_component(data, data["components"][0])
    assert "<img src=x" not in detail
    assert "\\u003c/script>" in detail
    docs = generate_docs_directory(
        BuildReport(header_exposure=data), tmp_path / "report"
    )
    assert json.loads((docs / "header-exposure.json").read_text()) == data
    assert (docs / "js/headers.js").exists()
    assert "not header compilation cost" in (docs / "headers.md").read_text()


def test_ambiguous_producers_suppress_exposure(tmp_path):
    data = analyze(
        tmp_path, "build a.o: cc a.cpp\nbuild ./a.o: cc b.cpp\n", {"a.o": ["x.h"]}
    )
    assert data["status"] == "unavailable"
    assert "ambiguous" in " ".join(data["notes"])


def test_missing_generator_record_weakens_coverage(tmp_path):
    data = analyze(
        tmp_path,
        "rule gen\n  deps = gcc\nbuild a.cpp: gen config.h\nbuild a.o: cc a.cpp\n",
        {"a.o": ["a.cpp"]},
    )
    assert data["status"] == "partial"
    assert data["coverage"]["missing"] == 1
    assert by_path(data)["config.h"]["compilation_units"] == 1


def test_real_ninja_rebuild_matches_header_exposure(tmp_path):
    """Check the model against Ninja's actual invalidation, including order-only."""
    import os
    import shutil
    import subprocess

    from ninja_buildalyzer.compiler_dependencies import load_dependencies

    ninja, cc = shutil.which("ninja"), shutil.which("cc")
    if not ninja or not cc or os.name != "posix":
        pytest.skip("Requires Ninja and a POSIX C compiler")
    (tmp_path / "shared.h").write_text("#define ANSWER 1\n")
    for name in ("a", "b"):
        (tmp_path / f"{name}.c").write_text(
            '#include "shared.h"\nint ' + name + " = ANSWER;\n"
        )
    (tmp_path / "c.c").write_text("int c = 1;\n")
    (tmp_path / "build.ninja").write_text(
        'rule cc\n  command = "'
        + cc
        + '" -MMD -MF $out.d -c $in -o $out\n  deps = gcc\n  depfile = $out.d\n'
        "build a.o: cc a.c\nbuild b.o: cc b.c\nbuild c.o: cc c.c || shared.h\n"
    )
    subprocess.run([ninja], cwd=tmp_path, check=True, capture_output=True)
    build = parse_ninja_file(tmp_path / "build.ninja")
    load_dependencies(tmp_path, build)
    data = analyze_headers(tmp_path, build, [], [])
    header = by_path(data)["shared.h"]
    assert header["compilation_units"] == 2
    outputs = {
        output for i in header["unit_ids"] for output in data["units"][i]["outputs"]
    }
    assert outputs == {"a.o", "b.o"}
    # Set a deterministic newer mtime, avoiding a filesystem-resolution sleep.
    newer = (
        max((tmp_path / f"{name}.o").stat().st_mtime_ns for name in ("a", "b", "c"))
        + 1_000_000_000
    )
    os.utime(tmp_path / "shared.h", ns=(newer, newer))
    dry_run = subprocess.run(
        [ninja, "-n", "-v"], cwd=tmp_path, check=True, capture_output=True, text=True
    ).stdout
    assert "-o a.o" in dry_run and "-o b.o" in dry_run
    assert "-o c.o" not in dry_run


def test_native_commands_without_dependency_tracking_are_partial(tmp_path):
    data = analyze(
        tmp_path, "build a.o: cc a.cpp\nbuild b.o: custom b.cpp\n", {"a.o": ["known.h"]}
    )
    assert data["status"] == "partial"
    assert data["coverage"]["untracked_units"] == 1
    assert "no compiler dependency tracking" in " ".join(data["notes"])


def test_cached_main_matching_ignores_python_tag_without_collapsing_units():
    def snapshot(units):
        return dict(
            schema_version=1,
            status="complete",
            units=units,
            headers=[
                dict(
                    key="source:x.h",
                    path="x.h",
                    dependency="Project headers",
                    unit_ids=list(range(len(units))),
                )
            ],
        )

    old = snapshot(["build:module.cpython-314-linux.so.p/source.o"])
    new = snapshot(["build:module.cpython-315-linux.so.p/source.o"])
    assert compare_headers(old, new)["changes"]
    assert not compare_headers(old, new, match_python_versions=True)["changes"]
    both = snapshot(old["units"] + new["units"])
    delta = compare_headers(old, both, match_python_versions=True)["changes"][0]
    assert delta["added"] == 1 and delta["removed"] == 0
    free_threaded = snapshot(["build:module.cpython-315t-linux.so.p/source.o"])
    assert compare_headers(old, free_threaded, match_python_versions=True)["changes"]
