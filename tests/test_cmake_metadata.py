"""Saved-reply tests are offline and need neither CMake nor compilers."""

import json
from pathlib import Path
import shutil

import pytest
from ninja_buildalyzer.buildsystems import read_metadata
from ninja_buildalyzer.profiles import resolve_profile


@pytest.fixture
def replies(tmp_path):
    root = tmp_path / "moved build"
    shutil.copytree(
        Path(__file__).parent / "fixtures/cmake-replies", root / ".cmake/api/v1/reply"
    )
    return root


def test_saved_roots_targets_and_whitelist(replies):
    data = read_metadata(replies)
    assert data.build_system == "cmake"
    assert data.paths.build == "/recorded/build space"
    assert data.project_name == "native_probe"
    assert data.project_version == "1.2.3"
    targets = {t.name: t for t in data.targets}
    assert targets["shared_objects"].outputs == [
        "CMakeFiles/shared_objects.dir/common.cpp.o"
    ]
    assert targets["left"].outputs != targets["right"].outputs
    assert targets["probe"].install_paths == ["/usr/local/bin"]
    assert targets["probe"].defined_in == "/recorded/source/CMakeLists.txt"
    assert targets["shared_objects"].id in targets["probe"].dependencies
    assert (
        targets["shared_objects"].compile_groups[0]["includes"][0]["path"]
        == "/recorded/build space"
    )
    assert resolve_profile("auto", data) == "cmake"
    with pytest.raises(ValueError, match="contradicts"):
        read_metadata(replies, "meson-python")


def test_cache_only_and_unsupported_generator(tmp_path):
    cache = tmp_path / "CMakeCache.txt"
    cache.write_text(
        "CMAKE_GENERATOR:INTERNAL=Ninja\nCMAKE_PROJECT_NAME:STATIC=demo\nSECRET:STRING=do-not-export\n"
    )
    data = read_metadata(tmp_path)
    assert data.project_name == "demo"
    assert not data.targets_available
    assert any("next configure" in n for n in data.notes)
    assert "do-not-export" not in repr(data)
    cache.write_text("CMAKE_GENERATOR:INTERNAL=Ninja Multi-Config\n")
    with pytest.raises(ValueError, match="unsupported"):
        read_metadata(tmp_path)


@pytest.mark.parametrize("bad", ["{", '{"objects": []}'])
def test_current_index_never_uses_older_replies(replies, bad):
    (replies / ".cmake/api/v1/reply/index-9999.json").write_text(bad)
    data = read_metadata(replies)
    assert not data.targets_available
    assert data.notes


@pytest.mark.parametrize("change", ["missing", "escape", "version", "truncated"])
def test_partial_reply(replies, change):
    directory = replies / ".cmake/api/v1/reply"
    index_path = next(directory.glob("index-*"))
    index = json.loads(index_path.read_text())
    codemodel = next(o for o in index["objects"] if o["kind"] == "codemodel")
    if change == "missing":
        (directory / codemodel["jsonFile"]).unlink()
    elif change == "escape":
        codemodel["jsonFile"] = "../../../../outside.json"
    elif change == "version":
        codemodel["version"]["major"] = 999
    else:
        (directory / codemodel["jsonFile"]).write_text("{")
    index_path.write_text(json.dumps(index))
    data = read_metadata(replies)
    assert not data.targets_available
    assert data.notes


def test_missing_target_keeps_remaining_targets(replies):
    next((replies / ".cmake/api/v1/reply").glob("target-probe-*")).unlink()
    data = read_metadata(replies)
    assert data.targets_available
    assert len(data.targets) == 6
    assert any("probe" in n for n in data.notes)


def test_failed_new_configuration_does_not_use_stale_reply(replies):
    (replies / ".cmake/api/v1/reply/error-9999.json").write_text("{}")
    data = read_metadata(replies)
    assert not data.targets_available
    assert any("configure failed" in note for note in data.notes)


@pytest.mark.parametrize(
    "kind,key,value",
    [
        ("index", "objects", None),
        ("toolchains", "toolchains", [None]),
        ("cache", "entries", None),
        ("codemodel", "configurations", [None]),
        ("target-probe", "artifacts", [None]),
    ],
)
def test_malformed_optional_metadata_is_not_fatal(replies, kind, key, value):
    directory = replies / ".cmake/api/v1/reply"
    path = next(directory.glob(kind + "-*.json"))
    data = json.loads(path.read_text())
    data[key] = value
    path.write_text(json.dumps(data))
    result = read_metadata(replies)
    assert result.notes


def test_reply_symlink_cannot_escape_directory(replies, tmp_path):
    directory = replies / ".cmake/api/v1/reply"
    target = next(directory.glob("target-probe-*"))
    outside = tmp_path / "outside.json"
    outside.write_bytes(target.read_bytes())
    target.unlink()
    target.symlink_to(outside)
    result = read_metadata(replies)
    assert any("escapes" in n for n in result.notes)
    assert not any(t.name == "probe" for t in result.targets)


def test_fragment_presentation_keeps_order_and_invocations_distinct(replies):
    from ninja_buildalyzer.target_settings import render_target_settings

    data = read_metadata(replies)
    target = next(t for t in data.targets if t.name == "shared_objects")
    group = target.compile_groups[0]
    group["fragments"] = [
        {"fragment": "-O3"},
        {"fragment": "-O1"},
        {"fragment": "-Wextra"},
    ]
    group["invocations"] = [
        {
            "directory": "/recorded/build space",
            "command": "c++ -O3 -O1 -c common.cpp -o actual.o",
        }
    ]
    text = render_target_settings(
        dict(target=target.settings(), dependencies=[], notes=[])
    )
    assert "GNU" in text
    assert text.index("-O3") < text.index("-O1") < text.index("-Wextra")
    assert "Configured CMake fragments" in text
    assert "Recorded invocations" in text
    assert "actual.o" in text
    assert text.count("**Flags**") == 1
    assert "compiler-flags" in text
