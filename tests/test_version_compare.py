"""Comparison ordering, eligibility, and safeguards against misleading flags."""

from __future__ import annotations

from copy import deepcopy
from build_anatomy.comparison_payload import write_public
import json

import pytest

from build_anatomy.ci.version_compare import (
    context,
    publish_comparisons,
    target_changes,
    write_version_comparison,
)


def target(name, duration, **extra):
    return {"name": name, "duration": duration, **extra}


def documents():
    environment = {
        "architecture": "aarch64",
        "system": "Linux",
        "python": "3.15.3",
        "compilers": {"CXX": "GCC 15.3"},
        "setup_args": ["-O3", "debug=false"],
        "cpu_count": 4,
        "cpu_model": ["Example CPU"],
        "profile": "conda-forge-pip-wheel-v1",
    }
    common = {
        "kind": "package",
        "package": "example",
        "status": "success",
        "run_id": "42",
        "run_attempt": "1",
        "environment": environment,
        "dependencies": ["Cython==3.1"],
    }
    base = {
        "schema_version": 1,
        "metadata": {
            **common,
            "channel": "release",
            "version": "1.0.0",
            "source": {"version": "1.0.0"},
        },
        "metrics": {
            "targets": [
                target("increase.o", 10, cpu_s=8, peak_process_rss_bytes=100),
                target("decrease.o", 100),
                target("short.o", 4),
            ],
            "extensions": [],
        },
    }
    dev = {
        "schema_version": 1,
        "metadata": {
            **deepcopy(common),
            "channel": "dev",
            "version": "1.1.dev0",
            "source": {"branch": "main", "sha": "a" * 40},
        },
        "metrics": {
            "targets": [
                target("increase.o", 20, cpu_s=10, peak_process_rss_bytes=150),
                target("decrease.o", 20),
                target("short.o", 4.9),
            ],
            "extensions": [],
        },
    }
    return base, dev


def test_filter_either_build_and_sort_by_signed_percentage():
    base = [
        target("slow.o", 500),
        target("increase.o", 10),
        target("decrease.o", 100),
        target("crosses.o", 2),
        target("short.o", 4),
        target("boundary.o", 5),
    ]
    dev = [
        target("slow.o", 510),
        target("increase.o", 20),
        target("decrease.o", 20),
        target("crosses.o", 8),
        target("short.o", 4.9),
        target("boundary.o", 5),
    ]
    rows, unmatched = target_changes(base, dev)
    assert [r["name"] for r in rows] == [
        "crosses.o",
        "increase.o",
        "slow.o",
        "boundary.o",
        "decrease.o",
    ]
    assert unmatched == []
    assert rows[4]["changes"]["duration"] == -80
    assert rows[2]["flags"] == []


def test_missing_values_zero_baselines_and_cpu_rss_flags():
    base = [
        target("zero.o", 0),
        target("metrics.o", 10, cpu_s=10, peak_process_rss_bytes=100),
    ]
    dev = [
        target("zero.o", 6),
        target("metrics.o", 10, cpu_s=12, peak_process_rss_bytes=50),
    ]
    rows, _ = target_changes(base, dev)
    assert rows[0]["flags"] == ["cpu_s", "peak_process_rss_bytes"]
    assert rows[1]["changes"] == {
        "duration": None,
        "cpu_s": None,
        "peak_process_rss_bytes": None,
    }
    assert rows[1]["flags"] == []
    rows, _ = target_changes(base, dev, flag=False)
    assert all(not r["flags"] for r in rows)


def test_added_removed_and_renamed_paths_remain_distinct():
    rows, unmatched = target_changes(
        [target("old/same.o", 8)], [target("new/same.o", 6)]
    )
    assert rows == []
    assert [r["status"] for r in unmatched] == ["Removed", "Added"]
    assert all(r["changes"]["duration"] is None for r in unmatched)
    with pytest.raises(ValueError, match="Duplicate"):
        target_changes([target("same.o", 6), target("same.o", 8)], [])


@pytest.mark.parametrize(
    "minimum,threshold",
    [(-1, 20), (5, 0), (5, -1), (float("inf"), 20), (5, float("nan"))],
)
def test_invalid_cutoffs(minimum, threshold):
    with pytest.raises(ValueError):
        target_changes([], [], minimum, threshold)


def test_flags_require_matching_context_but_dependencies_are_explained():
    base, dev = documents()
    assert context(base["metadata"], dev["metadata"]) == (True, [])
    dev["metadata"]["dependencies"] = ["Cython==3.2"]
    eligible, notes = context(base["metadata"], dev["metadata"])
    assert eligible and "dependencies differ" in notes[0]
    dev["metadata"]["run_id"] = "43"
    eligible, notes = context(base["metadata"], dev["metadata"])
    assert not eligible and "disabled" in " ".join(notes)
    dev["metadata"]["run_id"] = "42"
    dev["metadata"]["environment"]["cpu_model"] = ["Other CPU"]
    assert not context(base["metadata"], dev["metadata"])[0]


