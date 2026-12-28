"""Exact installed-module identity, independent of the local Python ABI."""

from pathlib import Path

from ninja_buildalyzer.build_metadata import BuildMetadata, BuildPaths, NativeTarget
from ninja_buildalyzer.profiles import resolve_profile, project_extensions
from ninja_buildalyzer.python_artifacts import read_install_rules, installed_key


def test_renamed_component_and_untagged_module_mapping(tmp_path):
    meta = BuildMetadata(
        BuildPaths(str(tmp_path), "/original/build", "/original/src"),
        build_system="cmake",
        configuration={"install_prefix": "/tmp/wheel/platlib"},
        targets_available=True,
    )
    meta.targets = [
        NativeTarget(n, n, "shared module", [o])
        for n, o in [
            ("a", "a/core.abi3.so"),
            ("b", "b/core.abi3.so"),
            ("hidden", "hidden.abi3.so"),
            ("plain", "plain.so"),
            ("plugin", "libplugin.so"),
        ]
    ]
    meta.packaging = {
        "python_exports": {"plain.so": ["PyInit_renamed"], "libplugin.so": []}
    }
    directory = {
        "installers": [
            dict(
                type="target",
                destination=dest,
                component=component,
                paths=[{"from": output, "to": name}],
            )
            for dest, output, name, component in [
                ("pkg_a", "a/core.abi3.so", "core.abi3.so", "python"),
                ("pkg_b", "b/core.abi3.so", "core.abi3.so", "python"),
                ("pkg_a", "plain.so", "renamed.so", "python"),
                ("pkg_a", "hidden.abi3.so", "hidden.abi3.so", "excluded"),
                ("pkg_a", "libplugin.so", "libplugin.so", "python"),
            ]
        ]
    }
    (tmp_path / "install_manifest_python.txt").write_text(
        "\n".join(
            "/tmp/wheel/platlib/" + p
            for p in [
                "pkg_a/core.abi3.so",
                "pkg_b/core.abi3.so",
                "pkg_a/renamed.so",
                "pkg_a/libplugin.so",
            ]
        )
    )
    read_install_rules(
        meta, {"directories": [{"jsonFile": "dir.json"}]}, lambda _: directory
    )
    wheel = {
        "files": [
            {"path": p}
            for p in [
                "pkg_a/core.abi3.so",
                "pkg_b/core.abi3.so",
                "distribution.data/platlib/pkg_a/renamed.so",
                "pkg_a/libplugin.so",
                "missing/core.abi3.so",
            ]
        ]
    }
    result = project_extensions(
        meta, None, None, None, tmp_path, "scikit-build-core", wheel_contents=wheel
    )
    assert {x["name"] for x in result} == {"pkg_a.core", "pkg_b.core", "pkg_a.renamed"}
    assert {x["path"] for x in result} == {
        "a/core.abi3.so",
        "b/core.abi3.so",
        "plain.so",
    }
    assert any("missing/core.abi3.so" in n for n in meta.notes)
    assert any("libplugin.so" in n for n in meta.notes)
    assert not project_extensions(
        meta, None, None, None, tmp_path, "cmake", wheel_contents=wheel
    )
    assert (
        resolve_profile("auto", meta, wheel=Path("package.whl")) == "scikit-build-core"
    )


def test_native_module_is_not_python_evidence(tmp_path):
    meta = BuildMetadata(
        BuildPaths(str(tmp_path), str(tmp_path)),
        build_system="cmake",
        targets=[NativeTarget("plugin", "plugin", "shared module", ["plugin.so"])],
    )
    assert resolve_profile("auto", meta) == "cmake"
    meta.packaging = {"profile": "scikit-build-core"}
    assert resolve_profile("auto", meta) == "scikit-build-core"
    assert resolve_profile("cmake", meta) == "cmake"


def test_staging_prefix_does_not_remove_package():
    assert (
        installed_key(
            "/tmp/stage/pkg/sub/mod.so",
            {"platlib": "/tmp/stage", "install_prefix": "/tmp/stage/pkg"},
        )
        == "pkg/sub/mod.so"
    )
    assert (
        installed_key("/usr/lib/python3.13/site-packages/pkg/mod.so", {})
        == "pkg/mod.so"
    )
    assert installed_key("/unrelated/lib/mod.so", {}) is None


def test_ambiguous_installed_path_is_not_attributed(tmp_path):
    meta = BuildMetadata(
        BuildPaths(str(tmp_path), str(tmp_path)),
        build_system="cmake",
        configuration={"install_prefix": "/stage"},
    )
    meta.targets = [
        NativeTarget(n, n, "shared module", [n + ".abi3.so"]) for n in ("a", "b")
    ]
    meta.install_rules = [
        {"output": n + ".abi3.so", "destination": "/stage/pkg/core.abi3.so"}
        for n in ("a", "b")
    ]
    result = project_extensions(
        meta,
        None,
        None,
        None,
        tmp_path,
        "scikit-build-core",
        wheel_contents={"files": [{"path": "pkg/core.abi3.so"}]},
    )
    assert result == []
    assert any("ambiguous" in n for n in meta.notes)


def test_missing_file_api_retains_ninja_timing(tmp_path):
    from ninja_buildalyzer.pipeline import BuildInputs, read_inputs, analyze

    (tmp_path / "CMakeCache.txt").write_text("CMAKE_GENERATOR:INTERNAL=Ninja\n")
    (tmp_path / "build.ninja").write_text(
        "rule cc\n  command = cc\nbuild pkg/core.abi3.so: cc\n"
    )
    (tmp_path / ".ninja_log").write_text(
        "# ninja log v5\n0\t500\t1\tpkg/core.abi3.so\t123\n"
    )
    result = analyze(read_inputs(BuildInputs(tmp_path, profile="scikit-build-core")))
    assert result.extension_modules[0]["cumulative_time"] == 0.5
    assert any("metadata is incomplete" in n for n in result.metadata.notes)
