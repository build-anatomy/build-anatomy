"""Configure a fresh native Meson/Ninja build, then analyze its artifacts."""

from __future__ import annotations

from pathlib import Path
import sys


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
    if not (source / "meson.build").is_file():
        raise ValueError(f"No meson.build in {source}")
    if build_dir.exists():
        raise ValueError(
            "Use a new build directory; existing trees belong in the report command"
        )
    if output.exists():
        raise ValueError("Use a new output directory to keep independent runs separate")
    if output == build_dir or output.is_relative_to(build_dir):
        raise ValueError("The run directory must not be inside the build directory")
    if jobs is not None and jobs < 0:
        raise ValueError("Parallelism must be nonnegative")
    if capture and not sys.platform.startswith("linux"):
        raise ValueError(
            "Resource capture currently supports Linux only; omit --capture for timing"
        )
    # A cross compiler can come from a different machine-file section and escape
    # the native wrappers. Reject that combination rather than claim coverage.
    if capture and any(a.startswith("--cross-file") for a in setup_args):
        raise ValueError(
            "Captured builds currently support native compiler selection only"
        )
    if any(
        a == "--backend" or a.startswith(("--backend=", "-Dbackend="))
        for a in setup_args
    ):
        raise ValueError("The native driver requires the Ninja backend")
    output.mkdir(parents=True)
    compilers = compilers or {"CC": None, "CXX": None, "FC": None}
    native_file = output / "capture-native.ini" if capture else None
    setup = [
        "meson",
        "setup",
        str(build_dir),
        str(source),
        "--backend=ninja",
        "--buildtype=release",
        *setup_args,
    ]
    if native_file:
        # Last native file wins for [binaries], including user machine files.
        setup.extend(["--native-file", str(native_file)])
    compile_args = ["meson", "compile", "-C", str(build_dir)]
    if jobs is not None:
        # Forward to Ninja explicitly: Meson may treat -j0 as "unspecified".
        compile_args.append(f"--ninja-args=-j{jobs}")
    compile_args.extend(targets)
    from .common import run_configured

    return run_configured(
        source,
        build_dir,
        output,
        setup=setup,
        compile_args=compile_args,
        compilers=compilers,
        capture=capture,
        setup_args=setup_args,
        targets=targets,
        jobs=jobs,
        settings=settings,
        bloaty=bloaty,
        site_url=site_url,
        include_graph=include_graph,
        title=title,
        profile="meson",
        native_file=native_file,
    )
