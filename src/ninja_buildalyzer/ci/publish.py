"""Rebuild the Pages catalog from retained artifacts, without executing them.

The publisher is a dependent job in the build workflow. It only accepts
artifacts from our own default-branch push/manual workflows. PR code runs in
the separate build job, which has neither Pages permissions nor access to
publication credentials.
"""

from __future__ import annotations

import argparse
import json
import math
from pathlib import Path, PurePosixPath
import shutil
import stat
import tempfile
import zipfile

from .github import GitHub, repository_name, sha
from .landing import PROJECTS, write_landing
from .version_compare import publish_comparisons

PACKAGES = set(PROJECTS)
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


def trusted_run(
    run: dict,
    repository: str,
    branch: str,
    workflow: str,
    *,
    current_run_id: int | None = None,
) -> bool:
    # The current run cannot finish until this deployment job finishes. Its
    # build jobs have already uploaded their artifacts (enforced by `needs`).
    # Other runs must still be completed: never publish a partially built matrix
    # from an unrelated run that happens to be uploading at the same time.
    ready = run.get("status") == "completed" or (
        current_run_id is not None
        and run.get("id") == current_run_id
        and run.get("status") == "in_progress"
    )
    return (
        (run.get("head_repository") or {}).get("full_name", "").lower()
        == repository.lower()
        and run.get("head_branch") == branch
        and run.get("event") in ("push", "workflow_dispatch")
        and run.get("path") == f".github/workflows/{workflow}"
        and ready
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


def package_artifact(name: str) -> tuple[str, str] | None:
    for package in PACKAGES:
        for channel in ("release", "dev"):
            if name == f"{package}-{channel}-report":
                return package, channel
        # Keep older reports accessible during the first release/dev rollout.
        if name == f"{package}-report":
            return package, "legacy"
    return None


def package_entry(manifest: dict, package: str, channel: str, run: dict) -> dict:
    if (
        manifest.get("schema_version") != 1
        or manifest.get("kind") != "package"
        or manifest.get("package") != package
        or manifest.get("channel") != channel
        or manifest.get("status") != "success"
        or not manifest.get("version")
        or int(manifest.get("run_id", 0)) != run["id"]
        or not 1 <= int(manifest.get("run_attempt", 0)) <= run["run_attempt"]
    ):
        raise ValueError("Package manifest does not match its artifact/run")
    if channel == "dev":
        sha(manifest["source"]["sha"])
    elif manifest["source"]["version"] != manifest["version"]:
        raise ValueError("Release manifest has inconsistent versions")
    return {
        "kind": "package",
        "package": package,
        "channel": channel,
        "path": f"{package}/{channel}",
        "version": manifest["version"],
        "source": manifest["source"],
        "run_id": run["id"],
        "run_attempt": int(manifest["run_attempt"]),
    }


def publish(
    client: GitHub,
    destination: Path,
    keep: int = 10,
    *,
    minimum_duration: float = 5,
    change_threshold: float = 20,
    current_run_id: int | None = None,
) -> None:
    if current_run_id is not None and current_run_id < 1:
        raise ValueError("Current workflow run ID must be positive")
    if keep < 1:
        raise ValueError("At least one PR report must be retained")
    if (
        not math.isfinite(minimum_duration)
        or minimum_duration < 0
        or not math.isfinite(change_threshold)
        or change_threshold <= 0
    ):
        raise ValueError(
            "Minimum duration must be nonnegative and change threshold positive"
        )
    destination.mkdir(parents=True, exist_ok=False)
    branch = client.repo_get("")["default_branch"]
    reports, seen_packages, seen_prs = [], set(), set()
    budget = MAX_SITE_BYTES
    # Artifacts are newest first. Query their originating runs rather than
    # trusting artifact names or workflow_run's user-controlled payload alone.
    runs = {}
    for artifact in client.pages("actions/artifacts", "artifacts"):
        name = artifact["name"]
        package_key = package_artifact(name)
        is_package = package_key is not None
        is_pr = name.startswith("pr-report-")
        if artifact["expired"] or not (is_package or is_pr):
            continue
        if (is_package and package_key in seen_packages) or (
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
            current_run_id=current_run_id,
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
                    entry = {
                        "kind": "pr",
                        "path": path,
                        **{
                            key: manifest.get(key, "")
                            for key in (
                                "repository",
                                "pr",
                                "title",
                                "architecture",
                                "status",
                                "run_attempt",
                            )
                        },
                        "run_id": run_id,
                    }
                else:
                    package, channel = package_key
                    if channel == "legacy":
                        entry = {
                            "kind": "package",
                            "package": package,
                            "channel": channel,
                            "path": f"{package}/legacy",
                        }
                    else:
                        manifest = json.loads(
                            (extracted / "report-manifest.json").read_text()
                        )
                        entry = package_entry(manifest, package, channel, run)
                    path = entry["path"]
            except (ValueError, KeyError, OSError, zipfile.BadZipFile) as exc:
                print(f"Skipping artifact {artifact['id']}: {exc}")
                continue
            shutil.copytree(extracted, destination / path)
            budget -= size
            entry["created_at"] = artifact.get("created_at")
            reports.append(entry)
            if is_pr:
                seen_prs.add(path)
            else:
                seen_packages.add(package_key)
    if not reports:
        raise ValueError(
            "No eligible reports; refusing to replace the published site with an empty catalog"
        )
    # Preserve old /package/ bookmarks, while each channel has a distinct site.
    for package in PACKAGES:
        channels = {r["channel"] for r in reports if r.get("package") == package}
        channel = next((c for c in ("release", "dev", "legacy") if c in channels), None)
        if channel:
            (destination / package / "index.html").write_text(
                f'<!doctype html><meta charset="utf-8"><meta http-equiv="refresh" content="0;url={channel}/index.html">'
                f'<a href="{channel}/index.html">Open {package} report</a>'
            )
    comparisons = publish_comparisons(
        destination, reports, minimum=minimum_duration, threshold=change_threshold
    )
    write_landing(destination, reports, client.repository, comparisons=comparisons)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--repository", required=True, type=repository_name)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--keep", type=int, default=10)
    parser.add_argument(
        "--minimum-duration",
        type=float,
        default=5,
        help="Minimum target duration in either build (seconds)",
    )
    parser.add_argument(
        "--change-threshold",
        type=float,
        default=20,
        help="Relative change to flag for review (percent)",
    )
    parser.add_argument(
        "--current-run",
        type=int,
        help="Current workflow run, whose build jobs have completed before this deployment job",
    )
    args = parser.parse_args()
    publish(
        GitHub(args.repository),
        args.output,
        args.keep,
        minimum_duration=args.minimum_duration,
        change_threshold=args.change_threshold,
        current_run_id=args.current_run,
    )


if __name__ == "__main__":
    main()
