"""One PEP 517 wheel operation, shared by local builds and the Python catalog.

The report interpreter owns capture; ``python`` selects the wheel interpreter.
Backends own configure/compile/install. In particular we never configure CMake
before pip, or reconfigure an existing tree to obtain missing File API replies.
"""

from __future__ import annotations

from email.parser import BytesParser
import json
import os
from pathlib import Path
import re
import shlex
import shutil
import subprocess
import sys
import time
import tomllib
import zipfile

BACKENDS = {"meson-python": "mesonpy", "scikit-build-core": "scikit_build_core.build"}
MESON_ARGS = ["-Dbuildtype=release", "-Doptimization=3", "-Ddebug=false"]


def normalized(name: str) -> str:
    return re.sub(r"[-_.]+", "-", name).lower()


def project_metadata(source: Path, profile: str) -> dict:
    project = tomllib.loads((source / "pyproject.toml").read_text())
    backend = project.get("build-system", {}).get("build-backend")
    if backend != BACKENDS[profile]:
        raise ValueError(
            f"Profile {profile} requires backend {BACKENDS[profile]}, found {backend!r}"
        )
    return project.get("project", {})


def wheel_metadata(wheel: Path) -> dict:
    with zipfile.ZipFile(wheel) as archive:
        (name,) = [n for n in archive.namelist() if n.endswith(".dist-info/METADATA")]
        metadata = BytesParser().parsebytes(archive.read(name))
    return {"name": metadata["Name"], "version": metadata["Version"]}


def cmake_settings(options: tuple[str, ...] | list[str]) -> list[str]:
    result = []
    for arg in options:
        match = re.fullmatch(
            r"-D([A-Za-z_][A-Za-z_0-9]*)(?::[A-Za-z]+)?=(.*)", arg, re.DOTALL
        )
        if not match:
            raise ValueError("CMake setup arguments must be -DNAME[:TYPE]=VALUE")
        key, value = match.groups()
        if (
            key
            in {
                "CMAKE_GENERATOR",
                "CMAKE_BUILD_TYPE",
                "CMAKE_MAKE_PROGRAM",
                "CMAKE_EXPORT_COMPILE_COMMANDS",
                "CMAKE_TOOLCHAIN_FILE",
                "CMAKE_HOME_DIRECTORY",
                "CMAKE_CACHEFILE_DIR",
            }
            or key.startswith("CMAKE_PROJECT_")
            or ("COMPILER" in key and key.startswith("CMAKE_"))
        ):
            raise ValueError(f"{key} conflicts with the managed wheel build")
        result.append(f"-Ccmake.define.{key}={value}")
    return result


def verify_cmake_release(build: Path) -> dict:
    from ..buildsystems.cmake import read_metadata

    data = read_metadata(build)
    if (
        data.configuration.get("generator") != "Ninja"
        or data.configuration.get("buildtype") != "Release"
    ):
        raise ValueError("Expected a single-configuration Ninja Release build")
    if not data.targets_available:
        raise ValueError("Backend did not preserve the CMake File API query/reply")
    commands = json.loads((build / "compile_commands.json").read_text())
    if not commands:
        raise ValueError("No compiler commands in the wheel build")
    # Release is a CMake configuration, not a promise that every target uses O3.
    # Save the actual optimization/debug choices, including per-source overrides.
    flags = []
    for command in commands:
        args = command.get("arguments") or shlex.split(command["command"])
        flags.append(
            {
                "source": command["file"],
                "flags": [a for a in args if a.startswith(("-O", "-g", "/O", "/Zi"))],
            }
        )
    return {"configuration": "Release", "generator": "Ninja", "compile_flags": flags}


