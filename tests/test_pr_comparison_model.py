from copy import deepcopy

from build_anatomy.ci.comparison_model import make_model
from tests.pr_comparison_fixture import comparison_fixture


def test_fft_findings_ignore_configuration_noise_and_do_not_sum_modules():
    metadata, results = comparison_fixture()
    model = make_model(metadata, results)
    assert len(model["findings"]) == 1
    fft = model["findings"][0]
    assert "pyduccfft" in fft["name"]
    assert round(fft["cpu"]["delta"], 1) == 82.1
    assert round(fft["size"]["delta"] / 1024**2, 1) == 1.4
    assert len([r for r in model["rows"] if r["affected"]]) == 1
    assert model["cards"][0]["delta"] == 45


def test_failed_missing_and_cached_sides_do_not_manufacture_deltas():
    metadata, results = comparison_fixture()
    for variant in ("failed", "missing", "empty"):
        changed = deepcopy(results)
        if variant == "failed":
            changed["head"]["status"] = "failed"
        elif variant == "missing":
            del changed["base"]
        else:
            changed["head"]["metrics"] = {}
        model = make_model(metadata, changed)
        assert not model["findings"]
        assert all(c["delta"] is None for c in model["cards"])
    results["base"].update(
        sha="d" * 40, origin=dict(kind="published-dev", branch="main")
    )
    model = make_model(metadata, results)
    assert not model["attribution"]
    assert not model["findings"]
    assert all(not r["affected"] for r in model["rows"])


def test_ambiguity_improvements_and_small_deltas():
    metadata, results = comparison_fixture()
    results["head"]["metrics"]["extensions"][0].update(
        cumulative_time=30, file_size_mb=1
    )
    results["head"]["metrics"]["native_targets"][0]["inclusive"]["cpu_s"] = 20
    model = make_model(metadata, results)
    assert model["findings"][0]["size"]["delta"] < 0
    assert model["findings"][0]["cpu"]["delta"] < 0
    records = results["head"]["metrics"]["extensions"]
    records.append(deepcopy(records[0]))
    model = make_model(metadata, results)
    assert model["ambiguous"]
    assert all(r["kind"] != "Extension" for r in model["rows"])


def test_cached_python_version_matching_preserves_paths_and_ambiguity():
    metadata, results = comparison_fixture()
    results["base"].update(
        sha="d" * 40, origin=dict(kind="published-dev", branch="main")
    )
    old = results["base"]["metrics"]["extensions"][0]
    old["path"] = old["path"].replace("cpython-313", "cpython-315")
    results["base"]["metrics"]["native_targets"][0]["outputs"] = [old["path"]]
    model = make_model(metadata, results)
    extensions = [r for r in model["rows"] if r["kind"] == "Extension"]
    assert len(extensions) == 1 and extensions[0]["status"] == "matched"
    assert len(extensions[0]["outputs"]) == 2
    assert not extensions[0]["affected"]
    results["base"]["metrics"]["extensions"].append(
        deepcopy(results["head"]["metrics"]["extensions"][0])
    )
    model = make_model(metadata, results)
    assert model["ambiguous"]
    assert not any(r["kind"] == "Extension" for r in model["rows"])


def test_target_memory_uses_inclusive_peak_and_preserves_missing_values():
    metadata, results = comparison_fixture()
    model = make_model(metadata, results)
    fft = next(r for r in model["rows"] if r["kind"] == "Extension")
    assert fft["rss"] == dict(
        base=1556 * 1024**2,
        head=2800 * 1024**2,
        delta=1244 * 1024**2,
        percent=100 * 1244 / 1556,
    )
    assert fft["rss_coverage"]["head"]["measured"] == 2
    # A new target has no baseline peak: absence must not imply zero RSS.
    results["base"]["metrics"]["extensions"] = []
    results["base"]["metrics"]["native_targets"] = []
    fft = next(
        r for r in make_model(metadata, results)["rows"] if r["kind"] == "Extension"
    )
    assert fft["rss"]["base"] is None and fft["rss"]["delta"] is None


