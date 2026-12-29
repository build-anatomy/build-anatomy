"""Resolve, build, and report the release/development package matrix."""

from __future__ import annotations

import argparse
from datetime import datetime, timezone
from email.parser import BytesParser
import json
import os
from pathlib import Path
import platform
import subprocess
import sys
import time
from urllib.parse import quote, urlparse
from urllib.request import urlopen
import zipfile

from packaging.version import Version, InvalidVersion

from .github import GitHub, sha
from ..drivers.wheel import build_wheel, BACKENDS, MESON_ARGS
from .python_recipes import profile_for, settings, external_versions, verify

REPOSITORIES = {
    "pyzmq": "zeromq/pyzmq",
    "onnx": "onnx/onnx",
    "rapidfuzz": "rapidfuzz/RapidFuzz",
    "numpy": "numpy/numpy",
    "scipy": "scipy/scipy",
    "pywavelets": "PyWavelets/pywt",
    "matplotlib": "matplotlib/matplotlib",
    "scikit-learn": "scikit-learn/scikit-learn",
    "scikit-image": "scikit-image/scikit-image",
}
CHANNELS = ("release", "dev")
SETUP_ARGS = MESON_ARGS
COMPILERS = {
    "CC": "aarch64-conda-linux-gnu-cc",
    "CXX": "aarch64-conda-linux-gnu-c++",
    "FC": "aarch64-conda-linux-gnu-gfortran",
}


def latest_release(data: dict) -> tuple[str, dict]:
    """Select a stable, non-yanked source release, independent of Python's ABI.

    Pin the sdist URL/hash so pip cannot silently choose an older compatible
    release, a prerelease, or a cached wheel. An unsupported Python must fail.
    """
    candidates = []
    for value, files in data["releases"].items():
        try:
            version = Version(value)
        except InvalidVersion:
            continue
        if version.is_prerelease or version.is_devrelease:
            continue
        available = [f for f in files if not f.get("yanked")]
        if available:
            candidates.append((version, value, available))
    if not candidates:
        raise ValueError("No stable, non-yanked source release found")
    _, version, files = max(candidates, key=lambda x: x[0])
    sources = [f for f in files if f["packagetype"] == "sdist"]
    if not sources:
        raise ValueError(
            f"Latest release {version} has no non-yanked source distribution"
        )
    return version, sources[0]


def resolve(package: str, channel: str, output: Path) -> dict:
    repository = REPOSITORIES[package]
    if channel == "release":
        with urlopen(f"https://pypi.org/pypi/{package}/json", timeout=60) as response:
            data = json.load(response)
            version, source = latest_release(data)
        url = source["url"]
        if (
            urlparse(url).scheme != "https"
            or urlparse(url).hostname != "files.pythonhosted.org"
        ):
            raise ValueError("Expected a PyPI source distribution")
        digest = source["digests"]["sha256"]
        requirement = f"{url}#sha256={digest}"
        origin = {"kind": "pypi", "version": version, "url": url, "sha256": digest}
        # A release first becomes available when its first distribution is
        # uploaded, not when this report or a later wheel is built.
        uploaded = [
            datetime.fromisoformat(file["upload_time_iso_8601"].replace("Z", "+00:00"))
            for file in data["releases"][version]
            if file.get("upload_time_iso_8601")
        ]
        if uploaded:
            origin["released_at"] = min(uploaded).isoformat()
    elif channel == "dev":
        client = GitHub(repository)
        branch = client.repo_get("")["default_branch"]
        commit = client.repo_get(f"commits/{quote(branch, safe='')}")
        revision = sha(commit["sha"])
        # pip clones this exact commit, including recorded git submodules. Never
        # install a nightly wheel or a moving archive URL for a development build.
        requirement = f"git+https://github.com/{repository}.git@{revision}"
        origin = {"kind": "git", "branch": branch, "sha": revision}
        if date := commit.get("commit", {}).get("committer", {}).get("date"):
            origin["committed_at"] = date
    else:
        raise ValueError(f"Unknown channel: {channel}")
    output.mkdir(parents=True, exist_ok=False)
    metadata = {
        "schema_version": 1,
        "kind": "package",
        "package": package,
        "channel": channel,
        "repository": repository,
        "profile": profile_for(package),
        "backend": BACKENDS[profile_for(package)],
        "source": origin,
        "requirement": requirement,
        "run_id": os.environ.get("GITHUB_RUN_ID", "0"),
        "run_attempt": os.environ.get("GITHUB_RUN_ATTEMPT", "1"),
        "resolved_at": datetime.now(timezone.utc).isoformat(),
        "status": "pending",
    }
    (output / "metadata.json").write_text(json.dumps(metadata, indent=2) + "\n")
    return metadata


def wheel_version(wheel: Path) -> str:
    with zipfile.ZipFile(wheel) as archive:
        (name,) = [n for n in archive.namelist() if n.endswith(".dist-info/METADATA")]
        return str(BytesParser().parsebytes(archive.read(name))["Version"])


