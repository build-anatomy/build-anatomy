"""Standalone wheels and snapshots need no build directory or host ABI."""

from copy import deepcopy
import json
from pathlib import Path
import zipfile

import pytest
from click.testing import CliRunner

from build_anatomy.cli import main
from build_anatomy.wheel_analysis import classify, inspect_wheel
from build_anatomy.wheel_snapshot import encode_snapshot, decode_snapshot, load_wheel


def make_wheel(
    path: Path, members=None, *, compression=zipfile.ZIP_DEFLATED, comment=b""
):
    with zipfile.ZipFile(path, "w", compression=compression) as archive:
        archive.comment = comment
        for name, value in (members or {"pkg/core.py": b"pass\n"}).items():
            archive.writestr(name, value)
    return path


@pytest.mark.parametrize(
    "path,category,native",
    [
        ("pkg-1.dist-info/licenses/LICENSE.txt", "metadata", False),
        ("pkg/tests/test_mod.cp313-win_amd64.pyd", "tests", True),
        ("pkg.libs/libblas-abc.so.0", "bundled-libraries", True),
        ("pkg/.dylibs/libblas.dylib", "bundled-libraries", True),
        ("pkg/.libs/support.dll", "bundled-libraries", True),
        ("pkg/core.cpython-313-aarch64-linux-gnu.so", "extensions", True),
        ("pkg/core.abi3.so", "extensions", True),
        ("pkg/core.pyd", "extensions", True),
        ("pkg/core.so", "native", True),
        ("pkg/core.py", "python", False),
        ("pkg/core.pyi", "stubs", False),
        ("pkg/include/a.hpp", "development", False),
        ("pkg/data/table.npy", "data", False),
        ("pkg-1.data/scripts/run.py", "other", False),
        ("pkg-1.data/headers/api", "development", False),
    ],
)
def test_classification(path, category, native):
    row = classify(path)
    assert row["category"] == category
    assert bool(row["native_candidate"]) == native
    assert row["is_test"] == (category == "tests")


def test_snapshot_roundtrip_after_cleanup(tmp_path):
    path = make_wheel(
        tmp_path / "pkg-1.0-py3-none-any.whl",
        {
            "pkg-1.0.data/purelib/ns/pkg/core.py": b"a",
            "pkg-1.0.data/platlib/other/mod.pyd": b"bbb",
            "pkg-1.0.dist-info/licenses/LICENSE": b"cc",
        },
    )
    wheel = load_wheel(path)
    expected = inspect_wheel(wheel)
    snapshot = tmp_path / "saved.json"
    snapshot.write_text(json.dumps(encode_snapshot(wheel)))
    path.unlink()
    assert inspect_wheel(load_wheel(snapshot)) == expected
    assert {g["name"] for g in expected["packages"]} == {"ns", "other", ".dist-info"}
    for key in ("categories", "packages"):
        for metric in ("compressed_bytes", "uncompressed_bytes", "file_count"):
            assert sum(g[metric] for g in expected[key]) == expected["totals"][metric]


def test_zip_date_is_preserved_without_claiming_a_build_date(tmp_path):
    path = tmp_path / "pkg-1-py3-none-any.whl"
    with zipfile.ZipFile(path, "w") as archive:
        for name, date in [
            ("pkg/source.py", (2020, 1, 2, 0, 0, 0)),
            ("pkg-1.dist-info/RECORD", (2024, 8, 26, 17, 32, 50)),
            ("pkg/bad-date", (2025, 2, 30, 0, 0, 0)),
            ("pkg/", (2026, 1, 1, 0, 0, 0)),
        ]:
            archive.writestr(zipfile.ZipInfo(name, date), b"")
    wheel = load_wheel(path)
    assert wheel.latest_member_date == "2024-08-26"
    snapshot = encode_snapshot(wheel)
    path.unlink()
    assert decode_snapshot(snapshot).latest_member_date == "2024-08-26"
    # Older size snapshots remain usable, with no date invented from the host.
    del snapshot["latest_member_date"]
    assert decode_snapshot(snapshot).latest_member_date is None
    snapshot["latest_member_date"] = "2025-02-30"
    with pytest.raises(ValueError):
        decode_snapshot(snapshot)


@pytest.mark.parametrize(
    "mutation",
    [
        "kind",
        "version",
        "classification",
        "totals",
        "negative",
        "duplicate",
        "identity",
        "path",
    ],
)
def test_reject_snapshot_mutations(tmp_path, mutation):
    data = encode_snapshot(load_wheel(make_wheel(tmp_path / "pkg-1-py3-none-any.whl")))
    if mutation == "kind":
        data["kind"] = "build-anatomy.wheel-comparison"
    elif mutation == "version":
        data["schema_version"] = 999
    elif mutation == "classification":
        data["classification_version"] = 999
    elif mutation == "totals":
        data["totals"]["uncompressed_bytes"] += 1
    elif mutation == "negative":
        data["members"][0]["compressed_bytes"] = -1
    elif mutation == "duplicate":
        data["members"].append(deepcopy(data["members"][0]))
    elif mutation == "identity":
        data["identity"]["distribution"] = "another"
    elif mutation == "path":
        data["members"][0]["path"] = "../escape"
    with pytest.raises(ValueError):
        decode_snapshot(data)


def test_cli_json_stdout_and_output_safety(tmp_path):
    path = make_wheel(tmp_path / "renamed.whl")
    runner = CliRunner()
    result = runner.invoke(
        main, ["wheel", "inspect", str(path), "--json", "-", "--top", "1"]
    )
    assert result.exit_code == 0, result.output
    assert json.loads(result.stdout)["identity"] is None
    assert "unknown" in result.stderr
    original = path.read_bytes()
    for destination in (path, tmp_path / "alias.whl"):
        if destination != path:
            destination.hardlink_to(path)
        result = runner.invoke(
            main, ["wheel", "inspect", str(path), "--json", str(destination)]
        )
        assert result.exit_code != 0 and "overwrite an input" in result.output
        assert path.read_bytes() == original
    broken = tmp_path / "bad.json"
    broken.write_text("{")
    result = runner.invoke(main, ["wheel", "inspect", str(broken)])
    assert result.exit_code != 0 and "Cannot read wheel snapshot" in result.output


def test_cli_summary_and_existing_output(tmp_path):
    path = make_wheel(tmp_path / "pkg-1-py3-none-any.whl")
    output = tmp_path / "snapshot.json"
    runner = CliRunner()
    result = runner.invoke(main, ["wheel", "inspect", str(path), "--json", str(output)])
    assert result.exit_code == 0, result.output
    assert "Unpacked payload:" in result.output and "ZIP overhead:" in result.output
    result = runner.invoke(main, ["wheel", "inspect", str(path), "--json", str(output)])
    assert result.exit_code != 0 and "already exists" in result.output
