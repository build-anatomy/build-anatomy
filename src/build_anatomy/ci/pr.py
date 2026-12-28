"""Trusted host controller for manually requested, native PR wheel builds."""

from __future__ import annotations

import argparse
import json
import os
from pathlib import Path
import platform
import shutil
import subprocess
import sys
from datetime import datetime, timezone

from .github import GitHub, repository_name, sha
from .logs import run_logged
from .baseline import default_site_url, published_baseline

# From pypa/cibuildwheel's pinned_docker_images.cfg, 2026.12.19-1.
# Pin the compiler/sysroot as well as Python's ABI; never silently use :latest.
IMAGES = {
    "aarch64": "quay.io/pypa/manylinux_2_28_aarch64@sha256:1f465d74b21124b939ef162897c89b92d97d287e3e82480618edd5a9ae5126a6",
    "x86_64": "quay.io/pypa/manylinux_2_28_x86_64@sha256:70ef1f19865cfe172f19bc340a8937d119f29a00822803ae3f1880a6e5ae4de7",
}
PYTHON = "/opt/python/cp313-cp313/bin/python"


def git(*args: str, cwd: Path) -> str:
    # Public checkouts need no token. In particular, never persist the workflow
    # credential in a repository that will be mounted in the build container.
    env = {k: v for k, v in os.environ.items() if k not in ("GH_TOKEN", "GITHUB_TOKEN")}
    return subprocess.check_output(["git", *args], cwd=cwd, env=env, text=True).strip()


def resolve(repository: str, number: int, destination: Path) -> dict:
    repository = repository_name(repository)
    if number < 1:
        raise ValueError("PR number must be positive")
    pr = GitHub(repository).repo_get(f"pulls/{number}")
    if pr["base"]["repo"]["private"]:
        raise ValueError("Only public repositories are supported")
    head, tip = sha(pr["head"]["sha"]), sha(pr["base"]["sha"])
    destination.mkdir(parents=True)
    git("init", "--quiet", cwd=destination)
    git(
        "remote",
        "add",
        "origin",
        f"https://github.com/{repository}.git",
        cwd=destination,
    )
    # Fetch the captured SHAs, not a moving PR ref. Full history is needed for
    # merge-base; blobs can remain lazy until the independent checkouts need them.
    git(
        "fetch",
        "--quiet",
        "--filter=blob:none",
        "--no-tags",
        "origin",
        head,
        tip,
        cwd=destination,
    )
    base = sha(git("merge-base", head, tip, cwd=destination))
    from ..impact import parse_changed_files

    # Capture the exact merge-base → head diff, not GitHub's moving PR state.
    changed = subprocess.check_output(
        [
            "git",
            "diff",
            "--name-status",
            "-z",
            "--find-renames",
            "--no-ext-diff",
            base,
            head,
            "--",
        ],
        cwd=destination,
    )
    return {
        "changed_files": parse_changed_files(changed),
        "repository": repository,
        "pr": number,
        "title": pr["title"],
        "pr_url": f"https://github.com/{repository}/pull/{number}",
        "head_sha": head,
        "base_tip_sha": tip,
        "baseline_sha": base,
    }


def checkout(repository: str, revision: str, destination: Path) -> None:
    # Independent .git directories avoid worktree references into an unmounted
    # host checkout, and isolate any writes made by either build backend.
    destination.mkdir(parents=True)
    git("init", "--quiet", cwd=destination)
    git(
        "remote",
        "add",
        "origin",
        f"https://github.com/{repository}.git",
        cwd=destination,
    )
    git("fetch", "--quiet", "--depth=1", "origin", sha(revision), cwd=destination)
    git("checkout", "--quiet", "--detach", "FETCH_HEAD", cwd=destination)
    git(
        "-c",
        "protocol.file.allow=never",
        "submodule",
        "update",
        "--init",
        "--recursive",
        "--depth=1",
        cwd=destination,
    )


def container_command(
    source: Path, output: Path, analyzer: Path, architecture: str
) -> list[str]:
    # Mount at identical absolute paths: resource records contain compiler cwd
    # and output signatures, which the host must match before cleaning the build.
    # No host environment, credentials, Docker socket, or other revision is shared.
    return [
        "docker",
        "run",
        "--rm",
        "--user",
        f"{os.getuid()}:{os.getgid()}",
        "--cap-drop=ALL",
        "--security-opt=no-new-privileges",
        "--mount",
        f"type=bind,src={source},dst={source}",
        "--mount",
        f"type=bind,src={output},dst={output}",
        "--mount",
        f"type=bind,src={analyzer},dst={analyzer},readonly",
        "--workdir",
        str(source),
        "--env",
        f"PYTHONPATH={analyzer / 'src'}",
        "--env",
        "PYTHONUNBUFFERED=1",
        IMAGES[architecture],
        "bash",
        "-euc",
        # Parameters are positional shell arguments, not interpolated code.
        '"$1" -m venv "$2/venv"\n'
        '"$2/venv/bin/python" -m pip install --no-cache-dir pip==26.0.1 build==1.3.0\n'
        'export PATH="$2/venv/bin:$PATH"\n'
        'exec "$2/venv/bin/python" -m build_anatomy.ci.wheel "$3" "$2"',
        "wheel-build",
        PYTHON,
        str(output),
        str(source),
    ]