def build(output: Path, python: str) -> int:
    output = output.resolve()
    metadata = json.loads((output / "metadata.json").read_text())
    if (output / "build").exists() or (output / "resources").exists():
        raise ValueError("Each matrix job requires a fresh build and capture directory")
    # The analyzer runs in the default Pixi environment; the wheel interpreter
    # and compilers come from the selected wheel environment. Keep that distinction explicit.
    python = str(Path(python).absolute())
    metadata["environment"] = {
        "architecture": platform.machine(),
        "system": platform.system(),
        "python": subprocess.check_output(
            [python, "-c", "import sys; print(sys.version)"], text=True
        ).strip(),
        "cpu_count": len(os.sched_getaffinity(0)),
        "setup_args": SETUP_ARGS,
        "compilers": {
            key: subprocess.check_output(
                [command, "--version"], text=True
            ).splitlines()[0]
            for key, command in COMPILERS.items()
        },
        "profile": "conda-forge-pip-wheel-v1",
    }
    for filename in ("cpuinfo", "meminfo"):
        source = Path("/proc") / filename
        if source.exists():
            (output / f"{filename}.txt").write_text(source.read_text())
    cpuinfo = output / "cpuinfo.txt"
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
    profile = profile_for(metadata["package"])
    prefix = Path(python).parent.parent
    options, extra_env = settings(metadata["package"], prefix)
    environment = os.environ.copy()
    for key in (
        "CFLAGS",
        "CXXFLAGS",
        "FFLAGS",
        "FCFLAGS",
        "LDFLAGS",
        "NINJAFLAGS",
        "MAKEFLAGS",
        "CMAKE_BUILD_PARALLEL_LEVEL",
        "GH_TOKEN",
        "GITHUB_TOKEN",
    ):
        environment.pop(key, None)
    environment.update(extra_env)
    metadata.update(profile=profile, backend=BACKENDS[profile])
    metadata["environment"].update(
        setup_args=[o.replace(str(prefix), "${prefix}") for o in options]
        if options
        else SETUP_ARGS,
        profile="conda-forge-scikit-build-core-wheel-v1"
        if profile == "scikit-build-core"
        else "conda-forge-pip-wheel-v1",
    )
    if profile == "scikit-build-core":
        metadata["environment"].update(generator="Ninja", build_system="cmake")
        metadata["external_dependencies"] = external_versions(
            prefix, metadata["package"]
        )
    try:
        evidence = build_wheel(
            metadata["requirement"],
            python,
            output / "build",
            output,
            profile=profile,
            compilers=COMPILERS,
            setup_args=options,
            capture=True,
            expected_name=metadata["package"],
            expected_version=metadata["source"].get("version"),
            environment=environment,
        )
        if profile == "scikit-build-core":
            metadata["environment"]["tools"] = evidence["tools"]
        verify(metadata["package"], evidence, output / "build", prefix)
        (output / "build/build-anatomy-packaging.json").write_text(
            json.dumps(evidence, indent=2) + "\n"
        )
        metadata.update(
            {
                k: v
                for k, v in evidence.items()
                if k not in {"source_root", "wheel", "python_exports", "name"}
            }
        )
        metadata["status"] = "success"
        return 0
    except Exception as exc:
        metadata.update(status="failed", error=str(exc))
        print(str(exc), file=sys.stderr)
        return 1
    finally:
        (output / "metadata.json").write_text(json.dumps(metadata, indent=2) + "\n")
        # Failure evidence is downloadable too, without retaining whole objects.
        from .artifacts import archive_build

        archive_build(output / "build", output / "data/build")


def report(output: Path, site_url: str | None = None, *, bloaty: bool = False) -> None:
    from .analysis import analyze_run
    from .artifacts import collect_data

    output = output.resolve()
    metadata = json.loads((output / "metadata.json").read_text())
    if metadata["status"] != "success":
        raise ValueError("Cannot publish an unsuccessful package build")
    origin = metadata["source"]
    label = (
        metadata["version"]
        if metadata["channel"] == "release"
        else f"{origin['branch']} @ {origin['sha'][:10]} ({metadata['version']})"
    )
    title = f"{metadata['package']} · {metadata['channel']} · {label}"
    wheels = list((output / "wheels").glob("*.whl"))
    from ..model.context import write_context

    write_context(metadata, output)

    started = time.monotonic()
    from ..analyzers.options import Request

    metrics = analyze_run(
        output,
        output / "report",
        title,
        site_url=site_url,
        wheel=wheels[0] if wheels else None,
        profile=metadata.get("profile", "meson-python"),
        bloaty=Request() if bloaty else None,
    )
    timings_path = output / "stage-timings.json"
    timings = json.loads(timings_path.read_text()) if timings_path.exists() else {}
    timings["report"] = time.monotonic() - started
    timings_path.write_text(json.dumps(timings, indent=2) + "\n")
    metadata["generated_at"] = datetime.now(timezone.utc).isoformat()
    from ..model.context import write_context

    write_context(metadata, output)
    (output / "metadata.json").write_text(json.dumps(metadata, indent=2) + "\n")
    site = output / "report/site"
    # Full per-source flag evidence belongs in downloadable data. Public
    # comparison context only needs the stable environment/profile identity.
    from ..model.context import verified_release

    metadata = {**metadata, "flags": verified_release(metadata.get("flags", {}))}
    (site / "report-manifest.json").write_text(json.dumps(metadata, indent=2) + "\n")
    from ..comparison_payload import write_public, copy_public

    write_public(site, dict(metadata=metadata, metrics=metrics))
    collect_data(output, output / "data")
    copy_public(site, output / "data")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    resolver = commands.add_parser("resolve")
    resolver.add_argument("--package", choices=REPOSITORIES, required=True)
    resolver.add_argument("--channel", choices=CHANNELS, required=True)
    resolver.add_argument("--output", type=Path, required=True)
    builder = commands.add_parser("build")
    builder.add_argument("output", type=Path)
    builder.add_argument("--python", required=True)
    reporter = commands.add_parser("report")
    reporter.add_argument("output", type=Path)
    reporter.add_argument("--site-url")
    reporter.add_argument("--bloaty", action="store_true")
    args = parser.parse_args()
    if args.command == "resolve":
        print(json.dumps(resolve(args.package, args.channel, args.output), indent=2))
    elif args.command == "build":
        raise SystemExit(build(args.output, args.python))
    else:
        report(args.output, args.site_url, bloaty=args.bloaty)


if __name__ == "__main__":
    main()
