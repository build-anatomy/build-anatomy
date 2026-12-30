"""Cached PR baselines are recent, identifiable snapshots, not extra builds."""

from datetime import datetime, timezone
import io
import json
import subprocess

import pytest

from build_anatomy.ci import baseline, pr
from build_anatomy.ci.compare import target_table, write_comparison
from tests.test_ci import manifest
from build_anatomy.comparison_payload import split_document, join_documents, FILES

NOW = datetime(2026, 12, 27, tzinfo=timezone.utc)
SITE = "https://example.github.io/reports/"


@pytest.fixture
def document(monkeypatch):
    data = {
        "schema_version": 1,
        "metadata": {
            "kind": "package",
            "channel": "dev",
            "status": "success",
            "package": "scipy",
            "repository": "scipy/scipy",
            "source": {"kind": "git", "branch": "main", "sha": "c" * 40},
            "resolved_at": "2026-12-26T00:00:00+00:00",
            "environment": {
                "architecture": "aarch64",
                "system": "Linux",
                "python": "3.15",
            },
            "flags": {"optimization": "3", "debug": False},
        },
        "metrics": {
            "duration": 20,
            "wheel_size_bytes": 10_000_000,
            "targets": [{"name": "x.o", "duration": 3}],
        },
    }

    def fetch(url, **kwargs):
        assert url in [SITE + "scipy/dev/" + name for name in FILES]
        pair = split_document(data)
        return io.BytesIO(json.dumps(pair[FILES.index(url.rsplit("/", 1)[1])]).encode())

    monkeypatch.setattr(baseline, "urlopen", fetch)
    return data


def load():
    return baseline.published_baseline("scipy/scipy", "aarch64", SITE, now=NOW)


def test_snapshot_and_disclaimer(document, tmp_path):
    cached = load()
    assert cached["metadata"] == document["metadata"]
    assert cached["sha"] == "c" * 40
    head = {
        "sha": "a" * 40,
        "status": "success",
        "python": "3.13",
        "metrics": {"wheel_size_bytes": 20_000_000},
    }
    write_comparison(tmp_path, manifest(), {"base": cached, "head": head})
    html = (tmp_path / "index.html").read_text()
    assert "main (cached)" in html and "not rebuilt at the PR target tip" in html
    assert "2026-12-26" in html and "Approximate comparison" in html
    assert 'href="base/index.html"' not in html
    assert "sequentially on the same runner" not in html
    from build_anatomy.ci.comparison_model import make_model

    card = make_model(manifest(), {"base": cached, "head": head})["cards"][-1]
    assert card["base"] == 10_000_000 and card["head"] == 20_000_000
    assert card["delta"] is None
    saved = json.loads((tmp_path / "comparison.json").read_text())
    assert (
        saved["results"]["base"]["metrics"]
        == join_documents(*split_document(document))["metrics"]
    )
    assert saved["results"]["base"]["metadata"] == document["metadata"]


@pytest.mark.parametrize(
    "resolved", ["2026-12-19T23:59:59Z", "2026-12-28T00:00:00Z", "2026-12-26T00:00:00"]
)
def test_reject_stale_future_or_undated_baseline(document, resolved):
    document["metadata"]["resolved_at"] = resolved
    with pytest.raises(ValueError, match="at most 7 days"):
        load()


def test_freshness_boundary(document):
    document["metadata"]["resolved_at"] = "2026-12-20T00:00:00Z"
    assert load()["status"] == "success"


@pytest.mark.parametrize(
    "path,value",
    [
        (("channel",), "release"),
        (("status",), "failed"),
        (("repository",), "other/scipy"),
        (("source", "sha"), "main"),
        (("environment", "architecture"), "x86_64"),
        (("flags", "debug"), True),
    ],
)
def test_reject_unsuitable_baseline(document, path, value):
    record = document["metadata"]
    for key in path[:-1]:
        record = record[key]
    record[path[-1]] = value
    with pytest.raises(ValueError):
        load()


