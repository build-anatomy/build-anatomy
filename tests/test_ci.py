"""Exercise the CI boundary and comparisons without GitHub credentials/Docker."""

from __future__ import annotations

import json
import stat
import subprocess
import zipfile

import pytest

from build_anatomy.ci.compare import write_comparison
from build_anatomy.ci.github import repository_name, sha, GitHub
from build_anatomy.ci.pr import container_command, collect_data, resolve
from build_anatomy.ci.publish import extract, trusted_run, report_path, publish
from build_anatomy.ci.wheel import group_requirements, recipe, verify_release


@pytest.mark.parametrize(
    "value,expected",
    [
        ("scipy", "scipy/scipy"),
        ("numpy", "numpy/numpy"),
        ("user/project-x", "user/project-x"),
    ],
)
def test_repository_aliases(value, expected):
    assert repository_name(value) == expected


@pytest.mark.parametrize(
    "value",
    [
        "../project",
        "a/b/c",
        "a/b;true",
        "https://github.com/a/b",
        "a/",
        "a\nb/c",
        "a/../b",
    ],
)
def test_bad_repository(value):
    with pytest.raises(ValueError):
        repository_name(value)


def test_sha_and_api_paths():
    assert sha("a" * 40) == "a" * 40
    with pytest.raises(ValueError):
        sha("main")
    with pytest.raises(ValueError):
        GitHub("scipy").request("//other.example/secrets")


def project(name="generic"):
    return {
        "build-system": {"build-backend": "mesonpy", "requires": ["meson-python"]},
        "project": {"name": name},
        "dependency-groups": {
            "build": ["Cython", {"include-group": "extra"}],
            "extra": ["numpy"],
            "openblas32": ["scipy-openblas32==1"],
            "openblas64": ["scipy-openblas64==1"],
        },
    }


@pytest.mark.parametrize(
    "name,blas", [("scipy", "openblas32"), ("numpy", "openblas64"), ("generic", None)]
)
def test_wheel_profiles(name, blas):
    requirements, options, selected = recipe(project(name))
    assert selected == blas
    assert requirements[:3] == ["meson-python", "Cython", "numpy"]
    assert options[-3:] == ["-Dbuildtype=release", "-Doptimization=3", "-Ddebug=false"]
    assert ("-Duse-ilp64=true" in options) == (name == "numpy")
    assert ("-Dblas=scipy-openblas" in options) == bool(blas)


def test_recipe_rejects_unknown_backends_and_groups():
    data = project()
    data["build-system"]["build-backend"] = "setuptools.build_meta"
    with pytest.raises(ValueError, match="Meson-Python"):
        recipe(data)
    with pytest.raises(ValueError, match="Cyclic"):
        group_requirements({"a": [{"include-group": "a"}]}, "a")
    with pytest.raises(ValueError, match="Unknown"):
        group_requirements({"a": [{"include-group": "b"}]}, "a")
    data = project("scipy")
    del data["dependency-groups"]["openblas32"]
    with pytest.raises(ValueError, match="openblas32"):
        recipe(data)


def test_release_validation(tmp_path):
    (tmp_path / "meson-info").mkdir()
    options = [
        {"name": "optimization", "value": "3"},
        {"name": "debug", "value": False},
    ]
    (tmp_path / "meson-info/intro-buildoptions.json").write_text(json.dumps(options))
    commands = [
        {"file": "a.cc", "command": "g++ -O3 -c a.cc"},
        {"file": "b.cc", "arguments": ["g++", "-O3", "-O1", "-c", "b.cc"]},
    ]
    path = tmp_path / "compile_commands.json"
    path.write_text(json.dumps(commands))
    assert verify_release(tmp_path)["target_overrides"] == {"b.cc": "-O1"}
    commands[0]["command"] += " -g"
    path.write_text(json.dumps(commands))
    with pytest.raises(ValueError, match="Debug"):
        verify_release(tmp_path)


