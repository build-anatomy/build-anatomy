"""Measured work is unioned by execution, never summed over consumers."""

from build_anatomy.build_metadata import BuildMetadata, BuildPaths, NativeTarget
from build_anatomy.native_targets import analyze_targets
from build_anatomy.ninja_parser import parse_ninja_file


def fixture(tmp_path):
    (tmp_path / "build.ninja").write_text("""
build a.o a.extra: cc a.c
build lib.a: archive a.o
build app.o: cc app.c
build app: link app.o lib.a
build plugin.o: cc plugin.c
build plugin.so: link plugin.o lib.a a.extra
build alias: phony lib.a
""")
    data = BuildMetadata(
        BuildPaths(str(tmp_path), str(tmp_path)), targets_available=True
    )
    data.targets = [
        NativeTarget("lib", "lib", "static library", ["lib.a"]),
        NativeTarget("app", "same", "executable", ["app"]),
        NativeTarget("plugin", "same", "shared module", ["plugin.so"]),
    ]
    measured = [
        dict(name=o[0], outputs=o, duration=d, **cpu)
        for o, d, cpu in [
            (["a.o", "a.extra"], 2, {"cpu_s": 1.8, "peak_process_rss_bytes": 100}),
            (["lib.a"], 1, {}),
            (["app.o"], 3, {"cpu_s": 2}),
            (["app"], 1, {}),
            (["plugin.o"], 4, {"cpu_s": 3}),
            (["plugin.so"], 1, {}),
        ]
    ]
    return data, parse_ninja_file(tmp_path / "build.ninja"), measured


def test_exact_shared_library_accounting(tmp_path):
    data, build, measured = fixture(tmp_path)
    result = analyze_targets(data, build, measured)
    targets = {t["id"]: t for t in result["targets"]}
    assert [targets[t]["direct"]["duration_s"] for t in ["lib", "app", "plugin"]] == [
        3,
        4,
        5,
    ]
    assert [
        targets[t]["inclusive"]["duration_s"] for t in ["lib", "app", "plugin"]
    ] == [3, 7, 8]
    assert sum(r["duration"] for r in measured) == 12
    assert targets["app"]["inclusive"]["cpu_measured"] == 2
    assert targets["app"]["inclusive"]["peak_process_rss_bytes"] == 100
    assert targets["lib"]["consumers"] == ["app", "plugin"]
    assert len({t["filename"] for t in targets.values()}) == 3
    assert result["unassigned"]["commands"] == 0


def test_incremental_missing_measurements_are_not_invented(tmp_path):
    data, build, measured = fixture(tmp_path)
    result = analyze_targets(data, build, measured[-1:])
    targets = {t["id"]: t for t in result["targets"]}
    assert targets["app"]["inclusive"]["commands"] == 0
    assert targets["lib"]["direct"]["cpu_s"] is None
    assert targets["plugin"]["inclusive"]["duration_s"] == 1


def test_diamond_and_separate_compilation_variants(tmp_path):
    data, build, measured = fixture(tmp_path)
    from build_anatomy.ninja_parser import BuildStatement

    build.build_statements += [
        BuildStatement(["variant.o"], "cc", ["a.c"]),
        BuildStatement(["both"], "link", ["app", "plugin.so", "variant.o"]),
    ]
    data.targets.append(NativeTarget("both", "both", "executable", ["both"]))
    measured += [
        dict(name="variant.o", outputs=["variant.o"], duration=6),
        dict(name="both", outputs=["both"], duration=1),
    ]
    target = next(
        t
        for t in analyze_targets(data, build, measured)["targets"]
        if t["id"] == "both"
    )
    assert target["direct"]["duration_s"] == 7
    assert target["inclusive"]["duration_s"] == 19


def test_shared_unowned_command_is_explicitly_ambiguous(tmp_path):
    data, build, measured = fixture(tmp_path)
    data.targets = data.targets[1:]
    result = analyze_targets(data, build, measured)
    assert len(result["ambiguous_commands"]) == 2
    assert result["unassigned"]["duration_s"] == 3
    assert [t["direct"]["duration_s"] for t in result["targets"]] == [5, 4]


def test_native_plugin_and_python_projection(tmp_path):
    from build_anatomy.report import BuildReport

    data, build, measured = fixture(tmp_path)
    data.build_system = "meson"
    data.targets[-1].installed = True
    report = BuildReport.from_analysis(
        dict(slowest_targets=measured), build, metadata=data, profile="meson"
    )
    assert not report.extension_modules
    assert len(report.native_analysis["targets"]) == 3
    report = BuildReport.from_analysis(
        dict(slowest_targets=measured), build, metadata=data, profile="meson-python"
    )
    assert report.extension_modules[0]["cumulative_time"] == 8
    assert report.extension_modules[0]["native_target_id"] == "plugin"
    data.targets.append(
        NativeTarget(
            "py", "binding", "shared module", ["binding.abi3.so"], installed=True
        )
    )
    report = BuildReport.from_analysis(
        dict(slowest_targets=measured), build, metadata=data
    )
    assert [e["name"] for e in report.extension_modules] == ["binding"]


def test_native_header_consumers_exclude_order_only_edges(tmp_path):
    from build_anatomy.header_exposure import analyze_headers

    data, build, measured = fixture(tmp_path)
    build.compiler_deps = {
        "inputs": {"a.o": ["shared.h"]},
        "statuses": {"a.o": "VALID"},
    }
    build.build_statements[2].order_only_deps.append("order.h")
    targets = analyze_targets(data, build, measured)["targets"]
    headers = analyze_headers(tmp_path, build, measured, [], data, targets)
    header = next(h for h in headers["headers"] if h["path"] == "shared.h")
    assert header["native_target_count"] == 3
    assert header["extension_count"] == 0
    assert "order.h" not in [h["path"] for h in headers["headers"]]
