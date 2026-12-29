"""Reconcile both metrics across matching, grouping and presentation cutoffs."""

from copy import deepcopy
import json
import zipfile

from click.testing import CliRunner
import pytest

from build_anatomy.cli import main
from build_anatomy.wheel_compare import (
    compare_wheels,
    encode_comparison,
    validate_comparison,
    comparison_text,
)
from build_anatomy.wheel_snapshot import load_wheel, encode_snapshot
from tests.test_wheel_standalone import make_wheel


def assert_accounting(view):
    for metric, total in [
        ("compressed_bytes", "archive_bytes"),
        ("uncompressed_bytes", "uncompressed_bytes"),
    ]:
        summary = view["summary"][total]
        assert summary["growth"] - summary["shrinkage"] == summary["delta"]
        assert (
            sum(r["delta"][metric] for r in view["files"])
            + view["overhead"]["delta"][metric]
            == summary["delta"]
        )
        for group in ("packages", "categories"):
            assert (
                sum(r["delta"][metric] for r in view[group])
                + view["overhead"]["delta"][metric]
                == summary["delta"]
            )


def test_self_reverse_and_snapshot_combinations(tmp_path):
    old = load_wheel(
        make_wheel(
            tmp_path / "pkg-1-py3-none-any.whl",
            {
                "pkg/tests/data": b"x" * 10000,
                "pkg/a.py": b"a",
                "pkg.libs/libold.so": b"y" * 1000,
                "pkg-1.dist-info/METADATA": b"v1",
                "pkg-1.data/purelib/ns/x.py": b"x",
            },
        )
    )
    new = load_wheel(
        make_wheel(
            tmp_path / "pkg-2-py3-none-any.whl",
            {
                "pkg/a.py": b"aaa",
                "pkg.libs/libnew.so": b"y" * 11000,
                "pkg/empty": b"",
                "pkg-2.dist-info/METADATA": b"v2",
                "pkg-2.data/purelib/ns/x.py": b"xx",
            },
        )
    )
    view = compare_wheels(old, new)
    assert_accounting(view)
    assert view["counts"] == dict(added=2, removed=2, paired=3)
    assert sum(r["match_rule"] == "versioned-root" for r in view["files"]) == 2
    assert any(
        r["status"] == "added" and r["candidate"]["uncompressed_bytes"] == 0
        for r in view["files"]
    )
    reverse = compare_wheels(new, old)
    for metric in ("archive_bytes", "uncompressed_bytes"):
        assert reverse["summary"][metric]["delta"] == -view["summary"][metric]["delta"]
        assert (
            reverse["summary"][metric]["growth"] == view["summary"][metric]["shrinkage"]
        )
    assert all(
        r["delta"]["uncompressed_bytes"] == 0 for r in compare_wheels(old, old)["files"]
    )
    document = encode_comparison(old, new)
    validate_comparison(document)
    broken = deepcopy(document)
    broken["analysis"]["files"][0]["delta"]["compressed_bytes"] += 1
    with pytest.raises(ValueError, match="accounting"):
        validate_comparison(broken)
    baseline = tmp_path / "old.json"
    baseline.write_text(json.dumps(encode_snapshot(old)))
    candidate = tmp_path / "new.json"
    candidate.write_text(json.dumps(encode_snapshot(new)))
    (tmp_path / old.filename).unlink()
    (tmp_path / new.filename).unlink()
    result = CliRunner().invoke(
        main, ["wheel", "compare", str(baseline), str(candidate), "--json", "-"]
    )
    assert result.exit_code == 0, result.output
    assert json.loads(result.stdout) == document


def test_compression_and_comment_only(tmp_path):
    files = {"pkg/large.py": b"x" * 5000}
    a = load_wheel(
        make_wheel(
            tmp_path / "a-1-py3-none-any.whl", files, compression=zipfile.ZIP_STORED
        )
    )
    b = load_wheel(make_wheel(tmp_path / "b-1-py3-none-any.whl", files))
    view = compare_wheels(a, b)
    assert_accounting(view)
    assert view["summary"]["uncompressed_bytes"]["delta"] == 0
    assert view["summary"]["archive_bytes"]["delta"] < 0
    assert any("distribution" in w for w in view["warnings"])
    c = load_wheel(
        make_wheel(tmp_path / "c-1-py3-none-any.whl", files, comment=b"comment")
    )
    view = compare_wheels(b, c)
    assert view["summary"]["archive_bytes"]["delta"] == 7
    assert view["overhead"]["delta"]["compressed_bytes"] == 7
    assert all(r["delta"]["compressed_bytes"] == 0 for r in view["files"])


def test_matching_never_uses_basename_or_binary_suffix(tmp_path):
    a = load_wheel(
        make_wheel(
            tmp_path / "pkg-1-cp313-cp313-win_amd64.whl",
            {
                "a/x.pyd": b"a",
                "pkg/core.cp313-win_amd64.pyd": b"x",
                "pkg-1.dist-info/METADATA": b"v",
                "PKG-1.dist-info/METADATA": b"v",
            },
        )
    )
    b = load_wheel(
        make_wheel(
            tmp_path / "pkg-2-cp314-cp314-win_amd64.whl",
            {
                "b/x.pyd": b"a",
                "pkg/core.cp314-win_amd64.pyd": b"x",
                "pkg-2.dist-info/METADATA": b"v",
            },
        )
    )
    view = compare_wheels(a, b)
    assert view["counts"]["paired"] == 0
    assert any("tags" in w for w in view["warnings"])
    assert_accounting(view)


def test_cutoffs_and_cancelling_changes_do_not_change_accounting(tmp_path):
    before = {f"pkg/{i}.so": b"x" * (i * 100) for i in range(12)}
    after = before | {"pkg/0.so": b"x" * 100000}
    del after["pkg/11.so"]
    before["pkg/removed"] = b"x" * 100000
    old = load_wheel(make_wheel(tmp_path / "pkg-1-py3-none-any.whl", before))
    new = load_wheel(make_wheel(tmp_path / "pkg-2-py3-none-any.whl", after))
    view = compare_wheels(old, new)
    assert_accounting(view)
    assert view["summary"]["uncompressed_bytes"]["growth"] == 100000
    assert view["summary"]["uncompressed_bytes"]["shrinkage"] == 101100
    assert len(view["files"]) == 13
    assert "Remaining" in comparison_text(old, new, top=1)
    assert "pkg/0.so" in comparison_text(old, new, top=1)


def test_mixed_inputs_and_overwrite_rejection(tmp_path):
    wheel = make_wheel(tmp_path / "pkg-1-py3-none-any.whl")
    saved = tmp_path / "saved.json"
    saved.write_text(json.dumps(encode_snapshot(load_wheel(wheel))))
    runner = CliRunner()
    result = runner.invoke(
        main, ["wheel", "compare", str(wheel), str(saved), "--json", "-"]
    )
    assert result.exit_code == 0, result.output
    assert (
        json.loads(result.stdout)["analysis"]["summary"]["archive_bytes"]["delta"] == 0
    )
    result = runner.invoke(
        main, ["wheel", "compare", str(wheel), str(saved), "--json", str(saved)]
    )
    assert result.exit_code != 0 and "overwrite an input" in result.output