def test_container_boundary(tmp_path):
    source, output, analyzer = [
        tmp_path / name for name in ("source with spaces", "output", "analyzer")
    ]
    cmd = container_command(source, output, analyzer, "aarch64")
    assert not any(
        "GH_TOKEN" in arg or "GITHUB_TOKEN" in arg or "docker.sock" in arg
        for arg in cmd
    )
    assert f"type=bind,src={analyzer},dst={analyzer},readonly" in cmd
    assert str(source) == cmd[-1]
    assert "--cpus" not in cmd  # Preserve the runner and Ninja defaults.
    assert any("@sha256:" in arg for arg in cmd)
    assert "--no-new-privileges" not in cmd  # It is a security-opt, not a Docker flag.
    assert "--security-opt=no-new-privileges" in cmd
    assert "PYTHONUNBUFFERED=1" in cmd


def test_resolve_uses_immutable_shas_and_merge_base(tmp_path, monkeypatch):
    import build_anatomy.ci.pr as controller

    head, tip, base = "a" * 40, "b" * 40, "c" * 40
    monkeypatch.setattr(
        GitHub,
        "repo_get",
        lambda *_: {
            "head": {"sha": head},
            "base": {"sha": tip, "repo": {"private": False}},
            "title": "Test",
        },
    )
    calls = []

    def git(*args, cwd):
        calls.append(args)
        return base if args[0] == "merge-base" else ""

    monkeypatch.setattr(controller, "git", git)

    def diff(command, **kwargs):
        assert command == [
            "git",
            "diff",
            "--name-status",
            "-z",
            "--find-renames",
            "--no-ext-diff",
            base,
            head,
            "--",
        ]
        return b"M\0source.cpp\0R100\0old name.h\0new name.h\0"

    monkeypatch.setattr(controller.subprocess, "check_output", diff)
    result = resolve("numpy", 12, tmp_path / "resolution")
    assert result["baseline_sha"] == base
    assert result["changed_files"][1]["old_path"] == "old name.h"
    assert ("merge-base", head, tip) in calls
    assert calls[-2][-2:] == (head, tip)


def test_data_collection_excludes_objects_and_venv(tmp_path):
    work, data = tmp_path / "work", tmp_path / "data"
    (work / "build").mkdir(parents=True)
    (work / "build/.ninja_log").write_text("log")
    (work / "build/compiler-deps.json").write_text('{"records": {}}')
    (work / "build/heavy.o").write_bytes(b"object")
    (work / "container.log").write_text("failure")
    collect_data(work, data)
    assert (data / "ninja-log.txt").read_text() == "log"
    assert (data / "compiler-deps.json").read_text() == '{"records": {}}'
    assert (data / "container.log").read_text() == "failure"
    assert not (data / "heavy.o").exists()


def manifest():
    return {
        "kind": "pull-request",
        "repository": "scipy/scipy",
        "pr": 123,
        "head_sha": "a" * 40,
        "baseline_sha": "b" * 40,
        "run_id": "42",
        "run_attempt": "1",
        "architecture": "aarch64",
        "status": "success",
        "title": "<script>bad</script>",
        "image": "image@sha256:example",
        "pr_url": "https://github.com/scipy/scipy/pull/123",
    }


def test_comparison_missing_renamed_and_failed_targets(tmp_path):
    def result(name, duration):
        return {
            "sha": "a" * 40,
            "status": "success",
            "metrics": {
                "targets": [{"name": name, "duration": duration}],
                "extensions": [],
            },
        }

    results = {"base": result("old.cc.o", 3), "head": result("new.cc.o", 2)}
    write_comparison(tmp_path, manifest(), results)
    html = (tmp_path / "index.html").read_text()
    assert "(removed)" in html and "(added)" in html
    assert "&lt;script&gt;bad&lt;/script&gt;" in html
    assert "<script>bad</script>" not in html
    assert "—" in html
    assert (tmp_path / "assets/tablesort.js").is_file()
    results["head"]["status"] = "failed"
    write_comparison(tmp_path, manifest(), results)
    html = (tmp_path / "index.html").read_text()
    assert "performance comparisons are omitted" in html
    assert "<h2>Targets</h2>" not in html


