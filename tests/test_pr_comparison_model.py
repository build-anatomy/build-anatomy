from copy import deepcopy

from build_anatomy.ci.comparison_model import make_model
from tests.pr_comparison_fixture import comparison_fixture


def test_fft_findings_ignore_configuration_noise_and_do_not_sum_modules():
    metadata, results = comparison_fixture()
    model = make_model(metadata, results)
    assert len(model["findings"]) == 1
    fft = model["findings"][0]
    assert "pyduccfft" in fft["name"]
    assert round(fft["duration"]["delta"], 1) == 82.1
    assert round(fft["size"]["delta"] / 1024**2, 1) == 1.4
    assert len([r for r in model["rows"] if r["affected"]]) == 2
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
    model = make_model(metadata, results)
    assert model["findings"][0]["size"]["delta"] < 0
    assert model["findings"][0]["duration"]["delta"] < 0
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