def test_memory_fallback_deduplicates_commands_and_reports_partial_coverage():
    from build_anatomy.ci.comparison_model import target_resources

    metrics = dict(
        impact_index=dict(
            commands=[
                dict(outputs=["compile.o", "compile.d"], dependencies=[], rule="cc"),
                dict(outputs=["generated"], dependencies=[], rule="generate"),
                dict(outputs=["module.so"], dependencies=[0, 0, 1], rule="link"),
            ]
        ),
        targets=[
            dict(
                name="compile.o",
                outputs=["compile.o", "compile.d"],
                peak_process_rss_bytes=2000,
            ),
            dict(name="module.so", peak_process_rss_bytes=100),
        ],
    )
    resources = target_resources(metrics)(["module.so"])
    peak, coverage = resources["rss"], resources["rss_coverage"]
    assert peak == 2000  # Compilation peak, neither the linker's 100 nor their sum.
    assert coverage["measured"] == 2 and coverage["commands"] == 3
    assert target_resources(metrics)(["unrecorded.so"])["rss"] is None
    metrics["targets"].append(dict(name="compile.o", peak_process_rss_bytes=3000))
    assert target_resources(metrics)(["module.so"])["rss"] is None


def test_memory_does_not_join_native_targets_by_basename_or_ambiguous_output():
    from build_anatomy.ci.comparison_model import target_resources

    metrics = dict(
        native_targets=[
            dict(
                outputs=["a/module.so"],
                inclusive=dict(peak_process_rss_bytes=1234, rss_measured=1, commands=1),
            )
        ]
    )
    assert target_resources(metrics)(["b/module.so"])["rss"] is None
    metrics["native_targets"].append(deepcopy(metrics["native_targets"][0]))
    assert target_resources(metrics)(["a/module.so"])["rss"] is None


def test_split_compilations_reconcile_cpu_and_do_not_mix_elapsed_times():
    """The ducc split saves work in the binding and adds three compilations."""
    metadata, results = comparison_fixture()
    module = results["base"]["metrics"]["extensions"][0]["path"]
    for side, data in (
        ("base", [("binding.o", 119.339, 74.354014), ("other.o", 8.974, 4.034638)]),
        (
            "head",
            [
                ("binding.o", 23.472, 15.915736),
                ("inst1.o", 79.976, 51.223036),
                ("inst2.o", 82.426, 50.210333),
                ("inst3.o", 35.365, 21.845668),
                ("other.o", 10.024, 4.749295),
            ],
        ),
    ):
        metrics = results[side]["metrics"]
        metrics["targets"] = [
            dict(name=n, outputs=[n], duration=d, cpu_s=c) for n, d, c in data
        ]
        metrics["native_targets"] = [
            dict(
                name="pyduccfft",
                outputs=[module],
                inclusive_commands=list(range(len(data))),
                inclusive=dict(
                    cpu_s=sum(c for _, _, c in data),
                    cpu_measured=len(data),
                    commands=len(data),
                ),
            )
        ]
    model = make_model(metadata, results)
    assert len(model["rows"]) == 1
    target = model["rows"][0]
    assert round(target["cpu"]["delta"], 1) == 65.6
    assert round(target["cpu"]["percent"], 1) == 83.6
    assert round(sum(c["cpu"]["delta"] for c in target["children"]), 1) == 65.6
    assert len(target["children"]) == 5
    assert target in model["findings"]
    assert "duration" not in target


def test_missing_cpu_is_unavailable_and_partial_cpu_is_labelled(tmp_path):
    from build_anatomy.ci.compare import write_comparison

    metadata, results = comparison_fixture()
    # CPU can be missing even when Ninja reports a large duration change.
    del results["head"]["metrics"]["native_targets"][0]["inclusive"]["cpu_s"]
    model = make_model(metadata, results)
    target = next(r for r in model["rows"] if r["kind"] == "Extension")
    assert target["cpu"]["head"] is None
    assert target["cpu"]["delta"] is None
    native = results["head"]["metrics"]["native_targets"][0]["inclusive"]
    native.update(cpu_s=120, cpu_measured=1)
    write_comparison(tmp_path, metadata, results)
    html = (tmp_path / "index.html").read_text()
    assert "Partial measurement coverage" in html
    assert "Partial coverage" in html
    assert "1 of 2 compiler/linker commands measured" in html
    assert "+6.0 s" in html
    assert "Duration change" not in html


