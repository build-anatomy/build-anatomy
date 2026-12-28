"""Exercise release rejection paths without credentials, uploads or real tags."""

import importlib.util
from pathlib import Path
import shutil
import subprocess
import tomllib
import zipfile

import pytest
from flit_core.buildapi import build_sdist, build_wheel


ROOT = Path(__file__).resolve().parents[1]


def load_tool(name):
    spec = importlib.util.spec_from_file_location(name, ROOT / "tools" / f"{name}.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


guard = load_tool("release_guard")
dist = load_tool("validate_dist")


def test_project_versions_agree():
    # Catch incomplete version bumps before building and installing distributions.
    from build_anatomy import __version__

    project = tomllib.loads((ROOT / "pyproject.toml").read_text())["project"]
    workspace = tomllib.loads((ROOT / "pixi.toml").read_text())["workspace"]
    assert __version__ == project["version"], "Update build_anatomy.__version__"
    assert workspace["version"] == project["version"], "Update pixi.toml"


@pytest.mark.parametrize("version", ["0.1.0", "0.2.0rc1", "1.0.post1"])
def test_release_tag(version):
    guard.validate_tag(guard.REPOSITORY, f"refs/tags/v{version}", version)


@pytest.mark.parametrize(
    "repository,ref,version",
    [
        ("fork/build-anatomy", "refs/tags/v0.1.0", "0.1.0"),
        (guard.REPOSITORY, "refs/heads/main", "0.1.0"),
        (guard.REPOSITORY, "refs/tags/v0.1.1", "0.1.0"),
        (guard.REPOSITORY, "refs/tags/v0.1.0-test", "0.1.0"),
        (guard.REPOSITORY, "refs/tags/v0.1.0\n", "0.1.0"),
        (guard.REPOSITORY, "refs/tags/v00.1.0", "00.1.0"),
        (guard.REPOSITORY, "refs/tags/vinvalid", "invalid"),
        (guard.REPOSITORY, "refs/tags/v0.1.0+local", "0.1.0+local"),
    ],
)
def test_reject_release_tag(repository, ref, version):
    with pytest.raises(ValueError):
        guard.validate_tag(repository, ref, version)


def test_release_default_branch_history(tmp_path):
    def git(*args):
        return subprocess.check_output(["git", *args], cwd=tmp_path, text=True).strip()

    git("init", "-b", "main")
    git(
        "-c",
        "user.name=Test",
        "-c",
        "user.email=test@example.com",
        "commit",
        "--allow-empty",
        "-m",
        "base",
    )
    git("tag", "v0.1.0")
    git("update-ref", "refs/remotes/origin/main", "HEAD")
    guard.validate_history(tmp_path, "refs/tags/v0.1.0", "main")

    git("checkout", "-b", "unmerged")
    git(
        "-c",
        "user.name=Test",
        "-c",
        "user.email=test@example.com",
        "commit",
        "--allow-empty",
        "-m",
        "unmerged",
    )
    with pytest.raises(ValueError, match="Checkout does not match"):
        guard.validate_history(tmp_path, "refs/tags/v0.1.0", "main")
    git("tag", "v0.2.0")
    with pytest.raises(subprocess.CalledProcessError):
        guard.validate_history(tmp_path, "refs/tags/v0.2.0", "main")

    git("update-ref", "refs/remotes/origin/main", "HEAD")
    git("checkout", "v0.1.0")
    # A release commit can be an ancestor of current main, not only its tip.
    guard.validate_history(tmp_path, "refs/tags/v0.1.0", "main")


@pytest.fixture(scope="module")
def archives(tmp_path_factory):
    output = tmp_path_factory.mktemp("distributions")
    with pytest.MonkeyPatch.context() as monkeypatch:
        monkeypatch.chdir(ROOT)
        build_sdist(str(output))
        build_wheel(str(output))
    return output


def test_distribution_inventory(archives):
    dist.check_archives(archives)


@pytest.mark.parametrize(
    "mutation",
    [
        "duplicate-license",
        "missing-license",
        "legacy",
        "classifier",
        "old-metadata",
        "expression",
        "wrong-version",
        "dev-dependency",
    ],
)
def test_reject_bad_metadata(archives, mutation):
    with zipfile.ZipFile(next(archives.glob("*.whl"))) as archive:
        content = archive.read(
            next(n for n in archive.namelist() if n.endswith(".dist-info/METADATA"))
        )
    message = dist.BytesParser().parsebytes(content)
    if mutation == "duplicate-license":
        message["License-File"] = "LICENSE"
    elif mutation == "missing-license":
        del message["License-File"]
    elif mutation == "legacy":
        message["License"] = "MIT"
    elif mutation == "classifier":
        message["Classifier"] = "License :: OSI Approved :: MIT License"
    elif mutation == "old-metadata":
        message.replace_header("Metadata-Version", "2.3")
    elif mutation == "expression":
        message.replace_header("License-Expression", "MIT")
    elif mutation == "wrong-version":
        message.replace_header("Version", "99.0")
    else:
        message["Requires-Dist"] = "twine"
    project = tomllib.loads((ROOT / "pyproject.toml").read_text())["project"]
    with pytest.raises(ValueError):
        dist.check_metadata(
            message.as_bytes(), project, (ROOT / "README.md").read_bytes()
        )


@pytest.mark.parametrize(
    "missing",
    [
        "build_anatomy/assets/logo.svg",
        "build_anatomy/_vendor/tablesort/LICENSE",
        "licenses/src/build_anatomy/_vendor/ninjatracing/LICENSE",
    ],
)
def test_reject_missing_resource(archives, tmp_path, missing):
    shutil.copy(next(archives.glob("*.tar.gz")), tmp_path)
    wheel = next(archives.glob("*.whl"))
    with (
        zipfile.ZipFile(wheel) as source,
        zipfile.ZipFile(tmp_path / wheel.name, "w") as dest,
    ):
        if missing.startswith("licenses/"):
            missing = next(
                name for name in source.namelist() if name.endswith("/" + missing)
            )
        assert missing in source.namelist()
        for name in source.namelist():
            if name != missing:
                dest.writestr(name, source.read(name))
    with pytest.raises(ValueError, match="resource|license"):
        dist.check_archives(tmp_path)


def test_reject_unexpected_artifacts(archives, tmp_path):
    shutil.copytree(archives, tmp_path, dirs_exist_ok=True)
    (tmp_path / "stale.whl").touch()
    with pytest.raises(ValueError, match="exactly one"):
        dist.check_archives(tmp_path)


def test_release_workflow_privilege_boundary():
    # YAML is already a runtime dependency of the report renderer. BaseLoader
    # keeps YAML 1.1's `on` key from being interpreted as a boolean.
    import yaml

    workflow = yaml.load(
        (ROOT / ".github/workflows/release.yml").read_text(), Loader=yaml.BaseLoader
    )
    assert workflow["on"] == {"push": {"tags": ["v*"]}}
    assert workflow["permissions"] == {"contents": "read"}
    assert workflow["concurrency"]["cancel-in-progress"] == "false"
    build, publish = workflow["jobs"]["build"], workflow["jobs"]["publish"]
    assert "id-token" not in build.get("permissions", {})
    assert publish["needs"] == "build"
    assert publish["permissions"] == {"id-token": "write"}
    assert publish["environment"]["name"] == "pypi"
    assert build["if"] == publish["if"]
    assert guard.REPOSITORY in publish["if"]
    download, upload = publish["steps"]
    assert download["uses"].startswith("actions/download-artifact@")
    assert download["with"] == {
        "name": "${{ needs.build.outputs.artifact-name }}",
        "path": "dist",
    }
    assert upload["uses"].startswith("pypa/gh-action-pypi-publish@")
    assert upload["with"] == {"attestations": "true"}
    assert not any("run" in step for step in publish["steps"])


def test_schema_resources_in_wheel(archives):
    import zipfile

    with zipfile.ZipFile(next(archives.glob("*.whl"))) as wheel:
        names = wheel.namelist()
        assert "build_anatomy/schemas/v1/run.json" in names