# Keep policy (wheel discovery) at the CI entry point, not in the pipeline.
from .artifacts import collect_data  # noqa: E402,F401


def analyze(output: Path, report_dir: Path, title: str, *, site_url=None) -> dict:
    from .analysis import analyze_run

    wheels = list((output / "wheels").glob("*.whl"))
    return analyze_run(
        output,
        report_dir,
        title,
        site_url=site_url,
        wheel=wheels[0] if wheels else None,
    )


def run(
    repository: str,
    number: int,
    architecture: str,
    compare: bool,
    output: Path,
    *,
    reports_url: str | None = None,
) -> int:
    from .compare import write_comparison

    if platform.machine() != architecture:
        raise ValueError("Use a native runner matching the requested architecture")
    output = output.resolve()
    output.mkdir(parents=True, exist_ok=False)
    analyzer = Path(__file__).resolve().parents[3]
    metadata = resolve(repository, number, output / "resolution")
    metadata.update(
        kind="pull-request",
        architecture=architecture,
        image=IMAGES[architecture],
        python_abi="cp313-cp313",
        run_id=os.environ.get("GITHUB_RUN_ID", "0"),
        run_attempt=os.environ.get("GITHUB_RUN_ATTEMPT", "1"),
        generated_at=datetime.now(timezone.utc).isoformat(),
    )
    workflow_repo = os.environ.get("GITHUB_REPOSITORY")
    metadata["run_url"] = (
        f"https://github.com/{workflow_repo}/actions/runs/{metadata['run_id']}"
        if workflow_repo
        else ""
    )
    results = {}
    metadata["merge_base_sha"] = metadata["baseline_sha"]
    if not compare:
        # Snapshot the published baseline before starting the long build. Keep
        # it in comparison.json so later site deployments cannot silently swap
        # in a different main revision. A cache miss never triggers extra work.
        try:
            results["base"] = published_baseline(
                metadata["repository"],
                architecture,
                reports_url or default_site_url(workflow_repo),
                now=datetime.fromisoformat(metadata["generated_at"]),
            )
            metadata["baseline_sha"] = results["base"]["sha"]
            print(
                f"base: reusing published development build at {metadata['baseline_sha']}",
                flush=True,
            )
        except (OSError, ValueError, KeyError, TypeError) as exc:
            metadata["baseline_note"] = (
                f"Published development baseline unavailable: {exc}. Only head measurements are shown."
            )
            print(metadata["baseline_note"], flush=True)
    revisions = ([("base", metadata["baseline_sha"])] if compare else []) + [
        ("head", metadata["head_sha"])
    ]
    subprocess.run(["docker", "pull", IMAGES[architecture]], check=True)
    for label, revision in revisions:
        print(
            f"{label}: checking out {metadata['repository']} at {revision}", flush=True
        )
        source, work = output / f"source-{label}", output / f"work-{label}"
        work.mkdir()
        result = {"status": "failed", "sha": revision}
        try:
            checkout(metadata["repository"], revision, source)
            print(
                f"{label}: building wheel; log also saved to {work / 'container.log'}",
                flush=True,
            )
            status = run_logged(
                container_command(source, work, analyzer, architecture),
                work / "container.log",
            )
            if (work / "metadata.json").exists():
                result.update(json.loads((work / "metadata.json").read_text()))
            if status:
                result.update(
                    status="failed",
                    error=f"Container exited with status {status}; see container.log",
                )
            if (work / "build/.ninja_log").exists():
                print(f"{label}: generating report", flush=True)
                result["metrics"] = analyze(
                    work,
                    output / f"report-{label}",
                    f"{metadata['repository']} #{number}: {label}",
                )
                shutil.copytree(
                    output / f"report-{label}/site", output / f"site/{label}"
                )
                result["report"] = True
            if (work / "dependencies.txt").exists():
                result["dependencies"] = (
                    (work / "dependencies.txt").read_text().splitlines()
                )
        except Exception as exc:
            result.update(status="failed", error=str(exc))
            print(f"{label}: {exc}", file=sys.stderr)
        finally:
            collect_data(work, output / f"data/{label}")
        results[label] = result
        print(f"{label}: {result['status']}", flush=True)
        # Report/resource matching is finished. Release disk before the next build.
        shutil.rmtree(work)
        if source.exists():
            shutil.rmtree(source)
    metadata["status"] = (
        "success"
        if all(r["status"] == "success" for r in results.values())
        else "failed"
    )
    write_comparison(output / "site", metadata, results)
    (output / "data/comparison.json").write_text(
        json.dumps({"metadata": metadata, "results": results}, indent=2) + "\n"
    )
    return 0 if metadata["status"] == "success" else 1


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--repository", default="scipy/scipy", type=repository_name)
    parser.add_argument("--pr", required=True, type=int)
    parser.add_argument("--architecture", choices=IMAGES, default="aarch64")
    parser.add_argument(
        "--no-baseline",
        action="store_true",
        help="Reuse a recent published development build instead of rebuilding the merge-base",
    )
    parser.add_argument(
        "--reports-url",
        default=os.environ.get("REPORT_SITE_URL"),
        help="Published report site (defaults to this repository's GitHub Pages URL)",
    )
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    raise SystemExit(
        run(
            args.repository,
            args.pr,
            args.architecture,
            not args.no_baseline,
            args.output,
            reports_url=args.reports_url,
        )
    )


if __name__ == "__main__":
    main()
