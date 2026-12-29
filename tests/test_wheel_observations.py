"""Inventory reads declared metadata, never a member payload."""

import hashlib
import zipfile

import pytest

from build_anatomy.wheel_observations import (
    WheelMember,
    WheelObservation,
    read_wheel,
    validate_observation,
)


def test_inventory_and_fingerprint_without_decompression(tmp_path, monkeypatch):
    path = tmp_path / "demo-1.0-2a-cp313-cp313-manylinux_2_28_aarch64.whl"
    with zipfile.ZipFile(path, "w") as archive:
        archive.comment = b"overhead"
        archive.writestr("pkg/", b"")
        archive.writestr("pkg/a.py", b"x" * 200, compress_type=zipfile.ZIP_DEFLATED)
        archive.writestr("other/a.py", b"x")
        archive.writestr("pkg/empty", b"")

    def forbidden(*args, **kwargs):
        pytest.fail("Member stream opened")

    monkeypatch.setattr(zipfile.ZipFile, "open", forbidden)
    wheel = read_wheel(path, fingerprint=True)
    assert wheel.sha256 == hashlib.sha256(path.read_bytes()).hexdigest()
    assert wheel.identity.distribution == "demo"
    assert wheel.identity.build_tag == "2a"
    assert wheel.identity.tags == ("cp313-cp313-manylinux_2_28_aarch64",)
    assert wheel.uncompressed_bytes == 201
    assert len(wheel.members) == 3
    assert wheel.compressed_bytes + wheel.overhead_bytes == path.stat().st_size
    assert wheel.overhead_bytes > 0
    assert read_wheel(path).sha256 is None


@pytest.mark.parametrize(
    "name", ["/abs.py", "../bad", "a/../b", "a/./b", "a//b", "C:/x", "a\\b"]
)
def test_unsafe_paths(tmp_path, name):
    path = tmp_path / "renamed.whl"
    with zipfile.ZipFile(path, "w") as archive:
        archive.writestr(name, b"")
    with pytest.raises(ValueError, match="Unsafe"):
        read_wheel(path)


def test_bad_zip_and_renamed_identity(tmp_path):
    path = tmp_path / "renamed.whl"
    path.write_bytes(b"not a zip")
    with pytest.raises(ValueError, match="Cannot read wheel ZIP"):
        read_wheel(path)
    with zipfile.ZipFile(path, "w"):
        pass
    assert read_wheel(path, fingerprint=True).identity is None


def test_impossible_member_totals():
    with pytest.raises(ValueError, match="exceed"):
        validate_observation(WheelObservation("x.whl", 2, (WheelMember("x", 3, 10),)))
