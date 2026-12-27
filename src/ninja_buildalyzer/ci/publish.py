"""Rebuild the Pages catalog from retained artifacts, without executing them.

The publisher runs on the default branch and only accepts artifacts from our
own default-branch push/manual workflows. PR code runs in the separate build
job, which has neither Pages permissions nor access to publication credentials.
"""

from __future__ import annotations

import argparse
from html import escape
import json
from pathlib import Path, PurePosixPath
import shutil
import stat
import tempfile
from urllib.parse import quote
import zipfile

from .github import GitHub, repository_name, sha
from .compare import copy_assets, page

PACKAGES = {
    "numpy",
    "pywavelets",
    "scipy",
    "matplotlib",
    "scikit-learn",
    "scikit-image",
}
MAX_SITE_BYTES = 900 * 1024**2  # Leave headroom under GitHub Pages' 1 GB limit.


def extract(archive: Path, destination: Path, budget: int) -> int:
    """Reject traversal, symlinks, and oversized archives before writing anything."""
    with zipfile.ZipFile(archive) as zipped:
        members = zipped.infolist()
        size = sum(info.file_size for info in members)
        if size > budget:
            raise ValueError("Report exceeds publication size budget")
        for info in members:
            path = PurePosixPath(info.filename)
            if path.is_absolute() or ".." in path.parts or "\\" in info.filename:
                raise ValueError("Unsafe report archive path")
            mode = info.external_attr >> 16
            if stat.S_ISLNK(mode):
                raise ValueError("Report archives must not contain symlinks")
        zipped.extractall(destination)
    return size


def trusted_run(run: dict, repository: str, branch: str, workflow: str) -> bool:
    return (
        run.get("head_repository", {}).get("full_name", "").lower()
        == repository.lower()
        and run.get("head_branch") == branch
        and run.get("event") in ("push", "workflow_dispatch")
        and run.get("path") == f".github/workflows/{workflow}"
        and run.get("status") == "completed"
    )


def report_path(manifest: dict, run: dict) -> str:
    if manifest.get("kind") != "pull-request":
        raise ValueError("Not a PR report")
    repository = repository_name(manifest["repository"])
    number = int(manifest["pr"])
    run_id, attempt = int(manifest["run_id"]), int(manifest["run_attempt"])
    if number < 1 or run_id != run["id"] or attempt < 1 or attempt > run["run_attempt"]:
        raise ValueError("Report manifest does not match its workflow run")
    architecture = manifest["architecture"]
    if architecture not in ("aarch64", "x86_64"):
        raise ValueError("Unknown report architecture")
    sha(manifest["head_sha"])
    sha(manifest["baseline_sha"])
    return f"prs/{repository}/{number}/{run_id}-{attempt}/{architecture}"


def publish(client: GitHub, destination: Path, keep: int = 10) -> None:
    if keep < 1:
        raise ValueError("At least one PR report must be retained")
    destination.mkdir(parents=True, exist_ok=False)
    branch = client.repo_get("")["default_branch"]
    links, seen_packages, seen_prs = [], set(), set()
    budget = MAX_SITE_BYTES
    # Artifacts are newest first. Query their originating runs rather than
    # trusting artifact names or workflow_run's user-controlled payload alone.
    runs = {}
    for artifact in client.pages("actions/artifacts", "artifacts"):
        name = artifact["name"]
        package = name.removesuffix("-report")
        is_package = name.endswith("-report") and package in PACKAGES
        is_pr = name.startswith("pr-report-")
        if artifact["expired"] or not (is_package or is_pr):
            continue
        if (is_package and package in seen_packages) or (
            is_pr and len(seen_prs) >= keep
        ):
            continue
        run_id = artifact["workflow_run"]["id"]
        if run_id not in runs:
            runs[run_id] = client.repo_get(f"actions/runs/{run_id}")
        run = runs[run_id]
        if not trusted_run(
            run,
            client.repository,
            branch,
            "build-reports.yml" if is_package else "pr-reports.yml",
        ):
            continue
        with tempfile.TemporaryDirectory() as temporary:
            temporary = Path(temporary)
            archive, extracted = temporary / "report.zip", temporary / "report"
            client.download_artifact(artifact["id"], archive)
            try:
                size = extract(archive, extracted, budget)
                if not (extracted / "index.html").is_file():
                    raise ValueError("Missing report landing page")
                if is_pr:
                    manifest = json.loads(
                        (extracted / "report-manifest.json").read_text()
                    )
                    path = report_path(manifest, run)
                    if path in seen_prs:
                        continue
                    label = f"{manifest['repository']} #{manifest['pr']} · {manifest['architecture']} · run {run_id}/{manifest['run_attempt']} · {manifest['status']}"
                else:
                    path, label = package, package
            except (ValueError, KeyError, OSError, zipfile.BadZipFile) as exc:
                print(f"Skipping artifact {artifact['id']}: {exc}")
                continue
            shutil.copytree(extracted, destination / path)
            budget -= size
            links.append((path, label))
            if is_pr:
                seen_prs.add(path)
            else:
                seen_packages.add(package)
    if not links:
        raise ValueError(
            "No eligible reports; refusing to replace the published site with an empty catalog"
        )
    copy_assets(destination)
    body = "<p>Latest package reports and recent manually requested PR comparisons.</p><ul>"
    for path, label in links:
        body += (
            f'<li><a href="{quote(path, safe="/")}/index.html">{escape(label)}</a></li>'
        )
    body += "</ul><p>Reports are rebuilt from retained Actions artifacts. Expired artifacts disappear from this catalog on the next publication.</p>"
    (destination / "index.html").write_text(page("Build reports", body))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--repository", required=True, type=repository_name)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--keep", type=int, default=10)
    args = parser.parse_args()
    publish(GitHub(args.repository), args.output, args.keep)


if __name__ == "__main__":
    main()