def check_wheel_python(
    python: str, environment: dict[str, str], *, default: bool
) -> None:
    """Check only the selected wheel interpreter, without installing anything.

    uv tool environments need not contain pip. Report generation never calls
    this check and continues to use the analyzer's own renderer interpreter.
    """
    selected = (
        "default analyzer interpreter" if default else "explicit --python interpreter"
    )
    label = f"{selected} {python!r}"
    probe = [
        python,
        "-c",
        "import importlib.util; print('pip-present' if importlib.util.find_spec('pip') else 'pip-missing')",
    ]
    try:
        result = subprocess.run(probe, env=environment, text=True, capture_output=True)
    except OSError as exc:
        raise ValueError(
            f"Cannot execute wheel-building {label}: {exc}. Select a working Python with --python."
        ) from exc
    status = result.stdout.strip()
    if result.returncode or status not in {"pip-present", "pip-missing"}:
        detail = (result.stderr or result.stdout).strip()
        raise ValueError(
            f"Invalid wheel-building {label}: {detail or 'Python probe failed'}. Select a working Python with --python."
        )
    remedy = (
        "Select a prepared interpreter containing pip with --python .venv/bin/python."
    )
    if default:
        remedy += " For an isolated uv tool, use uvx --with pip build-anatomy build ... instead."
    else:
        remedy += " Adding --with pip to uvx does not change this separately selected interpreter."
    if status == "pip-missing":
        raise ValueError(f"pip is not installed in the {label}. {remedy}")
    # Use -m, never PATH's pip, with the same environment as the actual build.
    result = subprocess.run(
        [python, "-m", "pip", "--version"],
        env=environment,
        text=True,
        capture_output=True,
    )
    if result.returncode:
        detail = (result.stderr or result.stdout).strip()
        raise ValueError(
            f"pip is installed but failed in the {label}: {detail or 'pip --version failed'}. Repair pip in that environment. {remedy}"
        )


