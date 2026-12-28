"""Component navigation and grouping retain complete, non-additive exposure."""

from copy import deepcopy
import json
from pathlib import Path

import pytest
from click.testing import CliRunner

from build_anatomy.cli import main
from build_anatomy.header_components import (
    group_components,
    component_payload,
)
from build_anatomy.config import load_config
from build_anatomy.header_exposure import HeaderPaths
from build_anatomy.header_page import render_headers, render_component
from build_anatomy.site_generator import generate_docs_directory
from tests.test_header_exposure import analyze, measured


def data_with_components(root):
    paths = [
        *[f"/env/include/python3.14/api{i}.h" for i in range(6)],
        *[f"subprojects/highs/include/h{i}.h" for i in range(6)],
        *[f"project/spatial/h{i}.h" for i in range(6)],
        "project/tiny/lone.h",
        "root.h",
    ]
    return analyze(
        root,
        "build a.o: cc a.cpp\nbuild b.o: cc b.cpp\n",
        {"a.o": paths, "b.o": paths[6:12]},
        [measured(["a.o"], 10, 8), measured(["b.o"], 20, 16)],
    )


def test_component_partition_and_union(tmp_path):
    data = data_with_components(tmp_path)
    groups = {c["name"]: c for c in data["components"]}
    assert set(groups) == {"CPython C API", "HiGHS", "project/spatial", "Other"}
    assert groups["HiGHS"]["category"] == "subproject"
    assert groups["CPython C API"]["category"] == "external"
    assert groups["HiGHS"]["headers"] == 6
    assert groups["HiGHS"]["cpu_s"] == 24  # Six headers do not multiply work.
    assert groups["Other"]["headers"] == 2
    assert groups["Other"]["cpu_s"] == 8
    all_ids = [i for c in groups.values() for i in c["header_ids"]]
    assert sorted(all_ids) == list(range(len(data["headers"])))
    assert len(set(all_ids)) == len(all_ids)
    assert "header-data" not in render_headers(data)
    assert "Inspect individual headers" in render_component(
        data, groups["CPython C API"]
    )
    assert "Inspect individual headers" not in render_component(data, groups["HiGHS"])


def test_explicit_groups_precede_inference_and_do_not_change_evidence(tmp_path):
    data = data_with_components(tmp_path)
    before = deepcopy(data["headers"])
    group_components(
        data,
        {
            "min_headers": 100,
            "groups": [
                {"name": "One header", "patterns": ["build:project/spatial/h0.h"]},
                {"name": "Spatial", "patterns": ["build:project/spatial/*"]},
            ],
        },
    )
    groups = {c["name"]: c for c in data["components"]}
    assert set(groups) == {"One header", "Spatial", "Other"}
    assert groups["One header"]["headers"] == 1
    assert groups["Spatial"]["headers"] == 5
    assert data["headers"] == before
    assert groups["Other"]["cpu_s"] == 24


def test_duplicate_vendor_names_and_generated_headers_stay_identifiable(tmp_path):
    data = analyze(
        tmp_path,
        "build a.o: cc a.cpp\n",
        {
            "a.o": [
                "subprojects/highs/include/x.h",
                "subprojects/highs/HConfig.h",
                "nested/vendor/highs/include/y.h",
            ]
        },
    )
    group_components(data, {"min_headers": 1})
    groups = data["components"]
    assert len(groups) == 2
    assert len({c["filename"] for c in groups}) == 2
    assert all("highs" in c["name"].lower() for c in groups)
    assert all("(" in c["name"] for c in groups)
    assert sorted(c["headers"] for c in groups) == [1, 2]


def test_component_payload_only_contains_its_own_units_and_headers(tmp_path):
    data = analyze(
        tmp_path,
        "build a.o: cc a.cpp\nbuild b.o: cc b.cpp\n",
        {"a.o": ["one/a.h"], "b.o": ["two/b.h"]},
    )
    group_components(data, {"min_headers": 1})
    for component in data["components"]:
        payload = component_payload(data, component)
        assert len(payload["headers"]) == len(payload["units"]) == 1
        assert payload["headers"][0]["unit_ids"] == [0]
        assert payload["units"][0] == data["units"][component["unit_ids"][0]]


