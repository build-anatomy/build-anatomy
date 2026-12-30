"""Pinned, networked integration tests, independent of the public showcase.

Only the source is pinned: pip's isolated PEP 517 build dependencies still resolve
from PyPI. These builds are correctness checks, not longitudinal benchmarks.
No code in this helper selects catalog releases or consumes published reports.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import math
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
import tarfile
import time
import tomllib
from urllib.parse import urlparse
from urllib.request import urlopen

from build_anatomy.buildsystems import read_metadata
from build_anatomy.comparison_payload import read_public, write_public
from build_anatomy.ci.logs import run_logged
from build_anatomy.drivers.cmake import run_native as run_cmake
from build_anatomy.drivers.meson import run_native as run_meson
from build_anatomy.drivers.wheel import build_wheel
from build_anatomy.pipeline import (
    BuildInputs,
    read_inputs,
    analyze,
    comparison_values,
    render,
)

MANIFEST = Path(__file__).with_name("real-builds.toml")


def pins(path: Path = MANIFEST) -> dict:
    data = tomllib.loads(path.read_text())
    for name, pin in data.items():
        if pin["profile"] in {"meson", "cmake"}:
            if not re.fullmatch(r"[0-9a-f]{40}", pin["revision"]):
                raise ValueError(f"{name}: expected an immutable Git revision")
            if not pin["repository"].startswith("https://github.com/"):
                raise ValueError(f"{name}: expected an HTTPS source repository")
        elif pin["profile"] in {"meson-python", "scikit-build-core"}:
            url = urlparse(pin["url"])
            if (url.scheme, url.hostname) != ("https", "files.pythonhosted.org"):
                raise ValueError(f"{name}: expected a PyPI sdist")
            if not re.fullmatch(r"[0-9a-f]{64}", pin["sha256"]):
                raise ValueError(f"{name}: expected an sdist SHA256")
        else:
            raise ValueError(f"{name}: unsupported profile")
        if not pin["version"]:
            raise ValueError(f"{name}: missing release version")
    return data


def checkout(pin: dict, output: Path) -> Path:
    source = output / "source"
    source.mkdir()
    commands = [
        ["git", "init", str(source)],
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
            pin["repository"],
            f"refs/tags/{pin['tag']}:refs/tags/{pin['tag']}",
        ],
        ["git", "-C", str(source), "checkout", "--detach", "FETCH_HEAD"],
    ]
    for index, command in enumerate(commands):
        if run_logged(command, output / f"checkout-{index}.log"):
            raise RuntimeError("Source checkout failed; see checkout logs")
    revision = subprocess.check_output(
        ["git", "-C", str(source), "rev-parse", "HEAD"], text=True
    ).strip()
    if revision != pin["revision"]:
        raise ValueError(f"Source revision {revision} does not match pin")
    return source


def download(pin: dict, output: Path) -> Path:
    # Verify bytes before extraction or backend execution. This is separate from
    # pip's dependency resolution: a cached upstream wheel cannot satisfy this test.
    archive = output / "source.tar.gz"
    digest = hashlib.sha256()
    with urlopen(pin["url"], timeout=60) as response, archive.open("wb") as stream:
        while chunk := response.read(1024 * 1024):
            digest.update(chunk)
            stream.write(chunk)
    if digest.hexdigest() != pin["sha256"]:
        raise ValueError("Source distribution SHA256 mismatch")
    root = output / "source"
    root.mkdir()
    with tarfile.open(archive) as tar:
        tar.extractall(root, filter="data")
    children = list(root.iterdir())
    if len(children) != 1 or not children[0].is_dir():
        raise ValueError("Expected one source distribution root")
    return children[0]


def check_metrics(data: dict, profile: str, project: str) -> None:
    if data["profile"] != profile or not data["targets"]:
        raise ValueError("Missing Ninja actions or incorrect backend in report")
    for key in ("duration", "cpu_s", "peak_process_rss_bytes", "measured_targets"):
        value = data.get(key)
        if value is None or not math.isfinite(value) or value <= 0:
            raise ValueError(f"Missing or implausible compiler measurement: {key}")
    if profile in {"meson-python", "scikit-build-core"}:
        if not data["wheel_size_bytes"] or not data["installed_size_bytes"]:
            raise ValueError("Missing wheel size attribution")
        extensions = data["extensions"]
        if len(extensions) < (2 if project == "pywavelets" else 1):
            raise ValueError("Expected compiled Python extension modules")
        if any(not e.get("file_size_mb") for e in extensions):
            raise ValueError("Missing extension output sizes")
        if profile == "scikit-build-core":
            targets = {t["id"]: t for t in data["native_targets"]}
            if any(e.get("native_target_id") not in targets for e in extensions):
                raise ValueError(
                    "Missing native target attribution for wheel extensions"
                )
    elif not data["native_targets"]:
        raise ValueError("Missing native targets")


def diagnostics(output: Path) -> None:
    """Export bounded text only; never upload source, binaries, wheels or sites."""
    destination = output / "diagnostics"
    destination.mkdir(exist_ok=True)
    names = [
        "metadata.json",
        "stage-timings.json",
        "build-command.json",
        "setup.log",
        "compile.log",
        "wheel.log",
        "checkout-0.log",
        "checkout-1.log",
        "checkout-2.log",
        "smoke.json",
    ]
    budget = 8 * 1024**2
    for root in (output, output / "run"):
        for name in names:
            path = root / name
            if path.is_file() and not path.is_symlink() and budget:
                # Preserve the tail, where compiler/backend errors usually appear.
                with path.open("rb") as stream:
                    stream.seek(max(0, path.stat().st_size - min(budget, 1024**2)))
                    content = stream.read(min(budget, 1024**2))
                (destination / f"{root.name}-{name}").write_bytes(content)
                budget -= len(content)


def verify_portable(snapshot, output: Path) -> dict:
    """Replay the same build with access to original files explicitly denied.

    Real-build directories may belong to a developer. Never remove them for a
    test: use a temporary relocated archive and guard every original file open.
    Offline fixture tests additionally delete their own original build tree.
    """
    import tempfile
    from unittest.mock import patch
    from build_anatomy.pipeline import read_run
    from build_anatomy.storage.archive import save

    expected = analyze(snapshot)
    original_open = Path.open
    roots = [Path(snapshot.metadata.paths.local)]
    if snapshot.metadata.paths.source:
        roots.append(Path(snapshot.metadata.paths.source))
    wheel = snapshot.inputs.wheel

    def guarded_open(path, *args, **kwargs):
        if any(path.is_relative_to(root) for root in roots) or path == wheel:
            raise AssertionError(f"Replay attempted to read original input: {path}")
        return original_open(path, *args, **kwargs)

    with tempfile.TemporaryDirectory(prefix="portable-", dir=output) as temp:
        archive = save(snapshot.run, Path(temp) / "archive")
        moved = Path(temp) / "relocated"
        archive.rename(moved)
        size = sum(p.stat().st_size for p in moved.iterdir())
        with (
            patch.object(Path, "open", guarded_open),
            patch(
                "subprocess.run",
                side_effect=AssertionError("Replay executed a process"),
            ),
        ):
            replay = read_run(moved)
            actual = analyze(replay)
            assert comparison_values(actual) == comparison_values(expected)
            for key in (
                "parallelism",
                "header_exposure",
                "diagnostics",
                "wheel_contents",
                "largest_output",
                "binary_sizes",
            ):
                assert getattr(actual, key) == getattr(expected, key), key
            assert replay.run.id == snapshot.run.id
    return dict(status="passed", archive_bytes=size, actions=len(snapshot.run.actions))


def run(
    project: str, output: Path, *, python: str, compilers: dict, bloaty: bool = False
) -> int:
    from build_anatomy.analyzers.options import Request

    analyzer = Request() if bloaty else None
    if bloaty:
        # BUILD_ENV owns the compiler PATH; the report interpreter has the
        # optional analyzer. Append it without shadowing compiler/backend tools.
        os.environ["PATH"] += os.pathsep + str(Path(sys.executable).parent)
    pin = pins()[project]
    output = output.resolve()
    output.mkdir(parents=True, exist_ok=False)
    started = time.monotonic()
    summary = {"project": project, "pin": pin, "status": "failed", "timings_s": {}}
    timings = summary["timings_s"]
    try:
        profile = pin["profile"]
        native = profile in {"meson", "cmake"}
        source = checkout(pin, output) if native else download(pin, output)
        timings["source"] = time.monotonic() - started
        build = output / "build"
        if native:
            driver = run_meson if profile == "meson" else run_cmake
            if driver(
                source,
                build,
                output / "run",
                capture=True,
                bloaty=analyzer,
                compilers=compilers,
                setup_args=pin["setup_args"],
                title=f"{project} {pin['version']} · integration test",
            ):
                raise RuntimeError("Native build or report failed")
            version = read_metadata(build, profile).project_version
            if pin.get("version_file"):
                matches = re.findall(
                    pin["version_pattern"], (source / pin["version_file"]).read_text()
                )
                if len(matches) != 1:
                    raise ValueError("Cannot verify native source version")
                version = matches[0]
            if version != pin["version"]:
                raise ValueError(f"Built version {version} does not match pin")
            site = output / "run/report/site"
            document = read_public(site)
            timings.update(document["metadata"]["timings_s"])
        else:
            prefix = Path(python).absolute().parent.parent
            options = [a.replace("{prefix}", str(prefix)) for a in pin["setup_args"]]
            evidence = build_wheel(
                source,
                python,
                build,
                output,
                profile=profile,
                compilers=compilers,
                setup_args=options,
                capture=True,
                expected_name=project,
                expected_version=pin["version"],
            )
            if project == "pyzmq":
                # Fail rather than downloading/building bundled ZeroMQ or sodium.
                cache = (build / "CMakeCache.txt").read_text()
                if not re.search(
                    r"^LIBZMQ_LIBRARY:[^=]+=" + re.escape(str(prefix)) + r"/",
                    cache,
                    re.M,
                ):
                    raise ValueError("PyZMQ did not use system ZeroMQ")
                if any(
                    t.name in {"libzmq", "libsodium"}
                    for t in read_metadata(build, "cmake").targets
                ):
                    raise ValueError("Unexpected bundled ZeroMQ build")
            timings.update(json.loads((output / "stage-timings.json").read_text()))
            report_started = time.monotonic()
            snapshot = read_inputs(
                BuildInputs(
                    build,
                    output / "resources",
                    Path(evidence["wheel"]),
                    profile=profile,
                    bloaty=analyzer,
                )
            )
            if snapshot.bloaty_seconds is not None:
                timings["bloaty"] = snapshot.bloaty_seconds
            report = analyze(
                snapshot, title=f"{project} {pin['version']} · integration test"
            )
            # The wheel environment supplies compilers/backend tools, while the
            # report interpreter's environment supplies Graphviz and Zensical.
            # Switch tool lookup only after building and analyzing the wheel.
            os.environ["PATH"] = (
                str(Path(sys.executable).parent)
                + os.pathsep
                + os.environ.get("PATH", "")
            )
            site = render(snapshot, report, output / "report")
            document = {
                "schema_version": 1,
                "metadata": evidence,
                "metrics": comparison_values(report),
            }
            write_public(site, document)
            timings["report"] = time.monotonic() - report_started
        if not (site / "index.html").is_file():
            raise ValueError("Missing report entry point")
        # Read back the serialized result, not only the in-memory report object.
        check_metrics(read_public(site)["metrics"], profile, project)
        if native:
            from build_anatomy.pipeline import read_run

            snapshot = read_run(output / "run/normalized-run")
        if bloaty:
            from build_anatomy.analyzers.bloaty import SECTION_KEY

            expected_stage = "build-output" if native else "wheel-member"
            successes = [
                a
                for a in snapshot.run.artifacts
                if a.stage == expected_stage
                and a.extensions.get(SECTION_KEY, {}).get("data", {}).get("status")
                == "ok"
            ]
            if not successes or not (site / "binary_sizes.html").is_file():
                raise ValueError("Missing successful Bloaty analysis or report page")
            if project == "ninja" and not any("ninja" in a.path for a in successes):
                raise ValueError("Ninja executable was not analyzed")
            summary["bloaty"] = dict(
                successful_artifacts=len(successes),
                html_bytes=(site / "binary_sizes.html").stat().st_size,
            )
        summary["portable_replay"] = verify_portable(snapshot, output)
        summary["status"] = "success"
        summary["report"] = str(site / "index.html")
        return 0
    except Exception as exc:
        summary["error"] = str(exc)
        print(f"{project}: {exc}", file=sys.stderr)
        return 1
    finally:
        timings["total"] = time.monotonic() - started
        (output / "smoke.json").write_text(json.dumps(summary, indent=2) + "\n")
        print(json.dumps(summary, indent=2))
        if summary["status"] != "success":
            diagnostics(output)
        if path := os.environ.get("GITHUB_STEP_SUMMARY"):
            with Path(path).open("a") as stream:
                stream.write(f"### {project}: {summary['status']}\n\n")
                stream.write("Stage | Elapsed seconds\n--- | ---:\n")
                for stage, elapsed in timings.items():
                    stream.write(f"{stage} | {elapsed:.1f}\n")


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--bloaty", action="store_true")
    parser.add_argument("--project", required=True, choices=pins())
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--python", default=sys.executable)
    parser.add_argument("--cc", default=shutil.which("cc"))
    parser.add_argument("--cxx", default=shutil.which("c++"))
    args = parser.parse_args()
    for key in (
        "CFLAGS",
        "CXXFLAGS",
        "CPPFLAGS",
        "LDFLAGS",
        "NINJAFLAGS",
        "MAKEFLAGS",
        "CMAKE_BUILD_PARALLEL_LEVEL",
    ):
        os.environ.pop(key, None)
    os.environ.update(CCACHE_DISABLE="1", SCCACHE_DISABLE="1")
    raise SystemExit(
        run(
            args.project,
            args.output,
            python=args.python,
            bloaty=args.bloaty,
            compilers={"CC": args.cc, "CXX": args.cxx},
        )
    )


if __name__ == "__main__":
    main()