def build_wheel(
    source: str | Path,
    python: str | Path | None,
    build_dir: Path,
    output: Path,
    *,
    profile,
    compilers=None,
    setup_args=(),
    jobs=None,
    capture=False,
    isolation=True,
    expected_name=None,
    expected_version=None,
    environment=None,
) -> dict:
    """Build into fresh directories; return evidence or raise with logs retained.

    Remote requirements are accepted only with an explicit supported profile and
    expected distribution. The catalog resolves/hashes them before this layer.
    Local source metadata and the backend's saved source root confirm identity.
    """
    if profile not in BACKENDS:
        raise ValueError(f"Unsupported wheel profile {profile}")
    build_dir, output = Path(build_dir).resolve(), Path(output).resolve()
    default_python = python is None
    # Resolving a venv's symlink would silently select its base installation.
    python = str(Path(python or sys.executable).absolute())
    if build_dir == output or output.is_relative_to(build_dir):
        raise ValueError("Output directory must not be inside the build directory")
    if (
        build_dir.exists()
        or (output / "resources").exists()
        or (output / "wheels").exists()
    ):
        raise ValueError("Use fresh build, resources and wheels directories")
    if jobs is not None and jobs < 0:
        raise ValueError("Parallelism must be nonnegative")
    local = Path(source).is_dir()
    if local:
        source = str(Path(source).resolve())
        project = project_metadata(Path(source), profile)
        expected_name = expected_name or project.get("name")
        expected_version = expected_version or project.get("version")
    elif not expected_name:
        raise ValueError("Remote wheels require an expected distribution name")
    options = (
        cmake_settings(setup_args)
        if profile == "scikit-build-core"
        else ["-Csetup-args=" + a for a in [*MESON_ARGS, *setup_args]]
    )
    if profile == "meson-python" and any(not a.startswith("-D") for a in setup_args):
        raise ValueError("Meson wheel setup arguments must be -D options")
    temporary = output / "pip-temp"
    env = dict(os.environ if environment is None else environment)
    env["PATH"] = str(Path(python).parent) + os.pathsep + env.get("PATH", "")
    env.update(CCACHE_DISABLE="1", SCCACHE_DISABLE="1", TMPDIR=str(temporary))
    if profile == "scikit-build-core":
        env["CMAKE_GENERATOR"] = "Ninja"
    check_wheel_python(python, env, default=default_python)
    output.mkdir(parents=True, exist_ok=True)
    temporary.mkdir()
    args = [
        python,
        "-m",
        "pip",
        "wheel",
        str(source),
        "--no-deps",
        "--no-cache-dir",
        "--no-clean",
        "-v",
        "--wheel-dir",
        str(output / "wheels"),
        "-Cbuild-dir=" + str(build_dir),
    ]
    if not isolation:
        args.append("--no-build-isolation")
    if profile == "scikit-build-core":
        from ..buildsystems.cmake import prepare_query

        prepare_query(build_dir)
        args += [
            "-Ccmake.build-type=Release",
            "-Ccmake.define.CMAKE_EXPORT_COMPILE_COMMANDS=ON",
        ]
        if jobs is not None:
            args.append(f"-Cbuild.tool-args=-j{jobs}")
    elif jobs is not None:
        args.append(f"-Ccompile-args=-j{jobs}")
    args += options
    config = {
        "command": args,
        "log": str(output / "wheel.log"),
        "profile": profile,
        "jobs": jobs,
    }
    config_path = output / "build-command.json"
    config_path.write_text(json.dumps(config, indent=2) + "\n")
    # This child tees the entire pip operation while compiler wrappers inherit
    # capture's environment. No project imports occur in the report interpreter.
    command = [
        sys.executable,
        "-m",
        "build_anatomy.drivers.wheel",
        str(config_path),
    ]
    start = time.monotonic()
    metadata = None
    from ..model import new_id

    measurement_id = new_id()
    try:
        if capture:
            from ..capture import capture_build

            status = capture_build(
                output / "resources",
                command,
                compilers or {"CC": None, "CXX": None, "FC": None},
                executable_wrappers=profile == "scikit-build-core",
                environment=env,
            )
        else:
            env.update({k: v for k, v in (compilers or {}).items() if v is not None})
            status = subprocess.call(command, env=env)
        if status:
            raise RuntimeError(
                f"Wheel build exited with status {status}; see {output / 'wheel.log'}"
            )
        if not (build_dir / "build.ninja").is_file():
            raise ValueError(
                "Backend did not produce the requested persistent Ninja tree"
            )
        from ..compiler_dependencies import capture_dependencies

        capture_dependencies(build_dir)
        if profile == "scikit-build-core":
            flags = verify_cmake_release(build_dir)
            from ..buildsystems.cmake import read_metadata

            metadata = read_metadata(build_dir)
            if metadata.paths.source is None:
                raise ValueError("CMake metadata has no source root")
            source_root = Path(metadata.paths.source)
        else:
            from ..ci.wheel import verify_release

            flags = verify_release(build_dir)
            files = json.loads(
                (build_dir / "meson-info/intro-buildsystem_files.json").read_text()
            )
            source_root = Path(files[0]).parent
        project = project_metadata(source_root, profile)
        (wheel,) = (output / "wheels").glob("*.whl")
        identity = wheel_metadata(wheel)
        if normalized(identity["name"]) != normalized(
            expected_name or project["name"]
        ) or normalized(identity["name"]) != normalized(project["name"]):
            raise ValueError("Wheel distribution does not match the selected source")
        from packaging.version import Version

        source_version = expected_version or project.get("version")
        if source_version and Version(identity["version"]) != Version(source_version):
            raise ValueError("Wheel version does not match the selected source")
        dependencies = set()
        for path in temporary.glob("pip-build-env-*/**/*.dist-info/METADATA"):
            info = BytesParser().parsebytes(path.read_bytes())
            dependencies.add(f"{info['Name']}=={info['Version']}")
        if not isolation:
            dependencies.update(
                subprocess.check_output(
                    [python, "-m", "pip", "list", "--format=freeze"], text=True, env=env
                ).splitlines()
            )
        from .common import _output

        executables = {
            tool: shutil.which(tool, path=env.get("PATH")) or tool
            for tool in ("cmake", "ninja")
        }
        if profile == "scikit-build-core":
            keys = {"CMAKE_COMMAND": "cmake", "CMAKE_MAKE_PROGRAM": "ninja"}
            for line in (build_dir / "CMakeCache.txt").read_text().splitlines():
                key = line.split(":", 1)[0]
                if key in keys and "=" in line:
                    executables[keys[key]] = line.split("=", 1)[1]
        tools = {
            tool: _output([path, "--version"])
            for tool, path in executables.items()
            if profile == "scikit-build-core" or tool == "ninja"
        }
        evidence = dict(
            measurement_id=measurement_id,
            tools=tools,
            profile=profile,
            backend=BACKENDS[profile],
            **identity,
            flags=flags,
            dependencies=sorted(dependencies),
            source_root=str(source_root),
            wheel=str(wheel),
            jobs=jobs,
        )
        if profile == "scikit-build-core":
            assert metadata is not None
            from ..python_artifacts import python_exports

            evidence["python_exports"] = {
                o: python_exports(metadata.paths.local_file(o))
                for t in metadata.targets
                for o in t.outputs
                if o.endswith((".so", ".pyd"))
            }
        (build_dir / "build-anatomy-packaging.json").write_text(
            json.dumps(evidence, indent=2) + "\n"
        )
        return evidence
    finally:
        timing_path = output / "stage-timings.json"
        timings = json.loads(timing_path.read_text()) if timing_path.exists() else {}
        timings["wheel_s"] = time.monotonic() - start
        timing_path.write_text(json.dumps(timings, indent=2) + "\n")


