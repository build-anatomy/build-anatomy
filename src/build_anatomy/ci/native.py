"""Build pinned release/development Meson or CMake projects for the public catalog."""

from __future__ import annotations

import argparse
from datetime import datetime, timezone
import json
import os
from pathlib import Path
import platform
import shutil
import subprocess
import tomllib
import time
import re

from .github import sha
from .logs import run_logged
from ..drivers.meson import run_native
from ..drivers.cmake import run_native as run_cmake
from ..buildsystems import read_metadata

CHANNELS = ("release", "dev")


def recipes():
    return tomllib.loads(Path(__file__).with_name("native_projects.toml").read_text())


def recipe_for(project, channel="dev"):
    """Resolve checked-in pins only; never let a CI build follow a moving ref."""
    if channel not in CHANNELS:
        raise ValueError(f"Unknown channel: {channel}")
    project_recipe = recipes()[project]
    result = {k: v for k, v in project_recipe.items() if k not in CHANNELS}
    result.update(project_recipe[channel])
    result.setdefault("build_system", "meson")
    if result["build_system"] not in {"meson", "cmake"}:
        raise ValueError("Unsupported native build system")
    sha(result["revision"])
    return result


def git_output(source, *args):
    return subprocess.check_output(["git", "-C", str(source), *args], text=True).strip()