def test_comparison_has_labeled_versions_flags_and_no_small_targets(tmp_path):
    base, dev = documents()
    base["metadata"]["generated_at"] = "2026-12-26T14:00:00Z"
    base["metadata"]["source"]["released_at"] = "2026-08-21T23:23:44Z"
    dev["metadata"]["artifact_created_at"] = "2026-12-27T15:00:00Z"
    summary = write_version_comparison(tmp_path, base, dev)
    assert summary["matched_targets"] == 2
    assert summary["flagged_targets"] == 2
    html = (tmp_path / "index.html").read_text()
    assert 'Release date: <time datetime="2026-08-21"' in html
    assert 'Report generated: <time datetime="2026-12-26"' in html
    assert 'Report artifact created: <time datetime="2026-12-27"' in html
    assert "short.o" not in html
    assert 'href="../release/index.html"' in html and 'href="../dev/index.html"' in html
    data = json.loads((tmp_path / "comparison.json").read_text())
    assert data["summary"] == summary
    dev["metadata"]["run_id"] = "43"
    summary = write_version_comparison(tmp_path, base, dev)
    assert not summary["flags_enabled"] and summary["flagged_targets"] == 0
    assert "disabled" in (tmp_path / "index.html").read_text()


def test_publisher_matches_measurements_to_artifact_identity(tmp_path):
    base, dev = documents()
    reports = []
    for document in (base, dev):
        metadata = document["metadata"]
        path = f"example/{metadata['channel']}"
        (tmp_path / path).mkdir(parents=True)
        write_public(tmp_path / path, document)
        reports.append({**metadata, "kind": "package", "path": path})
    result = publish_comparisons(tmp_path, reports)
    assert result["example"]["path"] == "example/compare"
    reports[1]["run_id"] = "stale"
    assert publish_comparisons(tmp_path, reports) == {}
    assert publish_comparisons(tmp_path, reports[:1]) == {}


def test_invalid_publisher_threshold_fails_before_network(tmp_path):
    from build_anatomy.ci.publish import publish

    with pytest.raises(ValueError, match="change threshold positive"):
        publish(None, tmp_path / "site", change_threshold=0)
    assert not (tmp_path / "site").exists()


def test_backend_profiles_and_external_dependencies():
    from build_anatomy.ci.version_compare import context
    from tests.test_native_catalog import documents

    release, dev = [d["metadata"] for d in documents()]
    release["profile"] = "meson-python"
    dev["profile"] = "scikit-build-core"
    comparable, notes = context(release, dev)
    assert not comparable and any("Packaging profiles differ" in n for n in notes)
    release["external_dependencies"] = ["libprotobuf==6.31.1"]
    dev["external_dependencies"] = ["libprotobuf==6.33.0"]
    release["pregenerated_cython"] = ["module.cxx"]
    dev["pregenerated_cython"] = []
    _, notes = context(release, dev)
    assert any("External native dependencies differ" in n for n in notes)
    assert any("Pre-generated Cython" in n for n in notes)


@pytest.mark.parametrize("native", [False, True])
def test_aggregate_memory_matching_missing_and_ambiguous_outputs(native):
    from build_anatomy.ci.version_page import aggregate_rows
    from tests.pr_comparison_fixture import comparison_fixture

    _, results = comparison_fixture()
    base, dev = (results[side]["metrics"] for side in ("base", "head"))
    for metrics, duration in zip((base, dev), (30, 45)):
        if native:
            metrics["extensions"] = []
            metrics["native_targets"][0]["inclusive"]["duration_s"] = duration
        else:
            metrics["extensions"][0]["cumulative_time"] = duration
    rows, ambiguous = aggregate_rows(base, dev, native)
    assert len(rows) == 1 and not ambiguous
    assert rows[0]["metrics"]["duration"]["delta"] == 15
    assert rows[0]["metrics"]["rss"]["delta"] == 1244 * 1024**2
    assert rows[0]["coverage"]["Development"]["measured"] == 2
    # A renamed output is not paired by its label and has no invented zero RSS.
    collection = "native_targets" if native else "extensions"
    if native:
        dev[collection][0]["outputs"] = ["renamed.so"]
    else:
        dev[collection][0]["path"] = "renamed.so"
    rows, _ = aggregate_rows(base, dev, native)
    assert {r["status"] for r in rows} == {"Added", "Removed"}
    assert all(r["metrics"]["rss"]["delta"] is None for r in rows)
    dev[collection].append(deepcopy(dev[collection][0]))
    rows, ambiguous = aggregate_rows(base, dev, native)
    assert ambiguous
    assert all(r["status"] == "Removed" for r in rows)
