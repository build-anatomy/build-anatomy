"""Offline contracts for the opt-in networked integration tests."""

import hashlib
import io
import json
from pathlib import Path
import tarfile

import pytest
import yaml

from tools import real_builds as smoke
from build_anatomy.ci.publish import publish
from tests.test_ci import workflow_run


def test_four_core_pins_and_workflow_security():
    pins = smoke.pins()
    assert {name: pin["profile"] for name, pin in pins.items()} == {
        "freetype": "meson",
        "ninja": "cmake",
        "pywavelets": "meson-python",
        "pyzmq": "scikit-build-core",
    }
    assert pins["freetype"]["revision"] == "37515cf56ba3349656049edbed89ffc6f6466f2d"
    assert pins["ninja"]["revision"] == "3441b633c2fe2c494e958780ba0f4227b1327634"
    assert "--wrap-mode=nodownload" in pins["freetype"]["setup_args"]
    assert "-DPYZMQ_NO_BUNDLE=ON" in pins["pyzmq"]["setup_args"]
    workflow = yaml.safe_load(Path(".github/workflows/real-builds.yml").read_text())
    triggers = workflow[True]
    assert set(triggers) == {"pull_request", "push", "workflow_dispatch"}
    assert triggers["pull_request"] == {
        "branches": ["main"],
        "types": ["opened", "synchronize", "reopened"],
    }
    assert triggers["push"] == {"branches": ["main"]}  # No tags or path filters.
    assert workflow["permissions"] == {"contents": "read"}
    assert (
        workflow["concurrency"]["cancel-in-progress"]
        == "${{ github.event_name == 'pull_request' }}"
    )
    assert (
        "github.event.pull_request.number || github.run_id"
        in workflow["concurrency"]["group"]
    )
    assert set(workflow["jobs"]) == {"smoke"}
    job = workflow["jobs"]["smoke"]
    assert job["runs-on"] == "ubuntu-24.04-arm"
    assert job["timeout-minutes"] == 10
    assert not job.get("continue-on-error") and "if" not in job
    assert job["strategy"]["fail-fast"] is False
    entries = job["strategy"]["matrix"]["include"]
    assert len(entries) == 4
    for entry in entries:
        pin = pins[entry["project"]]
        assert entry["profile"] == pin["profile"]
        assert entry["environment"] == pin["environment"]
    checkout = job["steps"][0]
    assert checkout["with"] == {"persist-credentials": False}  # Default merge checkout.
    uploads = [
        s
        for s in job["steps"]
        if s.get("uses", "").startswith("actions/upload-artifact@")
    ]
    assert len(uploads) == 1
    upload = uploads[0]
    assert upload["if"] == "failure()"
    assert upload["with"]["name"].startswith("smoke-")
    assert upload["with"]["retention-days"] == 7
    assert upload["with"]["path"].endswith("/diagnostics/")
    assert not any(
        "environment" in j or "permissions" in j for j in workflow["jobs"].values()
    )
    text = Path(".github/workflows/real-builds.yml").read_text()
    assert "secrets." not in text and "github.token" not in text


@pytest.mark.parametrize(
    "field,value",
    [("sha256", "bad"), ("url", "https://evil.example/a.tar.gz"), ("profile", "other")],
)
def test_invalid_pins_rejected(tmp_path, field, value):
    text = smoke.MANIFEST.read_text()
    pin = smoke.pins()["pyzmq"]
    text = text.replace(f'{field} = "{pin[field]}"', f'{field} = "{value}"')
    path = tmp_path / "pins.toml"
    path.write_text(text)
    with pytest.raises(ValueError):
        smoke.pins(path)


def test_download_checks_hash_before_unpacking(tmp_path, monkeypatch):
    stream = io.BytesIO()
    with tarfile.open(fileobj=stream, mode="w:gz") as tar:
        member = tarfile.TarInfo("package/pyproject.toml")
        member.size = 4
        tar.addfile(member, io.BytesIO(b"test"))
    content = stream.getvalue()
    monkeypatch.setattr(smoke, "urlopen", lambda *a, **k: io.BytesIO(content))
    with pytest.raises(ValueError, match="SHA256"):
        smoke.download({"url": "unused", "sha256": "0" * 64}, tmp_path)
    assert not (tmp_path / "source").exists()
    source = smoke.download(
        {"url": "unused", "sha256": hashlib.sha256(content).hexdigest()}, tmp_path
    )
    assert (source / "pyproject.toml").read_text() == "test"


def test_wrong_git_revision_rejected(tmp_path, monkeypatch):
    monkeypatch.setattr(smoke, "run_logged", lambda *a: 0)
    monkeypatch.setattr(smoke.subprocess, "check_output", lambda *a, **k: "0" * 40)
    with pytest.raises(ValueError, match="revision"):
        smoke.checkout(smoke.pins()["ninja"], tmp_path)


def test_failed_build_exports_only_small_diagnostics(tmp_path, monkeypatch):
    def fail(pin, output):
        (output / "checkout-1.log").write_bytes(b"x" * (2 * 1024**2))
        (output / "secret.whl").write_text("not a diagnostic")
        raise RuntimeError("Network unavailable")

    monkeypatch.setattr(smoke, "checkout", fail)
    output = tmp_path / "failed"
    assert smoke.run("ninja", output, python="python", compilers={}) == 1
    summary = json.loads((output / "smoke.json").read_text())
    assert summary["status"] == "failed" and "Network" in summary["error"]
    assert summary["timings_s"]["total"] > 0
    files = list((output / "diagnostics").iterdir())
    assert len(files) == 2
    assert sum(p.stat().st_size for p in files) <= 8 * 1024**2
    assert not any(p.suffix == ".whl" for p in files)
    with pytest.raises(FileExistsError):
        smoke.run("ninja", output, python="python", compilers={})


def valid_metrics():
    return dict(
        profile="meson-python",
        targets=[{}],
        duration=1,
        cpu_s=1,
        peak_process_rss_bytes=100,
        measured_targets=1,
        wheel_size_bytes=100,
        installed_size_bytes=200,
        extensions=[{"file_size_mb": 1}, {"file_size_mb": 2}],
    )


@pytest.mark.parametrize(
    "update",
    [
        {"targets": []},
        {"cpu_s": None},
        {"duration": float("nan")},
        {"measured_targets": 0},
        {"extensions": [{"file_size_mb": 1}]},
        {"wheel_size_bytes": 0},
    ],
)
def test_incomplete_measurements_fail(update):
    smoke.check_metrics(valid_metrics(), "meson-python", "pywavelets")
    with pytest.raises(ValueError):
        smoke.check_metrics(valid_metrics() | update, "meson-python", "pywavelets")


def test_publisher_never_downloads_smoke_artifacts_with_catalog_names(tmp_path):
    class Client:
        repository = "me/reports"

        def repo_get(self, path):
            return (
                workflow_run("real-builds.yml") if path else {"default_branch": "main"}
            )

        def pages(self, *args):
            return [
                dict(id=i, name=n, expired=False, workflow_run={"id": 42})
                for i, n in enumerate(
                    [
                        "scipy-release-report",
                        "native-ninja-release-report",
                        "pr-report-42-1-aarch64",
                    ]
                )
            ]

        def download_artifact(self, *args):
            pytest.fail("Never download artifacts from Real Builds")

    with pytest.raises(ValueError, match="empty catalog"):
        publish(Client(), tmp_path / "site")