def test_source_and_generated_vendor_headers_share_a_component(tmp_path):
    (tmp_path / "meson-info").mkdir()
    (tmp_path / "meson-info/meson-info.json").write_text(
        json.dumps({"directories": {"source": "/src", "build": str(tmp_path)}})
    )
    data = analyze(
        tmp_path,
        "build a.o: cc a.cpp\n",
        {
            "a.o": [
                "/src/subprojects/highs/x.h",
                "subprojects/highs/HConfig.h",
            ]
        },
    )
    group_components(data, {"min_headers": 1})
    assert len(data["components"]) == 1
    assert data["components"][0]["name"] == "HiGHS"
    assert data["components"][0]["headers"] == 2


def test_installed_dependencies_inside_checkout_are_not_project_code(tmp_path):
    (tmp_path / "meson-info").mkdir()
    (tmp_path / "meson-info/meson-info.json").write_text(
        json.dumps({"directories": {"source": "/src", "build": "/src/build"}})
    )
    paths = HeaderPaths(tmp_path)
    for path, group in [
        (
            "/src/.pixi/envs/dev/lib/python3.14/site-packages/pythran/pythonic/include/numpy/array.hpp",
            "Pythran",
        ),
        ("/src/.venv/lib/python3.14/site-packages/anotherpkg/native.hpp", "anotherpkg"),
    ]:
        header = paths.describe(path)
        assert header["kind"] == "dependency"
        assert header["dependency"] == group
        assert not header["key"].startswith("source:")


def test_page_filenames_escape_names_and_stale_pages_are_removed(tmp_path):
    data = data_with_components(tmp_path)
    from build_anatomy.report import BuildReport

    report = BuildReport(header_exposure=data)
    docs = generate_docs_directory(report, tmp_path / "report")
    old_paths = set((docs / "headers").glob("*.md"))
    (docs / "headers/handwritten.md").write_text("keep")
    group_components(
        data, {"groups": [{"name": "../../<img src=x>", "patterns": ["*"]}]}
    )
    docs = generate_docs_directory(report, tmp_path / "report")
    assert not any(p.exists() for p in old_paths)
    assert (docs / "headers/handwritten.md").read_text() == "keep"
    component = data["components"][0]
    assert Path(component["filename"]).parent == Path("headers")
    assert "<img src=x>" not in render_component(data, component)
    assert (docs / (component["filename"] + ".md")).exists()


@pytest.mark.parametrize(
    "content",
    [
        "min_headers = 0",
        "min_headers = true",
        "unknown = 3",
        'groups = ["a"]',
        '[[groups]]\nname = "a"\npatterns = []',
        '[[groups]]\nname = "a"\npatterns = ["*"]\ncategory = "bad"',
        '[[groups]]\nname = "a"\npatterns = ["*"]\ncategory = ["project"]',
        '[[groups]]\nname = "a"\npatterns = ["*"]\n[[groups]]\nname = "a"\npatterns = ["*"]',
    ],
)
def test_invalid_config_is_rejected(tmp_path, content):
    config = tmp_path / "build_anatomy.toml"
    config.write_text(
        "[headers]\n" + content.replace("[[groups]]", "[[headers.groups]]")
    )
    with pytest.raises(ValueError):
        load_config(config)
    result = CliRunner().invoke(
        main, ["report", str(tmp_path), "--config", str(config)]
    )
    assert result.exit_code == 1
    assert "Cannot load configuration" in result.output


def test_cli_applies_group_config(tmp_path, monkeypatch):
    data = data_with_components(tmp_path)
    config = tmp_path / "build_anatomy.toml"
    config.write_text('[[headers.groups]]\nname = "All headers"\npatterns = ["*"]\n')
    from build_anatomy.analysis import BuildAnalysis

    report = BuildAnalysis(header_exposure=data)
    monkeypatch.setattr(
        "build_anatomy.analysis.analyze_observations", lambda **kwargs: report
    )
    seen = []

    def generate(report, output, **kwargs):
        seen.extend(report.header_exposure["components"])
        return output / "site"

    monkeypatch.setattr("build_anatomy.site_generator.generate_site", generate)
    result = CliRunner().invoke(
        main, ["report", str(tmp_path), "--no-graph", "--config", str(config)]
    )
    assert result.exit_code == 0, result.output
    assert [c["name"] for c in seen] == ["All headers"]