@pytest.mark.parametrize("name", ["../outside", "/absolute", "a/../../outside", "a\\b"])
def test_unsafe_archives(tmp_path, name):
    archive = tmp_path / "bad.zip"
    with zipfile.ZipFile(archive, "w") as z:
        z.writestr(name, "unsafe")
    with pytest.raises(ValueError, match="Unsafe"):
        extract(archive, tmp_path / "out", 100)
    assert not (tmp_path / "out").exists()


def test_archive_size_and_symlink(tmp_path):
    archive = tmp_path / "report.zip"
    with zipfile.ZipFile(archive, "w") as z:
        z.writestr("index.html", "large")
    with pytest.raises(ValueError, match="budget"):
        extract(archive, tmp_path / "out", 1)
    with zipfile.ZipFile(archive, "w") as z:
        info = zipfile.ZipInfo("symlink")
        info.external_attr = (stat.S_IFLNK | 0o777) << 16
        z.writestr(info, "/etc/passwd")
    with pytest.raises(ValueError, match="symlinks"):
        extract(archive, tmp_path / "out", 100)


def workflow_run(workflow="pr-reports.yml"):
    return {
        "id": 42,
        "run_attempt": 1,
        "head_repository": {"full_name": "me/reports"},
        "head_branch": "main",
        "event": "workflow_dispatch",
        "status": "completed",
        "path": f".github/workflows/{workflow}",
    }


@pytest.mark.parametrize(
    "update",
    [
        {"event": "pull_request"},
        {"head_branch": "feature"},
        {"head_repository": {"full_name": "attacker/reports"}},
        {"path": "other.yml"},
    ],
)
def test_publisher_rejects_untrusted_runs(update):
    run = workflow_run()
    assert trusted_run(run, "me/reports", "main", "pr-reports.yml")
    run.update(update)
    assert not trusted_run(run, "me/reports", "main", "pr-reports.yml")


def test_manifest_must_match_artifact_run():
    assert report_path(manifest(), workflow_run()) == "prs/scipy/scipy/123/42-1/aarch64"
    changed = manifest() | {"run_id": "999"}
    with pytest.raises(ValueError, match="match"):
        report_path(changed, workflow_run())


@pytest.mark.parametrize("current_run_id", [None, 42, 43])
def test_catalog_preserves_packages_and_prs(tmp_path, current_run_id):
    class Client:
        repository = "me/reports"

        def repo_get(self, path):
            if not path:
                return {"default_branch": "main"}
            run_id = int(path.split("/")[-1])
            return workflow_run(
                "build-reports.yml" if run_id in (43, 44) else "pr-reports.yml"
            ) | {
                "id": run_id,
                "status": "in_progress"
                if run_id in (current_run_id, 44)
                else "completed",
            }

        def pages(self, *args):
            return [
                {
                    "name": "numpy-report",
                    "id": 3,
                    "expired": False,
                    "workflow_run": {"id": 44},
                },
                {
                    "name": "pr-report-42-1-aarch64",
                    "id": 1,
                    "expired": False,
                    "workflow_run": {"id": 42},
                },
                {
                    "name": "scipy-report",
                    "id": 2,
                    "expired": False,
                    "workflow_run": {"id": 43},
                },
            ]

        def download_artifact(self, artifact_id, destination):
            assert artifact_id != 3, "Another in-progress run must not be published"
            with zipfile.ZipFile(destination, "w") as z:
                z.writestr("index.html", "report")
                if artifact_id == 1:
                    z.writestr("report-manifest.json", json.dumps(manifest()))

    publish(Client(), tmp_path / "site", current_run_id=current_run_id)
    assert (tmp_path / "site/scipy/index.html").exists()
    assert (tmp_path / "site/prs/scipy/scipy/123/42-1/aarch64/index.html").exists()
    assert "scipy/scipy #123" in (tmp_path / "site/index.html").read_text()


