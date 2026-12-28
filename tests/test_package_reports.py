"""Version resolution and independent release/dev artifact selection."""

from __future__ import annotations

import io
import json
import zipfile

import pytest

from build_anatomy.ci import packages
from build_anatomy.ci.publish import package_artifact, package_entry, publish


def sdist(*, yanked=False):
    return {
        "packagetype": "sdist",
        "yanked": yanked,
        "url": "https://files.pythonhosted.org/source.tar.gz",
        "digests": {"sha256": "a" * 64},
    }


def test_select_latest_stable_source_release():
    data = {
        "releases": {
            "1.9.9": [sdist()],
            "1.18.1": [sdist()],
            "1.19.0rc1": [sdist()],
            "1.19.0.dev1": [sdist()],
            "2.0.0": [sdist(yanked=True)],
        }
    }
    assert packages.latest_release(data)[0] == "1.18.1"
    with pytest.raises(ValueError):
        packages.latest_release({"releases": {"1.0rc1": [sdist()]}})


def test_release_resolution_pins_sdist_and_hash(tmp_path, monkeypatch):
    monkeypatch.setattr(
        packages,
        "urlopen",
        lambda *a, **k: io.BytesIO(
            json.dumps({"releases": {"1.18.1": [sdist()]}}).encode()
        ),
    )
    result = packages.resolve("scipy", "release", tmp_path / "release")
    assert result["source"]["version"] == "1.18.1"
    assert (
        result["requirement"]
        == "https://files.pythonhosted.org/source.tar.gz#sha256=" + "a" * 64
    )
    assert json.loads((tmp_path / "release/metadata.json").read_text()) == result


def test_development_resolution_uses_commit_not_moving_branch(tmp_path, monkeypatch):
    requests = []

    def get(self, path):
        requests.append(path)
        return (
            {"default_branch": "main"}
            if not path
            else {
                "sha": "b" * 40,
                "commit": {"committer": {"date": "2026-12-20T13:00:00Z"}},
            }
        )

    monkeypatch.setattr(packages.GitHub, "repo_get", get)
    result = packages.resolve("scipy", "dev", tmp_path / "dev")
    assert requests == ["", "commits/main"]
    assert result["requirement"] == "git+https://github.com/scipy/scipy.git@" + "b" * 40
    assert result["source"]["committed_at"] == "2026-12-20T13:00:00Z"


def test_release_date_is_first_distribution_upload(tmp_path, monkeypatch):
    files = [
        sdist() | {"upload_time_iso_8601": "2026-12-02T10:00:00Z"},
        {"packagetype": "bdist_wheel", "upload_time_iso_8601": "2026-12-01T22:00:00Z"},
    ]
    monkeypatch.setattr(
        packages,
        "urlopen",
        lambda *a, **k: io.BytesIO(json.dumps({"releases": {"1.0": files}}).encode()),
    )
    result = packages.resolve("scipy", "release", tmp_path / "release")
    assert result["source"]["released_at"] == "2026-12-01T22:00:00+00:00"


def test_catalog_uses_source_dates_and_omits_unknown_dates():
    from build_anatomy.ci.landing import project_card

    release = {
        "channel": "release",
        "version": "1.0",
        "path": "scipy/release",
        "created_at": "2026-12-27T00:00:00Z",
        "source": {"released_at": "2026-12-01T22:00:00Z"},
    }
    html = project_card("scipy", [release])
    assert 'Released <time datetime="2026-12-01"' in html
    assert "27 Dec" not in html
    release["source"] = {}
    assert "<time" not in project_card("scipy", [release])


def test_wheel_version_comes_from_metadata(tmp_path):
    wheel = tmp_path / "probe.whl"
    with zipfile.ZipFile(wheel, "w") as archive:
        archive.writestr(
            "probe-1.dist-info/METADATA", "Name: probe\nVersion: 1.18.2.dev0+123\n"
        )
    assert packages.wheel_version(wheel) == "1.18.2.dev0+123"


def manifest(channel, run_id=42):
    return {
        "schema_version": 1,
        "kind": "package",
        "package": "scipy",
        "channel": channel,
        "status": "success",
        "version": "1.18.1" if channel == "release" else "1.19.0.dev0",
        "source": {"version": "1.18.1"}
        if channel == "release"
        else {"branch": "main", "sha": "a" * 40},
        "run_id": str(run_id),
        "run_attempt": "1",
    }


def test_package_artifact_names_and_manifest_validation():
    assert package_artifact("scikit-learn-dev-report") == ("scikit-learn", "dev")
    assert package_artifact("scipy-release-report") == ("scipy", "release")
    assert package_artifact("scipy-report") == ("scipy", "legacy")
    assert package_artifact("scipy-release-resources") is None
    run = {"id": 42, "run_attempt": 1}
    assert package_entry(manifest("dev"), "scipy", "dev", run)["path"] == "scipy/dev"
    for wrong in [
        manifest("release"),
        manifest("dev", 43),
        manifest("dev") | {"status": "failed"},
    ]:
        with pytest.raises(ValueError):
            package_entry(wrong, "scipy", "dev", run)


