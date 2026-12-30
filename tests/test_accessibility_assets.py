"""Asset preparation is the sole network boundary; scans validate offline."""

import base64
import hashlib
import io
import json
import tarfile

import pytest
from tools import accessibility_assets as assets


def test_verified_download_cache_and_tampering(tmp_path, monkeypatch):
    script = b"test scanner"

    def integrity(content):
        return "sha512-" + base64.b64encode(hashlib.sha512(content).digest()).decode()

    buffer = io.BytesIO()
    with tarfile.open(fileobj=buffer, mode="w:gz") as archive:
        # Only the named script is read; unrelated paths are never extracted.
        for name, content in [
            ("package/axe.min.js", script),
            ("../../unwanted", b"extra"),
        ]:
            info = tarfile.TarInfo(name)
            info.size = len(content)
            archive.addfile(info, io.BytesIO(content))
    compressed = buffer.getvalue()
    manifest = tmp_path / "pin.json"
    manifest.write_text(
        json.dumps(
            dict(
                version="test",
                url="https://example.invalid/axe.tgz",
                integrity=integrity(compressed),
                script_integrity=integrity(script),
            )
        )
    )
    monkeypatch.setattr(assets, "ROOT", tmp_path)
    monkeypatch.setattr(assets, "MANIFEST", manifest)
    calls = []

    def download(*args, **kwargs):
        calls.append(args)
        return io.BytesIO(compressed)

    monkeypatch.setattr(assets, "urlopen", download)
    with pytest.raises(FileNotFoundError, match="prepare-accessibility"):
        assets.checked_asset()
    path = assets.prepare()
    assert path.read_bytes() == script and len(calls) == 1
    assert assets.prepare() == assets.checked_asset() == path
    assert len(calls) == 1
    assert not (tmp_path / "unwanted").exists()
    path.write_bytes(b"corrupt")
    with pytest.raises(ValueError, match="integrity"):
        assets.prepare()
    path.unlink()
    monkeypatch.setattr(
        assets, "urlopen", lambda *a, **k: io.BytesIO(b"corrupt archive")
    )
    with pytest.raises(ValueError, match="integrity"):
        assets.prepare()
