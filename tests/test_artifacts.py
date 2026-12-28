from dataclasses import asdict
import os
import zipfile

from build_anatomy.build_metadata import BuildMetadata, BuildPaths, NativeTarget
from build_anatomy.model import Action
from build_anatomy.model.artifacts import Artifact, collect_artifacts
from build_anatomy.storage import validate_document


def test_original_sizes_aliases_missing_and_exact_installs(tmp_path):
    (tmp_path / "a").mkdir()
    (tmp_path / "b").mkdir()
    (tmp_path / "a/mod.so").write_bytes(b"original-debug-info" * 10)
    (tmp_path / "b/mod.so").write_bytes(b"other")
    os.link(tmp_path / "a/mod.so", tmp_path / "alias.so")
    meta = BuildMetadata(
        BuildPaths(str(tmp_path), str(tmp_path)),
        targets=[
            NativeTarget("one", "mod", "shared module", ["a/mod.so", "alias.so"]),
            NativeTarget("two", "mod", "shared module", ["b/mod.so", "missing.so"]),
        ],
        install_rules=[{"output": "a/mod.so", "destination": "pkg/mod.so"}],
    )
    actions = [Action("link", outputs=["a/mod.so", "alias.so"])]
    wheel = tmp_path / "test.whl"
    with zipfile.ZipFile(wheel, "w", compression=zipfile.ZIP_DEFLATED) as z:
        z.writestr("pkg/mod.so", b"stripped")
    artifacts = collect_artifacts(meta, actions, wheel)
    by_path = {a.path: a for a in artifacts}
    assert by_path["a/mod.so"].file_bytes == 190
    assert by_path["alias.so"].alias_of == by_path["a/mod.so"].id
    assert by_path["missing.so"].file_bytes is None
    assert by_path["pkg/mod.so"].file_bytes == 8
    assert by_path["pkg/mod.so"].derived_from == [by_path["a/mod.so"].id]
    assert by_path["pkg/mod.so"].container_id == "wheel"
    for record in artifacts:
        validate_document("artifact", asdict(record))
    for target in meta.targets:
        validate_document("target", asdict(target))
    (tmp_path / "a/mod.so").write_bytes(b"new")
    assert by_path["a/mod.so"].file_bytes == 190


def test_per_artifact_analysis_is_stage_specific():
    artifact = Artifact(
        "stripped",
        "pkg/mod.so",
        stage="stripped-output",
        derived_from=["original"],
        extensions={
            "bloaty.sections/1": {
                "producer": "synthetic-fixture",
                "data": {
                    "sections": [
                        {"name": ".text", "file_bytes": 100, "vm_bytes": 100},
                        {"name": ".bss", "file_bytes": 0, "vm_bytes": 4096},
                    ]
                },
            }
        },
    )
    validate_document("artifact", asdict(artifact))
    assert (
        artifact.extensions["bloaty.sections/1"]["data"]["sections"][1]["file_bytes"]
        == 0
    )


def test_size_analysis_uses_observations_after_cleanup(tmp_path):
    from build_anatomy.native_targets import analyze_targets
    from build_anatomy.model.artifacts import output_measurements
    from build_anatomy.profiles import project_extensions

    binary = tmp_path / "pkg.cpython-313-aarch64-linux-gnu.so"
    binary.write_bytes(b"original" * 50)
    target = NativeTarget("mod", "pkg", "shared module", [binary.name], installed=True)
    meta = BuildMetadata(
        BuildPaths(str(tmp_path), str(tmp_path)),
        targets=[target],
        targets_available=True,
    )
    outputs = output_measurements(collect_artifacts(meta, []))
    binary.unlink()
    native = analyze_targets(meta, None, [], outputs=outputs)
    assert native["targets"][0]["size_bytes"] == 400
    extensions = project_extensions(
        meta, native, None, None, tmp_path, "meson-python", outputs=outputs
    )
    assert extensions[0]["file_size_mb"] * 2**20 == 400
