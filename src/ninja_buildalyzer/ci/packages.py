"""Resolve, build, and report the release/development package matrix."""

from __future__ import annotations

import argparse
from datetime import datetime, timezone
from email.parser import BytesParser
import json
import os
from pathlib import Path
import platform
import shutil
import subprocess
import sys
from urllib.parse import quote, urlparse
from urllib.request import urlopen
import zipfile

from packaging.version import Version, InvalidVersion

from ninja_buildalyzer.capture import capture_build
from ninja_buildalyzer.compiler_dependencies import capture_dependencies
from .github import GitHub, sha
from .wheel import verify_release

REPOSITORIES = {
    "numpy": "numpy/numpy",
    "scipy": "scipy/scipy",
    "pywavelets": "PyWavelets/pywt",
    "matplotlib": "matplotlib/matplotlib",
    "scikit-learn": "scikit-learn/scikit-learn",
    "scikit-image": "scikit-image/scikit-image",
}
CHANNELS = ("release", "dev")
SETUP_ARGS = ["-Dbuildtype=release", "-Doptimization=3", "-Ddebug=false"]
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
    # and compiler executables come from build-deps. Keep that distinction explicit.
    python = str(Path(python).resolve())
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
    temporary = output / "pip-temp"
    temporary.mkdir()
    args = [
        python,
        "-m",
        "pip",
        "wheel",
        metadata["requirement"],
        "--no-deps",
        "--no-cache-dir",
        "--no-clean",
        "--wheel-dir",
        str(output / "wheels"),
        "-Cbuild-dir=" + str(output / "build"),
        "-v",
    ]
    args += ["-Csetup-args=" + option for option in SETUP_ARGS]
    env = os.environ.copy()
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
        os.environ.pop(key, None)
    os.environ.update(CCACHE_DISABLE="1", SCCACHE_DISABLE="1", TMPDIR=str(temporary))
    try:
        status = capture_build(output / "resources", args, COMPILERS)
        if (output / "build/build.ninja").exists():
            capture_dependencies(output / "build")
        if status:
            raise RuntimeError(f"Wheel build exited with status {status}")
        metadata["flags"] = verify_release(output / "build")
        (wheel,) = (output / "wheels").glob("*.whl")
        metadata["version"] = wheel_version(wheel)
        if metadata["channel"] == "release" and Version(metadata["version"]) != Version(
            metadata["source"]["version"]
        ):
            raise ValueError("Built wheel does not match the resolved release")
        # --no-clean keeps pip's isolated environments around until reporting.
        # Freeze their actual installed versions, not the analyzer's environment.
        dependencies = set()
        for path in temporary.glob("pip-build-env-*/**/*.dist-info/METADATA"):
            info = BytesParser().parsebytes(path.read_bytes())
            dependencies.add(f"{info['Name']}=={info['Version']}")
        metadata["dependencies"] = sorted(dependencies)
        metadata["status"] = "success"
        return 0
    except Exception as exc:
        metadata.update(status="failed", error=str(exc))
        print(str(exc), file=sys.stderr)
        return 1
    finally:
        os.environ.clear()
        os.environ.update(env)
        (output / "metadata.json").write_text(json.dumps(metadata, indent=2) + "\n")


def report(output: Path, site_url: str | None = None) -> None:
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
    metrics = analyze_run(output, output / "report", title, site_url=site_url,
                          wheel=wheels[0] if wheels else None)
    metadata["generated_at"] = datetime.now(timezone.utc).isoformat()
    (output / "metadata.json").write_text(json.dumps(metadata, indent=2) + "\n")
    site = output / "report/site"
    (site / "report-manifest.json").write_text(json.dumps(metadata, indent=2) + "\n")
    (site / "metrics.json").write_text(
        json.dumps(
            {"schema_version": 1, "metadata": metadata, "metrics": metrics}, indent=2
        )
        + "\n"
    )
    collect_data(output, output / "data")
    shutil.copy2(site / "metrics.json", output / "data/metrics.json")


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
    args = parser.parse_args()
    if args.command == "resolve":
        print(json.dumps(resolve(args.package, args.channel, args.output), indent=2))
    elif args.command == "build":
        raise SystemExit(build(args.output, args.python))
    else:
        report(args.output, args.site_url)


if __name__ == "__main__":
    main()
