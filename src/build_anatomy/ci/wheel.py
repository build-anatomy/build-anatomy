"""Run inside a native manylinux container, without report-stack dependencies.

The controller mounts source/results at their host absolute paths so resource
records can be matched on the host. This module imports only stdlib and capture;
Zensical and the analysis stack belong to the separate, trusted report environment.
"""

from __future__ import annotations

import argparse
import importlib
import json
import os
from pathlib import Path
import platform
import shlex
import shutil
import subprocess
import sys
import time
import tomllib

from build_anatomy.capture import capture_build
from build_anatomy.compiler_dependencies import capture_dependencies
from .logs import run_logged


def group_requirements(groups: dict, name: str, parents: tuple = ()) -> list[str]:
    if name in parents:
        raise ValueError(f"Cyclic dependency group: {name}")
    requirements = []
    for item in groups.get(name, []):
        if isinstance(item, str):
            requirements.append(item)
        elif isinstance(item, dict) and set(item) == {"include-group"}:
            if item["include-group"] not in groups:
                raise ValueError(f"Unknown dependency group: {item['include-group']}")
            requirements.extend(
                group_requirements(groups, item["include-group"], (*parents, name))
            )
        else:
            raise ValueError(f"Unsupported dependency group entry: {item!r}")
    return requirements


def recipe(project: dict) -> tuple[list[str], list[str], str | None]:
    """Use declared dependencies and explicit profiles, never arbitrary CI hooks.

    Generic support is deliberately Meson-Python. Other backends have different
    build-directory/configuration contracts and should get their own adapter.
    """
    build = project["build-system"]
    if build["build-backend"] != "mesonpy":
        raise ValueError("PR reports currently support Meson-Python (mesonpy) projects")
    groups = project.get("dependency-groups", {})
    requirements = [*build["requires"], *group_requirements(groups, "build")]
    name = project.get("project", {}).get("name", "").lower()
    blas = {"scipy": "openblas32", "numpy": "openblas64"}.get(name)
    options = []
    if blas:
        if blas not in groups:
            raise ValueError(
                f"{name} must declare the {blas} dependency group for its wheel profile"
            )
        requirements.extend(group_requirements(groups, blas))
        options += ["-Dblas=scipy-openblas", "-Dlapack=scipy-openblas"]
        if name == "numpy":
            options += ["-Duse-ilp64=true", "-Dallow-noblas=false"]
        else:
            options += ["-Dconfig-output=portable"]
    # This profile is intentionally invariant across both revisions. Inherited
    # CFLAGS/CXXFLAGS cannot silently turn a release experiment into -O2 -g.
    options += ["-Dbuildtype=release", "-Doptimization=3", "-Ddebug=false"]
    return list(dict.fromkeys(requirements)), options, blas


def verify_release(build_dir: Path) -> dict:
    options = json.loads((build_dir / "meson-info/intro-buildoptions.json").read_text())
    root_options = {o["name"]: o["value"] for o in options if not o.get("subproject")}
    if (
        root_options.get("optimization") != "3"
        or root_options.get("debug") is not False
    ):
        raise ValueError("The build did not use optimization=3 and debug=false")
    commands = json.loads((build_dir / "compile_commands.json").read_text())
    optimizations = {}
    for command in commands:
        args = command.get("arguments") or shlex.split(command["command"])
        debug = [
            a
            for a in args
            if a == "-g"
            or a.startswith(("-ggdb", "-gdwarf"))
            or a in ("-g1", "-g2", "-g3")
        ]
        if debug:
            raise ValueError(f"Debug generation flags in {command['file']}: {debug}")
        flags = [
            a
            for a in args
            if a in ("-O0", "-O1", "-O2", "-O3", "-Os", "-Oz", "-Og", "-Ofast")
        ]
        if flags:
            optimizations[command["file"]] = flags[-1]
    if not optimizations or "-O3" not in optimizations.values():
        raise ValueError("No -O3 compiler commands found")
    # Some projects deliberately lower optimization for individual files. Keep
    # those overrides visible rather than pretending every TU has the same flags.
    return {
        "optimization": "3",
        "debug": False,
        "target_overrides": {
            name: value for name, value in optimizations.items() if value != "-O3"
        },
    }