def run(
    project,
    output,
    *,
    compilers,
    capture=True,
    source=None,
    channel="dev",
    site_url=None,
):
    recipe = recipe_for(project, channel)
    system = recipe["build_system"]
    checkout_started = time.monotonic()
    output = output.resolve()
    output.mkdir(parents=True, exist_ok=False)
    from ..model import new_id

    metadata = dict(
        measurement_id=new_id(),
        schema_version=1,
        kind="native",
        project=project,
        channel=channel,
        profile=system,
        generator="Ninja",
        source_mode="provided" if source is not None else "checkout",
        repository=recipe["repository"],
        version=recipe["version"],
        source=dict(
            kind="git",
            sha=recipe["revision"],
            version=recipe["version"],
            committed_at=recipe["committed_at"],
        ),
        run_id=os.environ.get("GITHUB_RUN_ID", "0"),
        run_attempt=os.environ.get("GITHUB_RUN_ATTEMPT", "1"),
        status="pending",
    )
    if channel == "release":
        metadata["source"].update(tag=recipe["tag"], released_at=recipe["released_at"])
    else:
        metadata["source"]["branch"] = recipe["branch"]
    try:
        if source is None:
            source = output / "source"
            source.mkdir()
            # Fetch the tag for releases so its peeled commit is verified, too.
            # Development snapshots fetch the SHA, not today's branch head.
            ref = (
                f"refs/tags/{recipe['tag']}:refs/tags/{recipe['tag']}"
                if channel == "release"
                else recipe["revision"]
            )
            for name, args in [
                ("init", ["git", "init", str(source)]),
                (
                    "fetch",
                    [
                        "git",
                        "-C",
                        str(source),
                        "-c",
                        "http.lowSpeedLimit=100",
                        "-c",
                        "http.lowSpeedTime=60",
                        "fetch",
                        "--depth=1",
                        recipe["repository"],
                        ref,
                    ],
                ),
                (
                    "checkout",
                    ["git", "-C", str(source), "checkout", "--detach", "FETCH_HEAD"],
                ),
            ]:
                status = run_logged(args, output / f"{name}.log")
                if status:
                    metadata.update(
                        status="failed", error=f"{name} exited with status {status}"
                    )
                    return status
        # --source is offline but still must match the pin and contain clean
        # source. A dirty checkout must not be published under an immutable SHA.
        source = source.resolve()
        revision = git_output(source, "rev-parse", "HEAD")
        if revision != recipe["revision"]:
            raise ValueError(
                f"{project} source is {revision}, expected {recipe['revision']}"
            )
        if git_output(source, "status", "--porcelain"):
            raise ValueError("Pinned source checkout must be clean")
        if (
            channel == "release"
            and git_output(source, "rev-parse", f"{recipe['tag']}^{{commit}}")
            != revision
        ):
            raise ValueError("Release tag does not match the pinned commit")
        actual_date = git_output(source, "show", "-s", "--format=%cI", "HEAD")
        if datetime.fromisoformat(actual_date) != datetime.fromisoformat(
            recipe["committed_at"]
        ):
            raise ValueError("Pinned source date does not match the commit")
        checkout_s = time.monotonic() - checkout_started
        metadata["environment"] = dict(
            architecture=platform.machine(),
            system=platform.system(),
            cpu_count=len(os.sched_getaffinity(0))
            if hasattr(os, "sched_getaffinity")
            else os.cpu_count(),
            compilers={
                k: subprocess.check_output([v, "--version"], text=True).splitlines()[0]
                for k, v in compilers.items()
                if v
            },
            setup_args=[
                "--buildtype=release"
                if system == "meson"
                else "-DCMAKE_BUILD_TYPE=Release",
                *recipe["setup_args"],
            ],
            profile=f"conda-forge-{system}-v1",
            generator="Ninja",
            build_system=system,
        )
        cpuinfo = Path("/proc/cpuinfo")
        if cpuinfo.exists():
            metadata["environment"]["cpu_model"] = sorted(
                {
                    line.strip()
                    for line in cpuinfo.read_text().splitlines()
                    if line.startswith(
                        (
                            "model name",
                            "CPU implementer",
                            "CPU architecture",
                            "CPU variant",
                            "CPU part",
                            "CPU revision",
                            "Hardware",
                        )
                    )
                }
            )
        # Record the locked native environment, including external dependencies.
        prefix = os.environ.get("CONDA_PREFIX")
        if prefix:
            metadata["dependencies"] = sorted(
                p.stem for p in (Path(prefix) / "conda-meta").glob("*.json")
            )
        label = recipe.get("tag", f"{recipe.get('branch')} @ {revision[:10]}")
        driver = run_cmake if system == "cmake" else run_native
        status = driver(
            source,
            output / "build",
            output / "run",
            setup_args=recipe["setup_args"],
            capture=capture,
            compilers=compilers,
            site_url=site_url,
            title=f"{recipe['name']} · {channel} · {label}",
        )
        metadata["status"] = "success" if status == 0 else "failed"
        if status:
            return status
        site = output / "run/report/site"
        document = json.loads((site / "metrics.json").read_text())
        timings = document["metadata"]["timings_s"]
        timings["checkout"] = checkout_s
        metadata["timings_s"] = timings
        info = read_metadata(output / "build", system)
        version = info.project_version
        if recipe.get("version_file"):
            # Some projects never set project(VERSION), so File API correctly
            # leaves it unknown. The catalog verifies a recipe-specific source
            # declaration at the already verified SHA; the generic reader does
            # not try to parse arbitrary CMake code or guess a version.
            matches = re.findall(
                recipe["version_pattern"], (source / recipe["version_file"]).read_text()
            )
            if len(matches) != 1:
                raise ValueError("Cannot verify the pinned project's source version")
            version = matches[0]
        metadata["build_version"] = version
        if version != recipe["version"]:
            raise ValueError(
                f"Built version {version} does not match pin {recipe['version']}"
            )
        metadata["report_size_bytes"] = sum(
            p.stat().st_size for p in site.rglob("*") if p.is_file()
        )
        metadata["generated_at"] = datetime.now(timezone.utc).isoformat()
        document["metadata"] = metadata
        (site / "metrics.json").write_text(json.dumps(document, indent=2) + "\n")
        (site / "report-manifest.json").write_text(
            json.dumps(metadata, indent=2) + "\n"
        )
        shutil.copy2(site / "metrics.json", output / "run/data/metrics.json")
        return 0
    except Exception as exc:
        metadata.update(status="failed", error=str(exc))
        raise
    finally:
        from ..model.context import write_context

        write_context(metadata, output)
        (output / "metadata.json").write_text(json.dumps(metadata, indent=2) + "\n")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--project", choices=recipes(), required=True)
    parser.add_argument("--channel", choices=CHANNELS, default="dev")
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument(
        "--source", type=Path, help="Clean checkout at the pinned revision (offline)"
    )
    parser.add_argument("--site-url")
    parser.add_argument("--cc")
    parser.add_argument("--cxx")
    parser.add_argument("--no-capture", action="store_true")
    args = parser.parse_args()
    # Reproducible showcase settings; explicit compiler paths bypass Meson's
    # automatic ccache detection. Do not inherit caller optimization/debug flags.
    for key in ("CFLAGS", "CXXFLAGS", "CPPFLAGS", "LDFLAGS", "NINJAFLAGS", "MAKEFLAGS"):
        os.environ.pop(key, None)
    os.environ.update(CCACHE_DISABLE="1", SCCACHE_DISABLE="1")
    from .._measure import exit_with_status

    exit_with_status(
        run(
            args.project,
            args.output,
            source=args.source,
            channel=args.channel,
            site_url=args.site_url,
            capture=not args.no_capture,
            compilers={
                "CC": args.cc or shutil.which("cc"),
                "CXX": args.cxx or shutil.which("c++"),
            },
        )
    )


if __name__ == "__main__":
    main()
