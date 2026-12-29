"""Compatibility with saved packaging metadata."""

from pathlib import Path
import shutil

from build_anatomy.buildsystems.cmake import read_metadata
from build_anatomy.ci.artifacts import archive_build


def test_pre_rename_archive_and_current_sidecar(tmp_path):
    fixture = Path(__file__).parent / "fixtures"
    shutil.copytree(fixture / "cmake-replies", tmp_path / ".cmake/api/v1/reply")
    shutil.copytree(fixture / "pre-rename", tmp_path, dirs_exist_ok=True)
    old = read_metadata(tmp_path)
    assert old.packaging["profile"] == "scikit-build-core"
    assert old.packaging["python_exports"] == {"libplugin.so": ["PyInit_plugin"]}
    archive_build(tmp_path, tmp_path / "archive")
    assert read_metadata(tmp_path / "archive").packaging == old.packaging
    (tmp_path / "build-anatomy-packaging.json").write_text('{"profile":"cmake"}')
    assert read_metadata(tmp_path).packaging["profile"] == "cmake"