def run(source: Path, output: Path, *, repair: bool = True) -> int:
    source, output = source.resolve(), output.resolve()
    output.mkdir(parents=True, exist_ok=True)
    build_dir = output / "build"
    if build_dir.exists():
        raise ValueError("A fresh build directory is required")
    project = tomllib.loads((source / "pyproject.toml").read_text())
    requirements, options, blas = recipe(project)
    metadata = {
        "python": sys.version,
        "platform": platform.platform(),
        "cpu_count": os.cpu_count(),
        "requirements": requirements,
        "setup_args": options,
        "blas_profile": blas,
        "wheel_repaired": repair,
        "status": "failed",
        "stages": {},
    }
    cgroup = Path("/sys/fs/cgroup")
    for name in ("cpu.max", "memory.max"):
        if (cgroup / name).exists():
            metadata[name] = (cgroup / name).read_text().strip()
    if Path("/proc/cpuinfo").exists():
        (output / "cpuinfo.txt").write_text(Path("/proc/cpuinfo").read_text())
    if Path("/proc/meminfo").exists():
        (output / "meminfo.txt").write_text(Path("/proc/meminfo").read_text())
    if hasattr(os, "sched_getaffinity"):
        metadata["available_cpus"] = len(os.sched_getaffinity(0))

    def command(args, stage, *, env=None, cwd=source):
        start = time.monotonic()
        status = run_logged(args, output / f"{stage}.log", cwd=cwd, env=env)
        metadata["stages"][stage] = time.monotonic() - start
        if status:
            raise subprocess.CalledProcessError(status, args)

    try:
        command(
            [sys.executable, "-m", "pip", "install", "--no-cache-dir", *requirements],
            "dependencies",
        )
        # Support backend-generated build requirements as well as static ones.
        from build import ProjectBuilder

        builder = ProjectBuilder(source)
        settings = {"build-dir": str(build_dir), "setup-args": options}
        dynamic = sorted(builder.get_requires_for_build("wheel", settings))
        if dynamic:
            command(
                [sys.executable, "-m", "pip", "install", "--no-cache-dir", *dynamic],
                "backend-dependencies",
            )
        env = os.environ.copy()
        for name in (
            "CFLAGS",
            "CXXFLAGS",
            "FFLAGS",
            "FCFLAGS",
            "LDFLAGS",
            "NINJAFLAGS",
            "MAKEFLAGS",
            "CMAKE_BUILD_PARALLEL_LEVEL",
        ):
            env.pop(name, None)
        env.update(CCACHE_DISABLE="1", SCCACHE_DISABLE="1")
        if blas:
            module = importlib.import_module("scipy_" + blas)
            pc = output / "pkgconfig"
            pc.mkdir()
            (pc / "scipy-openblas.pc").write_text(module.get_pkg_config())
            env["PKG_CONFIG_PATH"] = str(pc)
        frozen = subprocess.check_output(
            [sys.executable, "-m", "pip", "freeze", "--all"], text=True
        )
        (output / "dependencies.txt").write_text(frozen)
        metadata["compilers"] = {
            c: subprocess.check_output([c, "--version"], text=True).splitlines()[0]
            for c in ("gcc", "g++", "gfortran")
            if shutil.which(c)
        }
        raw = output / "unrepaired-wheels"
        args = [
            sys.executable,
            "-m",
            "build",
            "--wheel",
            "--no-isolation",
            "--outdir",
            str(raw),
        ]
        args += ["-Cbuild-dir=" + str(build_dir)] + [
            "-Csetup-args=" + option for option in options
        ]
        # capture_build needs to enclose the backend process. Running it only in
        # a before-build hook would close the capture before any compilation.
        old_env = os.environ.copy()
        old_cwd = Path.cwd()
        os.chdir(source)
        os.environ.clear()
        os.environ.update(env)
        start = time.monotonic()
        try:
            status = capture_build(
                output / "resources",
                args,
                {
                    "CC": "gcc",
                    "CXX": "g++",
                    "FC": "gfortran" if shutil.which("gfortran") else None,
                },
            )
        finally:
            os.environ.clear()
            os.environ.update(old_env)
            os.chdir(old_cwd)
        metadata["stages"]["wheel_backend"] = time.monotonic() - start
        # Snapshot while objects and the container's Ninja still exist. Reports
        # are generated on the host later, possibly after cleaning the objects.
        if (build_dir / "build.ninja").exists():
            capture_dependencies(build_dir)
        if status:
            raise RuntimeError(f"Wheel build exited with status {status}")
        metadata["flags"] = verify_release(build_dir)
        (wheel,) = raw.glob("*.whl")
        wheels = output / "wheels"
        wheels.mkdir()
        if repair:
            command(
                [
                    "auditwheel",
                    "repair",
                    "--plat",
                    "manylinux_2_28_" + platform.machine(),
                    "--wheel-dir",
                    str(wheels),
                    str(wheel),
                ],
                "repair",
                env=env,
            )
        else:
            shutil.copy2(wheel, wheels / wheel.name)
        metadata["status"] = "success"
        return 0
    except Exception as exc:
        metadata["error"] = str(exc)
        print(f"Build failed: {exc}", file=sys.stderr)
        return 1
    finally:
        (output / "metadata.json").write_text(json.dumps(metadata, indent=2) + "\n")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("source", type=Path)
    parser.add_argument("output", type=Path)
    args = parser.parse_args()
    raise SystemExit(run(args.source, args.output))


if __name__ == "__main__":
    main()
