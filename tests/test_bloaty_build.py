"""Artifact enrichment does not mutate identity or follow external products."""

from types import SimpleNamespace
import os

from build_anatomy.analyzers.capture import enrich_run
from build_anatomy.analyzers.presentation import build_view
from build_anatomy.build_metadata import BuildMetadata, BuildPaths, NativeTarget
from build_anatomy.model.artifacts import Artifact
from tests.test_bloaty_capture import FakeRunner, elf_bytes


def test_aliases_missing_intermediates_and_escaping_symlinks(tmp_path):
    root = tmp_path / "build"
    root.mkdir()
    binary = root / "program"
    binary.write_bytes(elf_bytes())
    os.link(binary, root / "alias")
    external = tmp_path / "outside"
    external.write_bytes(elf_bytes())
    (root / "escaping").symlink_to(external)
    targets = [
        NativeTarget("exe", "program", "executable", ["program", "alias"]),
        NativeTarget("module", "module", "shared module", ["missing", "escaping"]),
        NativeTarget("static", "archive", "static library", ["lib.a"]),
    ]
    metadata = BuildMetadata(BuildPaths(str(root), str(root)), targets=targets)
    artifacts = [
        Artifact("one", "program", targets=["exe"], file_bytes=80),
        Artifact("two", "alias", targets=["exe"], file_bytes=80, alias_of="one"),
        Artifact("three", "missing", targets=["module"]),
        Artifact("four", "escaping", targets=["module"], file_bytes=80),
        Artifact("five", "lib.a", targets=["static"]),
        Artifact("six", "object.o"),
    ]
    run = SimpleNamespace(artifacts=artifacts, targets=targets)
    runner = FakeRunner()
    enrich_run(run, metadata, None, SimpleNamespace(runner=lambda **kwargs: runner))
    assert len(runner.paths) == 1
    assert not artifacts[-1].extensions and not artifacts[-2].extensions
    view = build_view(run)
    assert len(view["records"]) == 3
    assert view["groups"][0]["coverage"]["analyzed_files"] == 1
    assert {r["sections"]["reason"] for r in view["records"]} == {
        None,
        "outside_build_root",
        "missing_build_output",
    }
    assert view["output_links"]["alias"] == view["output_links"]["program"]