def test_publisher_keeps_both_channels_and_falls_back_after_failure(tmp_path):
    class Client:
        repository = "owner/reports"

        def repo_get(self, path):
            if not path:
                return {"default_branch": "main"}
            return {
                "id": int(path.split("/")[-1]),
                "run_attempt": 1,
                "head_repository": {"full_name": self.repository},
                "head_branch": "main",
                "event": "workflow_dispatch",
                "status": "completed",
                "path": ".github/workflows/build-reports.yml",
            }

        def pages(self, *args):
            # A malformed new release must not suppress the last good release.
            return [
                {
                    "name": f"scipy-{channel}-report",
                    "id": i,
                    "expired": False,
                    "workflow_run": {"id": run_id},
                }
                for i, channel, run_id in [
                    (1, "release", 43),
                    (2, "dev", 42),
                    (3, "release", 42),
                    (4, "dev", 41),
                ]
            ]

        def download_artifact(self, artifact_id, destination):
            channel = "release" if artifact_id in (1, 3) else "dev"
            data = manifest(channel, 41 if artifact_id == 4 else 42)
            with zipfile.ZipFile(destination, "w") as archive:
                archive.writestr("index.html", f"{channel} {artifact_id}")
                archive.writestr("report-manifest.json", json.dumps(data))

    publish(Client(), tmp_path / "site")
    assert (tmp_path / "site/scipy/release/index.html").read_text() == "release 3"
    assert (tmp_path / "site/scipy/dev/index.html").read_text() == "dev 2"
    assert "release/index.html" in (tmp_path / "site/scipy/index.html").read_text()
    landing = (tmp_path / "site/index.html").read_text()
    assert 'href="scipy/release/index.html"' in landing
    assert 'href="scipy/dev/index.html"' in landing
    assert "1.18.1" in landing and "main · aaaaaaaaaa" in landing


def test_latest_release_without_source_does_not_fall_back():
    with pytest.raises(ValueError, match="Latest release 2.0.0"):
        packages.latest_release(
            {
                "releases": {
                    "1.0.0": [sdist()],
                    "2.0.0": [{"packagetype": "bdist_wheel"}],
                }
            }
        )


@pytest.mark.parametrize("package", ["pyzmq", "onnx", "rapidfuzz"])
def test_scikit_backend_manifest_required(package):
    m = manifest("dev") | {
        "package": package,
        "profile": "scikit-build-core",
        "backend": "scikit_build_core.build",
    }
    run = {"id": 42, "run_attempt": 1}
    assert package_artifact(f"{package}-dev-report") == (package, "dev")
    assert package_entry(m, package, "dev", run)["path"] == f"{package}/dev"
    for key in ("profile", "backend"):
        bad = m.copy()
        bad.pop(key)
        with pytest.raises(ValueError, match="backend"):
            package_entry(bad, package, "dev", run)
    with pytest.raises(ValueError, match="backend"):
        package_entry(m | {"profile": "meson-python"}, package, "dev", run)


def test_scikit_catalog_settings_are_explicit_and_separate():
    from pathlib import Path
    from build_anatomy.ci.python_recipes import settings, profile_for
    from build_anatomy.drivers.wheel import cmake_settings

    prefix = Path("/wheel prefix")
    for package in ("pyzmq", "onnx", "rapidfuzz"):
        args, env = settings(package, prefix)
        assert profile_for(package) == "scikit-build-core"
        assert all(arg.startswith("-Ccmake.define.") for arg in cmake_settings(args))
        if package == "pyzmq":
            assert (
                "-DZMQ_PREFIX=/wheel prefix" in args and "-DPYZMQ_NO_BUNDLE=ON" in args
            )
        elif package == "onnx":
            assert "-DONNX_BUILD_CUSTOM_PROTOBUF=OFF" in args
            assert "-DONNX_USE_UNITY_BUILD=OFF" in args
        else:
            assert env["RAPIDFUZZ_BUILD_EXTENSION"] == "true"
    assert settings("scipy", prefix) == ([], {})
    assert profile_for("scipy") == "meson-python"


def test_catalog_failure_never_publishes_success(tmp_path, monkeypatch):
    output = tmp_path / "run"
    output.mkdir()
    metadata = manifest("release") | {
        "package": "pyzmq",
        "status": "pending",
        "requirement": "source",
    }
    (output / "metadata.json").write_text(json.dumps(metadata))
    monkeypatch.setattr(
        packages.subprocess, "check_output", lambda *a, **k: "tool 1.0\n"
    )

    def fail(*a, **k):
        raise RuntimeError("deliberate build failure")

    monkeypatch.setattr(packages, "build_wheel", fail)
    assert packages.build(output, "/wheel/bin/python") == 1
    saved = json.loads((output / "metadata.json").read_text())
    assert saved["status"] == "failed" and "deliberate" in saved["error"]
    with pytest.raises(ValueError, match="unsuccessful"):
        packages.report(output)


def test_old_catalog_hides_empty_scikit_group(tmp_path):
    from build_anatomy.ci.landing import write_landing

    write_landing(
        tmp_path, [manifest("release") | {"path": "scipy/release"}], "me/reports"
    )
    html = (tmp_path / "index.html").read_text()
    assert 'id="scikit-build-projects"' not in html
    write_landing(
        tmp_path,
        [manifest("dev") | {"package": "onnx", "path": "onnx/dev"}],
        "me/reports",
    )
    html = (tmp_path / "index.html").read_text()
    assert 'id="scikit-build-projects"' in html
    assert 'href="onnx/dev/index.html"' in html
    assert 'href="onnx/release/index.html"' not in html
    assert "1 reports available" in html


def test_matrix_selects_environment_without_additional_jobs():
    import yaml
    from pathlib import Path

    matrix = yaml.safe_load(Path(".github/workflows/build-reports.yml").read_text())[
        "jobs"
    ]["build-report"]["strategy"]["matrix"]
    include = {i["package"]: i["wheel-environment"] for i in matrix["include"]}
    assert set(include) == set(matrix["package"])
    assert len(include) == 6  # Each job builds both channels on the same runner.
    assert {include[p] for p in ("numpy", "scipy", "scikit-learn")} == {"build-deps"}
    assert {include[p] for p in ("pyzmq", "onnx", "rapidfuzz")} == {"cmake-wheel"}
