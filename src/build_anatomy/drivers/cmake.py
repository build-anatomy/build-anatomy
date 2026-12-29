"""Managed native CMake builds; saved-metadata analysis never calls this module."""

from __future__ import annotations

from pathlib import Path
import os
import re
import sys

from .common import run_configured


def run_native(
    source: Path,
    build_dir: Path,
    output: Path,
    *,
    setup_args=(),
    targets=(),
    jobs=None,
    capture=False,
    compilers=None,
    settings=None,
    bloaty=None,
    site_url=None,
    include_graph=None,
    title=None,
) -> int:
    source, build_dir, output = source.resolve(), build_dir.resolve(), output.resolve()
    if include_graph is True:
        from ..graph import require_dot

        require_dot()
    if not (source / "CMakeLists.txt").is_file():
        raise ValueError(f"No CMakeLists.txt in {source}")
    if build_dir.exists() or output.exists():
        raise ValueError(
            "Use new build and output directories; existing trees belong in the report command"
        )
    if (
        output == build_dir
        or output.is_relative_to(build_dir)
        or build_dir.is_relative_to(output)
    ):
        raise ValueError("Build and output directories must be separate")
    if jobs is not None and jobs < 0:
        raise ValueError("Parallelism must be nonnegative")
    if capture and not sys.platform.startswith("linux"):
        raise ValueError(
            "Resource capture currently supports Linux only; omit --capture for timing"
        )
    # Accept cache settings only. Presets, initial caches, toolchain files and
    # generator/source switches can silently replace our compiler/query setup.
    # Even uncaptured builds must stay single-config Ninja with an exported DB.
    for arg in setup_args:
        match = re.fullmatch(
            r"-D([A-Za-z_][A-Za-z_0-9]*)(?::[A-Za-z]+)?=(.*)", arg, re.DOTALL
        )
        if not match:
            raise ValueError(
                "CMake setup arguments must be -DNAME[:TYPE]=VALUE cache settings"
            )
        key = match[1]
        if key in {
            "CMAKE_GENERATOR",
            "CMAKE_TOOLCHAIN_FILE",
            "CMAKE_MAKE_PROGRAM",
            "CMAKE_EXPORT_COMPILE_COMMANDS",
            "CMAKE_HOME_DIRECTORY",
            "CMAKE_CACHEFILE_DIR",
            "CMAKE_PROJECT_TOP_LEVEL_INCLUDES",
            "CMAKE_PROJECT_INCLUDE",
            "CMAKE_PROJECT_INCLUDE_BEFORE",
        } or (
            key.startswith("CMAKE_") and ("COMPILER" in key or "LINKER_LAUNCHER" in key)
        ):
            raise ValueError(
                f"{key} conflicts with the managed build; use --cc/--cxx/--fc for compiler selection"
            )
    if any(t.startswith("-") for t in targets):
        raise ValueError("Target names must not be command-line options")
    if os.environ.get("CMAKE_TOOLCHAIN_FILE"):
        raise ValueError(
            "CMAKE_TOOLCHAIN_FILE conflicts with managed native compiler selection"
        )
    output.mkdir(parents=True)
    from ..buildsystems.cmake import prepare_query

    prepare_query(build_dir)
    setup = [
        "cmake",
        "-S",
        str(source),
        "-B",
        str(build_dir),
        "-G",
        "Ninja",
        "-DCMAKE_BUILD_TYPE=Release",
        "-DCMAKE_EXPORT_COMPILE_COMMANDS=ON",
        *setup_args,
    ]
    compile_args = ["cmake", "--build", str(build_dir)]
    if targets:
        compile_args.extend(["--target", *targets])
    if jobs is not None:
        compile_args.extend(["--", f"-j{jobs}"])
    return run_configured(
        source,
        build_dir,
        output,
        setup=setup,
        compile_args=compile_args,
        compilers=compilers or {"CC": None, "CXX": None, "FC": None},
        capture=capture,
        setup_args=setup_args,
        targets=targets,
        jobs=jobs,
        settings=settings,
        bloaty=bloaty,
        site_url=site_url,
        include_graph=include_graph,
        title=title,
        profile="cmake",
    )