def test_saved_membership_includes_order_only_work_and_roundtrips(tmp_path):
    from build_anatomy.report import BuildReport
    from build_anatomy.pipeline import comparison_values
    from build_anatomy.comparison_payload import split_document, join_documents
    from build_anatomy.ci.comparison_model import target_resources
    from tests.test_native_targets import fixture

    metadata, build, measured = fixture(tmp_path)
    # plugin.o is an ordering prerequisite, excluded from the impact graph but
    # included in the native target's cumulative work and saved membership.
    build.build_statements[3].order_only_deps.append("plugin.o")
    report = BuildReport.from_analysis(
        dict(slowest_targets=measured), build, tmp_path, metadata=metadata
    )
    metrics = comparison_values(report)
    saved = join_documents(*split_document(dict(metadata={}, metrics=metrics)))[
        "metrics"
    ]
    app = target_resources(saved)(["app"])
    assert app["cpu"] == 6.8
    assert app["breakdown_complete"]
    assert len(app["members"]) == 5
    assert sum(c.get("cpu_s", 0) for c in app["members"]) == 6.8
    # Multi-output a.o/a.extra contributes once, not once per output.
    assert sum("a.o" in c["outputs"] for c in app["members"]) == 1
    for target in saved["native_targets"]:
        del target["inclusive_commands"]
    older = target_resources(saved)(["app"])
    assert older["cpu"] == 6.8  # Keep the authoritative aggregate.
    assert not older["breakdown_complete"]
    assert sum(c.get("cpu_s", 0) for c in older["members"]) == 3.8


def test_unknown_breakdown_does_not_invent_new_commands():
    metadata, results = comparison_fixture()
    results["base"]["metrics"].pop("impact_index")
    model = make_model(metadata, results)
    fft = next(r for r in model["rows"] if r["kind"] == "Extension")
    assert not fft["breakdown_complete"]["base"]
    for child in fft["children"]:
        assert child["cpu"]["base"] is None
        assert child["cpu"]["delta"] is None
        assert child["status"] == "unpaired"


def test_generators_are_outside_capture_but_missing_compilations_are_reported():
    from build_anatomy.ci.comparison_model import target_resources, measurement_records

    metrics = dict(
        impact_index=dict(
            commands=[
                dict(outputs=["generated.cpp"], rule="CUSTOM_COMMAND", dependencies=[]),
                dict(
                    outputs=["generated.cpp.o"], rule="cpp_COMPILER", dependencies=[0]
                ),
                dict(outputs=["module.so"], rule="cpp_LINKER", dependencies=[1]),
            ]
        ),
        targets=[
            dict(name="generated.cpp", duration=2),
            dict(
                name="generated.cpp.o", duration=10, cpu_s=8, peak_process_rss_bytes=100
            ),
            dict(name="module.so", duration=1, cpu_s=0.5, peak_process_rss_bytes=10),
        ],
    )
    resource = target_resources(metrics)(["module.so"])
    assert resource["cpu"] == 8.5
    assert (
        resource["cpu_coverage"]["measured"]
        == resource["cpu_coverage"]["commands"]
        == 2
    )
    assert resource["cpu_coverage"]["excluded"] == 1
    assert resource["rss_coverage"]["commands"] == 2
    assert [r["capture_kind"] for r in measurement_records(metrics)] == [
        "other",
        "compiler",
        "compiler",
    ]
    del metrics["targets"][1]["cpu_s"]
    del metrics["targets"][1]["peak_process_rss_bytes"]
    resource = target_resources(metrics)(["module.so"])
    assert resource["cpu_coverage"]["measured"] == 1
    assert resource["cpu_coverage"]["commands"] == 2
    assert resource["cpu_coverage"]["excluded"] == 1
    # An unfamiliar backend remains unknown, even with a .cpp output suffix.
    metrics["impact_index"]["commands"][0]["rule"] = "mystery"
    assert measurement_records(metrics)[0]["capture_kind"] == "unknown"