def run_local(
    source,
    build_dir,
    output,
    *,
    python,
    profile,
    setup_args=(),
    targets=(),
    jobs=None,
    capture=False,
    compilers=None,
    settings=None,
    bloaty=None,
    site_url=None,
    include_graph=None,
    isolation=True,
):
    if include_graph is True:
        from ..graph import require_dot

        require_dot()
    if output.exists():
        raise ValueError("Use a new output directory")
    if targets:
        raise ValueError(
            "Wheel backends select their install targets; --target is native-only"
        )
    from ..pipeline import BuildInputs, read_inputs, analyze, render, comparison_values
    from ..ci.artifacts import archive_build, collect_data

    metadata = dict(schema_version=1, kind="local", profile=profile, status="failed")
    try:
        evidence = build_wheel(
            source,
            python,
            build_dir,
            output,
            profile=profile,
            setup_args=setup_args,
            jobs=jobs,
            capture=capture,
            compilers=compilers,
            isolation=isolation,
        )
        snapshot = read_inputs(
            BuildInputs(
                build_dir,
                output / "resources" if capture else None,
                Path(evidence["wheel"]),
                profile=profile,
                settings=settings or {},
                bloaty=bloaty,
                ninja_jobs=jobs,
            )
        )
        report = analyze(snapshot)
        started = time.monotonic()
        render(
            snapshot,
            report,
            output / "report",
            site_url=site_url,
            include_graph=include_graph,
        )
        timing_path = output / "stage-timings.json"
        timings = json.loads(timing_path.read_text())
        timings["report"] = time.monotonic() - started
        if snapshot.bloaty_seconds is not None:
            timings["bloaty"] = snapshot.bloaty_seconds
        timing_path.write_text(json.dumps(timings, indent=2) + "\n")
        metadata.update(
            {
                k: evidence[k]
                for k in (
                    "profile",
                    "backend",
                    "name",
                    "version",
                    "dependencies",
                    "jobs",
                    "tools",
                )
            }
        )
        metadata["status"] = "success"
        from ..comparison_payload import write_public

        from ..storage.archive import save

        assert snapshot.run is not None
        snapshot.run.status = "success"
        save(snapshot.run, output / "normalized-run")
        metadata["measurement_id"] = snapshot.run.id
        write_public(
            output / "report/site",
            dict(metadata=metadata, metrics=comparison_values(report)),
        )
        if bloaty is not None:
            from ..analyzers.presentation import check_capture

            check_capture(snapshot.run)
        return 0
    except Exception as exc:
        metadata["error"] = str(exc)
        raise
    finally:
        if output.exists():
            (output / "metadata.json").write_text(json.dumps(metadata, indent=2) + "\n")
            collect_data(output, output / "data")
            archive_build(build_dir, output / "data/build")
            if metadata["status"] == "success":
                from ..comparison_payload import copy_public

                copy_public(output / "report/site", output / "data")


if __name__ == "__main__":
    from ..ci.logs import run_logged

    config = json.loads(Path(sys.argv[1]).read_text())
    stages = {}

    def stage(line):
        for name, marker in [
            ("setup", "*** Configuring CMake..."),
            ("compile", "*** Building project with Ninja..."),
            ("install", "*** Installing project into wheel..."),
            ("packaging", "*** Making wheel..."),
        ]:
            if marker in line:
                stages[name] = time.monotonic()

    status = run_logged(config["command"], Path(config["log"]), on_line=stage)
    ordered = list(stages.items()) + [("done", time.monotonic())]
    timings = {
        name: ordered[i + 1][1] - timestamp
        for i, (name, timestamp) in enumerate(ordered[:-1])
    }
    Path(config["log"]).with_name("stage-timings.json").write_text(
        json.dumps(timings, indent=2) + "\n"
    )
    raise SystemExit(status)
