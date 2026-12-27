"""Wheel accounting must be disjoint, complete, and independent of installation."""

import json
import zipfile

import pytest

from ninja_buildalyzer.package_size import render_package_size
from ninja_buildalyzer.report import BuildReport
from ninja_buildalyzer.site_generator import generate_docs_directory
from ninja_buildalyzer.wheel_size import analyze_wheel, category


@pytest.mark.parametrize(
    "path,expected",
    [
        ("pkg/tests/large.so", "tests"),
        ("pkg/tests/data/fixture.npz", "tests"),
        ("pkg/testing/helpers.py", "tests"),
        ("pkg/conftest.py", "tests"),
        ("pkg/_test_internal.cpython-315-aarch64-linux-gnu.so", "tests"),
        ("pkg/_multiarray_tests.cpython-315-aarch64-linux-gnu.so", "tests"),
        ("pkg/core.py", "python"),
        ("pkg/core.pyi", "python"),
        ("pkg/__pycache__/core.cpython-315.pyc", "python"),
        ("pkg/core.cpython-315-aarch64-linux-gnu.so", "binary"),
        ("pkg/core.cp313-win_amd64.pyd", "binary"),
        ("pkg.libs/libblas.so.0", "binary"),
        ("pkg/.dylibs/libblas.dylib", "binary"),
        ("pkg/include/core.hpp", "remainder"),
        ("pkg/core.pyx", "remainder"),
        ("pkg/py.typed", "remainder"),
        ("pkg/unknown.format", "remainder"),
        ("pkg/resources/table", "data"),
        ("pkg/dataset.npy", "data"),
        ("pkg-1.dist-info/licenses/LICENSE.txt", "remainder"),
        ("pkg-1.dist-info/direct_url.json", "remainder"),
        ("pkg-1.data/purelib/pkg/core.py", "python"),
        ("pkg-1.data/platlib/pkg/core.pyd", "binary"),
        ("pkg-1.data/data/share/resource", "data"),
        ("pkg-1.data/data/tests/fixture.txt", "tests"),
        ("pkg-1.data/scripts/run.py", "remainder"),
    ],
)
def test_categories(path, expected):
    assert category(path) == expected


@pytest.fixture
def wheel(tmp_path):
    path = tmp_path / "example-1-py3-none-any.whl"
    with zipfile.ZipFile(path, "w", compression=zipfile.ZIP_DEFLATED) as archive:
        archive.comment = b"Archive comment counts towards download bytes only"
        archive.writestr("example/", "")
        archive.writestr("example/large.so", b"a" * 10_000)
        archive.writestr("example.libs/libblas.so.0", b"b" * 20_000)
        archive.writestr("example/small.so", b"c" * 100)
        archive.writestr("example/tests/_test.so", b"d" * 30_000)
        archive.writestr("example/tests/data/fixture.npz", b"e" * 200)
        archive.writestr("example/core.py", "# Python\n" * 200)
        archive.writestr("example/types.pyi", "# Type hints\n" * 10)
        archive.writestr(
            "example/data/table.dat", b"f" * 500, compress_type=zipfile.ZIP_STORED
        )
        archive.writestr("example/include/core.h", "/* header */")
        archive.writestr("example-1.dist-info/METADATA", "Name: example\n")
    return path


def test_accounting_uses_directory_only_and_includes_overhead(wheel, monkeypatch):
    with zipfile.ZipFile(wheel) as archive:
        members = [info for info in archive.infolist() if not info.is_dir()]

    def no_decompression(*args, **kwargs):
        pytest.fail("Size analysis must not read or extract wheel members")

    monkeypatch.setattr(zipfile.ZipFile, "open", no_decompression)
    data = analyze_wheel(wheel, top_binaries=2)
    assert data["wheel_bytes"] == wheel.stat().st_size
    assert data["installed_bytes"] == sum(info.file_size for info in members)
    assert data["file_count"] == len(members)
    for metric in ("wheel_bytes", "installed_bytes", "file_count"):
        assert sum(group[metric] for group in data["groups"]) == data[metric]
    assert data["archive_overhead_bytes"] == wheel.stat().st_size - sum(
        info.compress_size for info in members
    )
    assert data["archive_overhead_bytes"] > 0
    groups = {group["label"]: group for group in data["groups"]}
    assert {
        group["label"] for group in data["groups"] if group["kind"] == "binary"
    } == {"example/large.so", "example.libs/libblas.so.0"}
    assert groups["Test suite"]["installed_bytes"] == 30_200
    assert groups["Test suite"]["file_count"] == 2
    assert groups["Python code"]["file_count"] == 2
    assert groups["Data files"]["installed_bytes"] == 500
    remainder = [file for file in data["files"] if file["group"] == "remainder"]
    assert (
        groups["Remainder"]["wheel_bytes"]
        == sum(file["wheel_bytes"] for file in remainder)
        + data["archive_overhead_bytes"]
    )
    assert groups["Remainder"]["file_count"] == 3


def test_page_groups_files_and_exports_full_accounting(wheel, tmp_path):
    report = BuildReport.from_analysis(wheel_path=wheel)
    docs = generate_docs_directory(report, tmp_path / "report")
    text = (docs / "package_size.md").read_text()
    assert 'id="size-tests"' in text and 'id="size-python"' in text
    assert "fixture.npz" not in text and "core.py" not in text
    assert "example/large.so" in text
    assert "entry-point scripts" in text
    assert "package_size.html" in (docs / "index.md").read_text()
    assert json.loads((docs / "wheel-size.json").read_text()) == report.wheel_contents


def test_empty_wheel_and_missing_wheel(tmp_path):
    path = tmp_path / "empty.whl"
    with zipfile.ZipFile(path, "w"):
        pass
    data = analyze_wheel(path)
    assert data["installed_bytes"] == 0
    assert data["groups"][0]["wheel_bytes"] == path.stat().st_size
    assert "0.0 MB" in render_package_size(data)
    assert "No wheel supplied" in render_package_size(None)


def test_duplicate_wheel_names_rejected(tmp_path):
    path = tmp_path / "duplicate.whl"
    with zipfile.ZipFile(path, "w") as archive:
        archive.writestr("a.py", "first")
        with pytest.warns(UserWarning, match="Duplicate"):
            archive.writestr("a.py", "second")
    with pytest.raises(ValueError, match="Duplicate wheel members"):
        analyze_wheel(path)
