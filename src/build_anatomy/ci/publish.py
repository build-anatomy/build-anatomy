"""Rebuild the Pages catalog from retained artifacts, without executing them.

The publisher is a dependent job in main CI, after validation passes. It only accepts
artifacts from our own default-branch catalog and manual PR workflows. PR code runs in
the separate build job, which has neither Pages permissions nor access to
publication credentials.
"""

from __future__ import annotations

import argparse
from datetime import datetime, timedelta, timezone
import json
import math
import os
import time
from pathlib import Path, PurePosixPath
import shutil
import stat
import tempfile
import zipfile

from .github import GitHub, repository_name, sha
from .landing import (
    PROJECTS,
    NATIVE_PROJECTS,
    PYTHON_SHOWCASE,
    NATIVE_SHOWCASE,
    write_landing,
)
from .native import recipes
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
    # Explicit callers may include a run whose producer jobs have finished.
    # Main CI does not use this exception: report workflows run independently,
    # so it only consumes completed runs, never a matrix still uploading.
    ready = run.get("status") == "completed" or (
        current_run_id is not None
        and run.get("id") == current_run_id
        and run.get("status") == "in_progress"
    )
    # Historical catalog pushes remain usable until retention expires. Schedule
    # is intentionally *not* a global event permission for artifact producers.
    events = {
        "build-reports.yml": {"push", "workflow_dispatch", "schedule"},
        "pr-reports.yml": {"workflow_dispatch"},
    }.get(workflow, set())
    return (
        run.get("conclusion") != "cancelled"
        and (run.get("head_repository") or {}).get("full_name", "").lower()
        == repository.lower()
        and run.get("head_branch") == branch
        and run.get("event") in events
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
    if manifest.get("comparison_mode") in {"target-tip-merge", "cached-dev-merge"}:
        sha(manifest["tested_merge_sha"])
        sha(manifest["base_tip_sha"])
        if (
            not isinstance(manifest.get("target_ref"), str)
            or not manifest["target_ref"]
        ):
            raise ValueError("Missing PR target branch")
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
    from .python_recipes import profile_for
    from ..drivers.wheel import BACKENDS

    profile = profile_for(package)
    # Old Meson manifests predate explicit backend fields; new backends must
    # always provide them. Never trust an artifact to choose its own recipe.
    default = profile if profile == "meson-python" else None
    if (
        package not in PACKAGES
        or manifest.get("profile", default) != profile
        or manifest.get("backend", BACKENDS[default] if default is not None else None)
        != BACKENDS[profile]
    ):
        raise ValueError("Package backend does not match the trusted recipe")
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


def native_artifact(name: str) -> tuple[str, str] | None:
    for project in NATIVE_PROJECTS:
        for channel in ("release", "dev"):
            if name == f"native-{project}-{channel}-report":
                return project, channel
    return None


def native_entry(manifest: dict, project: str, channel: str, run: dict) -> dict:
    """Validate identity, not current pins: older successful snapshots are valid.

    This allowlist is separate from the Python recipe registry. Never infer a
    native site from a generic '-report' suffix or publish its raw evidence.
    """
    from datetime import datetime

    if not isinstance(manifest, dict):
        raise ValueError("Native manifest must be an object")
    if (
        manifest.get("schema_version") != 1
        or manifest.get("kind") != "native"
        or manifest.get("project") != project
        or manifest.get("channel") != channel
        or manifest.get("profile") != recipes()[project].get("build_system", "meson")
        or manifest.get("repository") != recipes()[project]["repository"]
        or manifest.get("status") != "success"
        or not isinstance(manifest.get("version"), str)
        or not manifest["version"]
        or int(manifest.get("run_id", 0)) != run["id"]
        or not 1 <= int(manifest.get("run_attempt", 0)) <= run["run_attempt"]
    ):
        raise ValueError("Native manifest does not match its artifact/run")
    origin = manifest["source"]
    if not isinstance(origin, dict):
        raise ValueError("Native source identity must be an object")
    sha(origin["sha"])
    datetime.fromisoformat(origin["committed_at"])
    if origin["version"] != manifest["version"] or origin.get("kind") != "git":
        raise ValueError("Inconsistent native source identity")
    if channel == "release":
        if not isinstance(origin.get("tag"), str) or not origin["tag"]:
            raise ValueError("Missing release tag")
        datetime.fromisoformat(origin["released_at"])
    elif not isinstance(origin.get("branch"), str) or not origin["branch"]:
        raise ValueError("Missing development branch")
    environment = manifest["environment"]
    if not isinstance(environment, dict):
        raise ValueError("Native build context must be an object")
    if (
        environment["architecture"] != "aarch64"
        or environment["system"] != "Linux"
        or not environment["compilers"]
        or not environment["setup_args"]
        or (
            manifest["profile"] == "cmake"
            and (
                manifest.get("generator") != "Ninja"
                or environment.get("generator") != "Ninja"
            )
        )
    ):
        raise ValueError("Missing or unsupported native build context")
    return {
        "kind": "native",
        "project": project,
        "channel": channel,
        "path": f"native/{project}/{channel}",
        "version": manifest["version"],
        "source": origin,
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
    require_complete_catalog: bool = False,
    allow_empty_catalog: bool = False,
) -> None:
    started = time.monotonic()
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
    reports, seen_packages, seen_prs, seen_native = [], set(), set(), set()
    budget = MAX_SITE_BYTES
    # Artifacts are newest first. Query their originating runs rather than
    # trusting artifact names or workflow_run's user-controlled payload alone.
    runs = {}
    for artifact in client.pages("actions/artifacts", "artifacts"):
        name = artifact["name"]
        package_key = package_artifact(name)
        is_package = package_key is not None
        native_key = native_artifact(name)
        is_native = native_key is not None
        is_pr = name.startswith("pr-report-")
        if artifact["expired"] or not (is_package or is_native or is_pr):
            continue
        if (
            (is_native and native_key in seen_native)
            or (is_package and package_key in seen_packages)
            or (is_pr and len(seen_prs) >= keep)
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
            "build-reports.yml" if is_package or is_native else "pr-reports.yml",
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
                manifest = {}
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
                elif is_native:
                    manifest = json.loads(
                        (extracted / "report-manifest.json").read_text()
                    )
                    entry = native_entry(manifest, *native_key, run)
                    path = entry["path"]
                else:
                    assert (
                        package_key is not None
                    )  # Non-package names were filtered above.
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
                if is_native or (is_package and package_key[1] != "legacy"):
                    from ..comparison_payload import check_manifest

                    entry["comparison_data"] = (
                        "available"
                        if check_manifest(extracted, manifest)
                        else "display-only"
                    )
            except (
                ValueError,
                TypeError,
                KeyError,
                OSError,
                zipfile.BadZipFile,
            ) as exc:
                print(f"Skipping artifact {artifact['id']}: {exc}")
                continue
            shutil.copytree(extracted, destination / path)
            budget -= size
            entry["created_at"] = artifact.get("created_at")
            reports.append(entry)
            if is_pr:
                seen_prs.add(path)
            elif is_native:
                seen_native.add(native_key)
            else:
                seen_packages.add(package_key)
    if not reports and not allow_empty_catalog:
        raise ValueError(
            "No eligible reports; refusing to replace the published site with an empty catalog"
        )
    expected = {f"{p}/{c}" for p in PYTHON_SHOWCASE for c in ("release", "dev")} | {
        f"native/{p}/{c}" for p in NATIVE_SHOWCASE for c in ("release", "dev")
    }
    missing = expected - {r["path"] for r in reports}
    if missing:
        print(
            "WARNING: Missing catalog slots (no retained valid report): "
            + ", ".join(sorted(missing))
        )
    if require_complete_catalog and missing:
        raise ValueError(
            "Assembly-only refresh needs retained reports for every active release/dev slot. "
            "Run a full Build Reports refresh first. Missing: "
            + ", ".join(sorted(missing))
        )
    stale = []
    cutoff = datetime.now(timezone.utc) - timedelta(days=14)
    for entry in reports:
        created = entry.get("created_at")
        if created and datetime.fromisoformat(created.replace("Z", "+00:00")) < cutoff:
            stale.append(entry["path"])
            print(
                f"WARNING: Stale report {entry['path']} (artifact created {created}); refresh Build Reports."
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
    summary = {
        "assembly_s": time.monotonic() - started,
        "missing": sorted(missing),
        "stale": sorted(stale),
        "reports": [
            {
                "path": r["path"],
                "run_id": r.get("run_id"),
                "selection": "current run"
                if current_run_id is not None and r.get("run_id") == current_run_id
                else "retained report",
            }
            for r in reports
        ],
    }
    (destination / "publication-summary.json").write_text(
        json.dumps(summary, indent=2) + "\n"
    )
    lines = [
        "### Catalog assembly",
        "",
        f"Assembly: {summary['assembly_s']:.1f} s.",
        "",
        "Report | Selected from",
        "--- | ---",
    ]
    lines.extend(
        f"{r['path']} | {r['selection']} (run {r['run_id']})"
        for r in summary["reports"]
    )
    if missing:
        lines += ["", "Missing slots: " + ", ".join(sorted(missing))]
    if stale:
        lines += ["", "Older than 14 days: " + ", ".join(sorted(stale))]
    text = "\n".join(lines) + "\n"
    print(text)
    if path := os.environ.get("GITHUB_STEP_SUMMARY"):
        with Path(path).open("a") as stream:
            stream.write(text)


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
    parser.add_argument(
        "--require-complete-catalog",
        action="store_true",
        help="Fail assembly-only refreshes if an active release/dev report is missing",
    )
    parser.add_argument(
        "--allow-empty-catalog",
        action="store_true",
        help="Allow documentation publication before any report artifacts exist or after they expire",
    )
    args = parser.parse_args()
    publish(
        GitHub(args.repository),
        args.output,
        args.keep,
        minimum_duration=args.minimum_duration,
        change_threshold=args.change_threshold,
        current_run_id=args.current_run,
        require_complete_catalog=args.require_complete_catalog,
        allow_empty_catalog=args.allow_empty_catalog,
    )


if __name__ == "__main__":
    main()
