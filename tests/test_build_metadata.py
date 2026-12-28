"""Configured targets remain usable without Meson, sources or built outputs."""

import json
from pathlib import Path

from build_anatomy.build_metadata import BuildMetadata, BuildPaths, NativeTarget
from build_anatomy.buildsystems.meson import read_metadata
from build_anatomy.header_exposure import HeaderPaths
from build_anatomy.report import BuildReport
from build_anatomy.target_settings import TargetSettings


def test_relocated_metadata_preserves_roots_groups_and_installation(tmp_path):
    info = tmp_path / "meson-info"
    info.mkdir()
    (info / "meson-info.json").write_text(
        json.dumps({"directories": {"source": "/old/source", "build": "/old/build"}})
    )
    (info / "intro-targets.json").write_text(
        json.dumps(
            [
                dict(
                    id="a",
                    name="same",
                    type="shared module",
                    installed=True,
                    filename=["/old/build/a.so", "a.debug"],
                    target_sources=[
                        dict(
                            compiler=["c++"],
                            parameters=["-O3", "-O1"],
                            sources=["/old/source/a.cpp"],
                        )
                    ],
                ),
                dict(
                    id="b",
                    name="same",
                    type="executable",
                    filename=[str(tmp_path / "b")],
                ),
            ]
        )
    )
    (info / "intro-installed.json").write_text(
        json.dumps({"/old/build/a.so": "/usr/lib/a.so"})
    )
    data = read_metadata(tmp_path)
    assert [t.outputs for t in data.targets] == [["a.so", "a.debug"], ["b"]]
    assert data.targets[0].install_paths == ["/usr/lib/a.so"]
    paths = HeaderPaths(tmp_path, data)
    assert paths.describe("/old/source/a.h")["key"] == "source:a.h"
    assert paths.absolute(str(tmp_path / "a.so")) == "/old/build/a.so"
    assert data.paths.local_file("/old/build/a.so") == tmp_path / "a.so"
    assert TargetSettings(tmp_path, metadata=data).for_target("a.so")["target"][
        "compile_groups"
    ][0]["parameters"] == ["-O3", "-O1"]


def test_missing_and_malformed_optional_metadata(tmp_path):
    assert read_metadata(tmp_path).build_system is None
    info = tmp_path / "meson-info"
    info.mkdir()
    (info / "intro-targets.json").write_text('[null, {"filename": [false]}]')
    (info / "intro-machines.json").write_text("[")
    data = read_metadata(tmp_path)
    assert data.targets == []
    assert len(data.notes) == 3
    assert data.build_system == "meson"


def test_constructed_metadata_drives_reports_and_ambiguous_settings(tmp_path):
    data = BuildMetadata(
        BuildPaths(str(tmp_path), "/build", "/source"),
        project_name="Native",
        targets_available=True,
    )
    data.targets = [
        NativeTarget("one", "same", "executable", ["a"]),
        NativeTarget("two", "same", "custom", ["a"]),
    ]
    report = BuildReport.from_analysis(metadata=data)
    assert report.project_name == "Native"
    settings = TargetSettings(None, metadata=data).for_target("a")
    assert settings["target"] is None
    assert "ambiguous" in settings["notes"][0]


def test_snapshot_reads_each_introspection_file_once(tmp_path, monkeypatch):
    from build_anatomy.pipeline import BuildInputs, read_inputs, analyze
    from tests.test_target_settings import settings_fixture

    settings_fixture(tmp_path)
    counts = {}
    original = Path.read_text

    def read(path, *args, **kwargs):
        if path.parent.name == "meson-info":
            counts[path.name] = counts.get(path.name, 0) + 1
        return original(path, *args, **kwargs)

    monkeypatch.setattr(Path, "read_text", read)
    snapshot = read_inputs(BuildInputs(tmp_path))
    report = analyze(snapshot)
    TargetSettings(tmp_path, snapshot.ninja, report.metadata)
    assert counts == {"intro-targets.json": 1}