@pytest.mark.parametrize("available", [True, False])
def test_head_only_run_reuses_snapshot_without_building_base(
    document, tmp_path, monkeypatch, available
):
    cached = load()
    calls = []
    monkeypatch.setattr(pr.platform, "machine", lambda: "aarch64")
    resolved = manifest() | dict(
        comparison_mode="target-tip-merge",
        target_ref="main",
        base_tip_sha="b" * 40,
        tested_merge_sha="d" * 40,
        diff_base_sha="b" * 40,
        diff_head_sha="d" * 40,
    )
    monkeypatch.setattr(pr, "resolve", lambda *a: resolved.copy())
    monkeypatch.setattr(pr, "checkout", lambda *a: None)

    def fetch(*args, **kwargs):
        assert args[2] == SITE
        if not available:
            raise OSError("Published report not found")
        return cached

    def docker(command, log):
        calls.append(command)
        log.write_text("Build output\n")
        (log.parent / "metadata.json").write_text(json.dumps({"status": "success"}))
        return 0

    monkeypatch.setattr(pr, "published_baseline", fetch)
    monkeypatch.setattr(pr, "run_logged", docker)
    monkeypatch.setattr(
        pr.subprocess,
        "run",
        lambda command, **kw: subprocess.CompletedProcess(command, 0),
    )
    output = tmp_path / "run"
    assert pr.run("scipy", 123, "aarch64", False, output, reports_url=SITE) == 0
    assert len(calls) == 1 and calls[0][-1].endswith("source-head")
    saved = json.loads((output / "data/comparison.json").read_text())
    assert ("base" in saved["results"]) == available
    if available:
        assert saved["results"]["base"] == cached
        assert saved["metadata"]["baseline_sha"] == cached["sha"]
        assert saved["metadata"]["base_tip_sha"] == resolved["base_tip_sha"]
        assert saved["results"]["head"]["sha"] == resolved["tested_merge_sha"]
    else:
        assert "Published report not found" in saved["metadata"]["baseline_note"]


def test_default_site_url():
    assert baseline.default_site_url("me/reports") == "https://me.github.io/reports/"
    assert baseline.default_site_url("me/me.github.io") == "https://me.github.io/"
    assert baseline.default_site_url(None) == ""


def test_all_targets_remain_available_sorted_by_absolute_duration_change(tmp_path):
    base = [
        {"name": "slow.o", "duration": 10},
        {"name": "tiny.o", "duration": 0.99},
        {"name": "removed.o", "duration": 5},
    ]
    head = [
        {"name": "slow.o", "duration": 0.5},
        {"name": "tiny.o", "duration": 0.1},
        {"name": "added.o", "duration": 20},
        {"name": "boundary.o", "duration": 1},
    ]
    results = {
        label: {"sha": "a" * 40, "status": "success", "metrics": {"targets": rows}}
        for label, rows in (("base", base), ("head", head))
    }
    write_comparison(tmp_path, manifest(), results)
    html = (tmp_path / "index.html").read_text()
    assert "all rows remain available" in html
    assert "tiny.o" in html
    names = ["added.o", "slow.o", "removed.o", "boundary.o"]
    assert [html.index(name) for name in names] == sorted(
        html.index(name) for name in names
    )
    assert json.loads((tmp_path / "comparison.json").read_text())["results"] == results


def test_match_only_python_version_and_preserve_ambiguities():
    a = "mod.cpython-315-aarch64-linux-gnu.so.p/file.cpp.o"
    b = a.replace("315", "313")
    fields = [("duration", "Duration", 1)]
    html = target_table(
        [{"name": a, "duration": 10}],
        [{"name": b, "duration": 5}],
        fields,
        "name",
        match_python_versions=True,
    )
    assert "(added)" not in html and "(removed)" not in html
    assert a in html and b in html  # Original names retained in tooltip.
    assert "-50.0%" in html
    html = target_table(
        [{"name": a, "duration": 10}, {"name": b, "duration": 8}],
        [{"name": b, "duration": 5}],
        fields,
        "name",
        match_python_versions=True,
    )
    assert "(removed)" in html and "-37.5%" in html


@pytest.mark.parametrize("verified", [True, False])
def test_real_package_writer_to_baseline(document, tmp_path, monkeypatch, verified):
    from build_anatomy.ci import packages, analysis, artifacts

    metadata = dict(document["metadata"], version="1.18.1")
    metadata["flags"] = (
        {
            "optimization": "3",
            "debug": False,
            "target_overrides": {"/private/source.c": "-O2"},
        }
        if verified
        else {}
    )
    (tmp_path / "metadata.json").write_text(json.dumps(metadata))

    def analyze(*args, **kwargs):
        (tmp_path / "report/site").mkdir(parents=True)
        return document["metrics"]

    monkeypatch.setattr(analysis, "analyze_run", analyze)
    monkeypatch.setattr(
        artifacts, "collect_data", lambda *a: (tmp_path / "data").mkdir()
    )
    packages.report(tmp_path)
    public = {name: (tmp_path / "report/site" / name).read_bytes() for name in FILES}
    assert all(b"/private/source.c" not in b for b in public.values())
    monkeypatch.setattr(
        baseline, "urlopen", lambda url, **k: io.BytesIO(public[url.rsplit("/", 1)[1]])
    )
    if verified:
        assert load()["sha"] == metadata["source"]["sha"]
    else:
        with pytest.raises(ValueError, match="release build"):
            load()