def test_failed_container_keeps_diagnostics_and_runs_head(tmp_path, monkeypatch):
    import build_anatomy.ci.pr as controller

    monkeypatch.setattr(controller.platform, "machine", lambda: "aarch64")
    monkeypatch.setattr(controller, "resolve", lambda *a: manifest())
    monkeypatch.setattr(controller, "checkout", lambda *a: None)
    calls = []

    def docker(command, **kwargs):
        calls.append(command)
        return subprocess.CompletedProcess(command, 0 if command[1] == "pull" else 1)

    def logged_docker(command, log):
        log.write_text("Container build failed\n")
        return docker(command).returncode

    monkeypatch.setattr(controller.subprocess, "run", docker)
    monkeypatch.setattr(controller, "run_logged", logged_docker)
    assert controller.run("scipy", 123, "aarch64", True, tmp_path / "run") == 1
    assert len(calls) == 3
    assert (tmp_path / "run/data/base/container.log").exists()
    assert (tmp_path / "run/data/head/container.log").exists()
    assert "failed" in (tmp_path / "run/site/index.html").read_text()


def test_artifact_redirect_does_not_forward_token(tmp_path, monkeypatch):
    import io
    from urllib.error import HTTPError
    import build_anatomy.ci.github as github

    monkeypatch.setenv("GH_TOKEN", "test-token")
    requests = []

    class Opener:
        def open(self, request, timeout):
            assert request.get_header("Authorization") == "Bearer test-token"
            raise HTTPError(
                request.full_url,
                302,
                "Found",
                {"Location": "https://storage.example/signed"},
                None,
            )

    def download(request, timeout):
        requests.append(request)
        return io.BytesIO(b"archive")

    monkeypatch.setattr(github, "build_opener", lambda *_: Opener())
    monkeypatch.setattr(github, "urlopen", download)
    GitHub("me/reports").download_artifact(123, tmp_path / "artifact.zip")
    assert requests == ["https://storage.example/signed"]
    assert (tmp_path / "artifact.zip").read_bytes() == b"archive"


def test_repository_api_root_has_no_trailing_slash(monkeypatch):
    import io
    import build_anatomy.ci.github as github

    urls = []

    def response(request, timeout):
        urls.append(request.full_url)
        return io.BytesIO(b'{"default_branch": "main"}')

    monkeypatch.setattr(github, "urlopen", response)
    client = GitHub("build-anatomy/build-anatomy")
    assert client.repo_get("")["default_branch"] == "main"
    client.repo_get("actions/runs/42")
    assert urls == [
        "https://api.github.com/repos/build-anatomy/build-anatomy",
        "https://api.github.com/repos/build-anatomy/build-anatomy/actions/runs/42",
    ]


def test_only_current_in_progress_run_is_eligible():
    run = workflow_run() | {"status": "in_progress"}
    assert not trusted_run(run, "me/reports", "main", "pr-reports.yml")
    assert not trusted_run(
        run, "me/reports", "main", "pr-reports.yml", current_run_id=43
    )
    assert trusted_run(run, "me/reports", "main", "pr-reports.yml", current_run_id=42)
    for update in (
        {"event": "pull_request"},
        {"head_branch": "feature"},
        {"head_repository": {"full_name": "other/reports"}},
        {"head_repository": None},
        {"status": "queued"},
    ):
        assert not trusted_run(
            run | update, "me/reports", "main", "pr-reports.yml", current_run_id=42
        )


def test_pr_comparison_includes_header_dependency_changes(tmp_path):
    snapshot = {
        "schema_version": 1,
        "status": "complete",
        "units": ["build:a.o", "build:b.o"],
        "headers": [
            {
                "key": "source:shared.h",
                "path": "shared.h",
                "dependency": "Project headers",
                "unit_ids": [0],
            }
        ],
    }
    changed = {
        **snapshot,
        "headers": [{**snapshot["headers"][0], "unit_ids": [0, 1]}],
    }
    results = {
        label: {
            "sha": "a" * 40,
            "status": "success",
            "metrics": {"header_exposure": data},
        }
        for label, data in (("base", snapshot), ("head", changed))
    }
    write_comparison(tmp_path, manifest(), results)
    html = (tmp_path / "index.html").read_text()
    assert "Header dependency changes" in html
    assert "shared.h" in html
    assert "1 changed headers" in html
    assert "not available for both builds" not in html
    stored = json.loads((tmp_path / "comparison.json").read_text())
    assert stored["results"]["head"]["metrics"]["header_exposure"] == changed
