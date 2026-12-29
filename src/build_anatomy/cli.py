"""Command-line interface for build-anatomy."""

from pathlib import Path

import click

from .analyzers.options import capture_options, request

from . import __version__
from .wheel_cli import wheel


def resolve_build_paths(
    log_file: str | None, build_dir: str | None
) -> tuple[Path | None, Path | None]:
    """Resolve paths to .ninja_log and build.ninja from arguments.

    Args:
        log_file: Direct path to .ninja_log file
        build_dir: Path to build directory containing ninja files

    Returns:
        Tuple of (ninja_log_path, build_ninja_path), either may be None

    Raises:
        click.UsageError: If neither argument provided or files not found
    """
    ninja_log_path: Path | None = None
    build_ninja_path: Path | None = None

    if log_file:
        ninja_log_path = Path(log_file)

    if build_dir:
        build_path = Path(build_dir)
        if not build_path.is_dir():
            raise click.UsageError(f"Build directory does not exist: {build_dir}")

        # Auto-detect files in build directory
        candidate_log = build_path / ".ninja_log"
        if candidate_log.exists():
            ninja_log_path = candidate_log

        candidate_ninja = build_path / "build.ninja"
        if candidate_ninja.exists():
            build_ninja_path = candidate_ninja

    if ninja_log_path is None and build_ninja_path is None:
        raise click.UsageError(
            "No ninja files found. Provide --build-dir or a log file path."
        )

    return ninja_log_path, build_ninja_path


@click.group()
@click.version_option(version=__version__)
def main() -> None:
    """Analyze build performance and inspect or compare wheel contents."""
    pass


@main.command()
@click.option(
    "--output",
    required=True,
    type=click.Path(path_type=Path),
    help="New directory for compiler resource records.",
)
@click.option("--cc", help="C compiler command; defaults to CC if set.")
@click.option("--cxx", help="C++ compiler command; defaults to CXX if set.")
@click.option("--fc", help="Fortran compiler command; defaults to FC if set.")
@click.option(
    "--native-file",
    type=click.Path(path_type=Path),
    help="Also write a new Meson native file with the wrapped compilers.",
)
@click.argument("command", nargs=-1, required=True, type=click.UNPROCESSED)
def capture(
    output: Path,
    cc: str | None,
    cxx: str | None,
    fc: str | None,
    native_file: Path | None,
    command: tuple[str, ...],
) -> None:
    """Capture compiler peak RSS and CPU time on Linux.

    Supply compiler commands explicitly or set CC/CXX/FC in the active build
    environment. Use a fresh build directory and put -- before COMMAND.
    """
    from .capture import capture_build
    from ._measure import exit_with_status

    try:
        status = capture_build(
            output,
            list(command),
            {"CC": cc, "CXX": cxx, "FC": fc},
            native_file=native_file,
        )
    except (OSError, ValueError) as exc:
        raise click.ClickException(str(exc)) from exc
    exit_with_status(status)


@main.command("build")
@click.argument("source", type=click.Path(exists=True, file_okay=False, path_type=Path))
@click.option(
    "--profile",
    type=click.Choice(["meson", "cmake", "meson-python", "scikit-build-core"]),
    default="meson",
    show_default=True,
)
@click.option(
    "--build-dir",
    required=True,
    type=click.Path(path_type=Path),
    help="New build directory.",
)
@click.option(
    "--output-dir",
    "-o",
    required=True,
    type=click.Path(path_type=Path),
    help="New directory for logs, evidence and report/site.",
)
@click.option(
    "--setup-arg",
    multiple=True,
    help="Repeat for setup arguments, e.g. --setup-arg=-Dtests=false.",
)
@click.option(
    "--python",
    "wheel_python",
    type=click.Path(exists=True, dir_okay=False, path_type=Path),
    help="Wheel-building Python; defaults to the analyzer interpreter (usually isolated under uvx).",
)
@click.option(
    "--isolation/--no-isolation",
    default=True,
    help="Use pip build isolation for wheel profiles.",
)
@click.option(
    "--target", multiple=True, help="Build only these build targets (repeatable)."
)
@click.option(
    "--jobs",
    "-j",
    type=click.IntRange(min=0),
    help="Ninja job limit; omit for its default, 0 for unlimited.",
)
@click.option(
    "--capture/--no-capture",
    default=False,
    help="Capture compiler CPU/RSS on Linux; opt-in.",
)
@click.option("--cc", help="C compiler command; defaults to CC.")
@click.option("--cxx", help="C++ compiler command; defaults to CXX.")
@click.option("--fc", help="Fortran compiler command; defaults to FC.")
@click.option(
    "--config",
    "config_path",
    type=click.Path(exists=True, dir_okay=False, path_type=Path),
)
@click.option("--site-url")
@click.option("--include-graph/--no-graph", default=None)
@capture_options
def build_native(
    source,
    profile,
    build_dir,
    output_dir,
    setup_arg,
    target,
    jobs,
    capture,
    cc,
    cxx,
    fc,
    config_path,
    site_url,
    include_graph,
    wheel_python,
    isolation,
    bloaty,
    bloaty_symbols,
):
    """Build a native project or Python wheel and report. Use report for existing trees."""
    from .drivers import cmake, meson

    run_native = cmake.run_native if profile == "cmake" else meson.run_native
    extra = {}
    if profile in {"meson-python", "scikit-build-core"}:
        from .drivers.wheel import run_local

        run_native = run_local
        extra = dict(python=wheel_python, profile=profile, isolation=isolation)
    elif wheel_python is not None or not isolation:
        raise click.UsageError("--python and --no-isolation require a wheel profile")
    from .config import load_config
    from ._measure import exit_with_status

    try:
        settings = load_config(config_path)
        status = run_native(
            source,
            build_dir,
            output_dir,
            setup_args=setup_arg,
            targets=target,
            jobs=jobs,
            capture=capture,
            compilers={"CC": cc, "CXX": cxx, "FC": fc},
            settings=settings,
            bloaty=request(bloaty, bloaty_symbols, settings),
            site_url=site_url,
            include_graph=include_graph,
            **extra,
        )
    except (OSError, ValueError, RuntimeError) as exc:
        raise click.ClickException(str(exc)) from exc
    if status == 0:
        click.echo(f"Report generated: {output_dir / 'report/site/index.html'}")
    exit_with_status(status)


@main.command()
@click.argument(
    "log_file", type=click.Path(exists=True, dir_okay=False), required=False
)
@click.option(
    "--build-dir",
    "-d",
    type=click.Path(exists=True, file_okay=False),
    help="Build directory containing .ninja_log and build.ninja.",
)
@click.option(
    "--top",
    "-n",
    default=10,
    help="Number of slowest targets to show.",
)
@click.option(
    "--run",
    "run_path",
    type=click.Path(exists=True, file_okay=False, path_type=Path),
    help="Analyze a portable run archive.",
)
def analyze(
    log_file: str | None, build_dir: str | None, top: int, run_path: Path | None
) -> None:
    """Analyze a ninja build log file.

    Provide either a direct path to a .ninja_log file, or use --build-dir
    to specify a build directory containing ninja files.
    """
    from .analyzer import analyze_build_log

    if run_path is not None:
        if log_file or build_dir:
            raise click.UsageError("--run cannot be combined with live inputs")
        from .pipeline import read_run

        try:
            snapshot = read_run(run_path)
        except (OSError, ValueError, KeyError, RuntimeError) as exc:
            raise click.ClickException(str(exc)) from exc
        if snapshot.timing is None:
            click.echo("Timing unavailable: this run has no measured executions.")
            return
        results = snapshot.timing
        ninja_log_path, build_ninja_path = run_path, None
    else:
        ninja_log_path, build_ninja_path = resolve_build_paths(log_file, build_dir)
        if ninja_log_path is None:
            raise click.UsageError("No .ninja_log file found.")
        results = analyze_build_log(ninja_log_path)

    click.echo(
        "\n" + click.style("Build Analysis for:", bold=True) + f" {ninja_log_path}"
    )
    duration = (
        f"{results['total_time']:.2f}s"
        if results["total_time"] is not None
        else "unavailable"
    )
    click.echo(f"Total build time: {duration}")
    click.echo(f"Total targets: {results['total_targets']}")

    if build_ninja_path:
        click.echo(f"Build file: {build_ninja_path}")

    click.echo(f"\nTop {top} slowest targets:")
    for i, target in enumerate(results["slowest_targets"][:top], 1):
        click.echo(f"  {i}. {target['name']} ({target['duration']:.2f}s)")


@main.command()
@click.argument(
    "ninja_file", type=click.Path(exists=True, dir_okay=False), required=False
)
@click.option(
    "--build-dir",
    "-d",
    type=click.Path(exists=True, file_okay=False),
    help="Build directory containing build.ninja.",
)
@click.option(
    "--target",
    "-t",
    help="Generate graph for specific target only.",
)
@click.option(
    "--output",
    "-o",
    type=click.Path(),
    help="Output file path (without extension).",
)
@click.option(
    "--format",
    "-f",
    type=click.Choice(["svg", "png", "pdf", "dot"]),
    default="svg",
    help="Output format.",
)
@click.option(
    "--max-depth",
    type=int,
    help="Maximum dependency depth to show.",
)
@click.option(
    "--with-times/--no-times",
    default=False,
    help="Annotate nodes with build times from .ninja_log.",
)
@click.option(
    "--run", "run_path", type=click.Path(exists=True, file_okay=False, path_type=Path)
)
def graph(
    ninja_file: str | None,
    build_dir: str | None,
    target: str | None,
    output: str | None,
    format: str,
    max_depth: int | None,
    with_times: bool,
    run_path: Path | None,
) -> None:
    """Generate a dependency graph from build.ninja.

    Provide either a direct path to a build.ninja file, or use --build-dir
    to specify a build directory.
    """
    from .analyzer import analyze_build_log
    from .graph import generate_dot, get_build_times_from_log, render_graph
    from .ninja_parser import parse_ninja_file

    if run_path is not None:
        if ninja_file or build_dir:
            raise click.UsageError("--run cannot be combined with live inputs")
        from .pipeline import read_run

        try:
            snapshot = read_run(run_path)
        except (OSError, ValueError, KeyError, RuntimeError) as exc:
            raise click.ClickException(str(exc)) from exc
        ninja_build = snapshot.ninja
        if ninja_build is None:
            raise click.UsageError("This run has no dependency graph")
        build_times = (
            get_build_times_from_log(snapshot.timing)
            if with_times and snapshot.timing
            else None
        )
    else:
        # Resolve build.ninja path
        build_ninja_path: Path | None = None
        ninja_log_path: Path | None = None

        if ninja_file:
            build_ninja_path = Path(ninja_file)

        if build_dir:
            build_path = Path(build_dir)
            candidate = build_path / "build.ninja"
            if candidate.exists():
                build_ninja_path = candidate
            log_candidate = build_path / ".ninja_log"
            if log_candidate.exists():
                ninja_log_path = log_candidate

        if build_ninja_path is None:
            raise click.UsageError(
                "No build.ninja file found. Provide --build-dir or a file path."
            )

        # Parse the ninja file
        ninja_build = parse_ninja_file(build_ninja_path)

        # Get build times if requested
        build_times: dict[str, float] | None = None
        if with_times:
            if ninja_log_path is None:
                click.echo(
                    "Warning: --with-times requires .ninja_log, "
                    "use --build-dir to auto-detect or times will be omitted.",
                    err=True,
                )
            else:
                log_results = analyze_build_log(ninja_log_path)
                build_times = get_build_times_from_log(log_results)

    # Generate the graph
    dot = generate_dot(
        ninja_build,
        target=target,
        max_depth=max_depth,
        build_times=build_times,
    )

    # Determine output path
    if output is None:
        output = "build_deps"
        if target:
            # Sanitize target name for filename
            safe_target = target.replace("/", "_").replace(".", "_")
            output = f"deps_{safe_target}"

    # Render
    try:
        output_file = render_graph(dot, output, format=format)
    except (OSError, RuntimeError) as exc:
        raise click.ClickException(str(exc)) from exc
    click.echo(f"Graph saved to: {output_file}")


@main.command()
@click.argument(
    "build_dir", type=click.Path(exists=True, file_okay=False), required=False
)
@click.option(
    "--output-dir",
    "-o",
    type=click.Path(),
    default="./build_report",
    help="Output directory for the report.",
)
@click.option(
    "--title",
    "-t",
    default="Build Report",
    help="Title for the report.",
)
@click.option(
    "--serve/--no-serve",
    default=False,
    help="Start a local development server after generation.",
)
@click.option(
    "--port",
    "-p",
    type=int,
    default=8000,
    help="Port for development server.",
)
@click.option(
    "--include-graph/--no-graph",
    default=None,
    help="Render dependency graphs; default: include when Graphviz is installed.",
)
@click.option(
    "--resources",
    type=click.Path(exists=True, file_okay=False, path_type=Path),
    help="Directory of compiler resource records produced by capture.",
)
@click.option(
    "--wheel",
    type=click.Path(exists=True, dir_okay=False, path_type=Path),
    help="Built wheel to inspect for download and installed-size breakdowns.",
)
@click.option("--site-url", help="Published report URL; enables instant navigation.")
@click.option(
    "--ninja-jobs",
    type=click.IntRange(min=0),
    help="Job limit used for the measured build (0: unlimited). Annotates the report; does not run or configure Ninja.",
)
@click.option(
    "--config",
    "config_path",
    type=click.Path(exists=True, dir_okay=False, path_type=Path),
    help="General report configuration. Defaults to build_anatomy.toml in the current directory, if present.",
)
@click.option(
    "--profile",
    type=click.Choice(["auto", "meson", "meson-python", "cmake", "scikit-build-core"]),
    default="auto",
    help="Analysis profile; automatic detection keeps ambiguous modules native.",
)
@click.option(
    "--run", "run_path", type=click.Path(exists=True, file_okay=False, path_type=Path)
)
@capture_options
def report(
    build_dir: str,
    output_dir: str,
    title: str,
    serve: bool,
    port: int,
    include_graph: bool | None,
    resources: Path | None,
    site_url: str | None,
    wheel: Path | None,
    ninja_jobs: int | None,
    config_path: Path | None,
    profile: str,
    run_path: Path | None,
    bloaty: bool,
    bloaty_symbols: int | None,
) -> None:
    """Generate a Zensical website with build analysis.

    BUILD_DIR is the path to the build directory containing .ninja_log
    and/or build.ninja files.
    """
    from .config import load_config

    try:
        settings = load_config(config_path)
    except (OSError, ValueError) as exc:
        raise click.ClickException(f"Cannot load configuration: {exc}") from exc
    build_path = Path(build_dir) if build_dir else None
    output_path = Path(output_dir)

    from .pipeline import BuildInputs, read_inputs, read_run, analyze, render

    try:
        if run_path is not None:
            if (
                build_path
                or resources
                or wheel
                or ninja_jobs is not None
                or profile != "auto"
                or bloaty
                or bloaty_symbols
            ):
                raise click.UsageError(
                    "--run cannot be combined with live build options"
                )
            snapshot = read_run(run_path)
            if config_path is not None:
                snapshot.inputs.settings = settings
        else:
            if build_path is None:
                raise click.UsageError("Provide BUILD_DIR or --run ARCHIVE")
            snapshot = read_inputs(
                BuildInputs(
                    build_path,
                    resources,
                    wheel,
                    profile=profile,
                    settings=settings,
                    bloaty=request(bloaty, bloaty_symbols, settings),
                    ninja_jobs=ninja_jobs,
                )
            )
        build_report = analyze(snapshot, title=title)
        site_path = render(
            snapshot,
            build_report,
            output_path,
            site_url=site_url,
            include_graph=include_graph,
        )
    except (OSError, ValueError, KeyError, RuntimeError) as exc:
        raise click.ClickException(str(exc)) from exc

    click.echo("\n" + click.style("Report generated:", fg="green") + f" {site_path}")
    click.echo(f"Open {site_path}/index.html in a browser to view.")

    if bloaty or bloaty_symbols:
        from .analyzers.presentation import check_capture

        try:
            check_capture(snapshot.run)
        except ValueError as exc:
            raise click.ClickException(str(exc)) from exc

    if serve:
        click.echo(f"\nStarting server at http://localhost:{port}")
        click.echo("Press Ctrl+C to stop.")
        from .site_generator import serve_site

        serve_site(output_path, port=port)


@main.command("save")
@click.option(
    "--build-dir",
    required=True,
    type=click.Path(exists=True, file_okay=False, path_type=Path),
)
@click.option("--output", required=True, type=click.Path(path_type=Path))
@click.option(
    "--resources", type=click.Path(exists=True, file_okay=False, path_type=Path)
)
@click.option("--wheel", type=click.Path(exists=True, dir_okay=False, path_type=Path))
@click.option(
    "--profile",
    default="auto",
    type=click.Choice(["auto", "meson", "meson-python", "cmake", "scikit-build-core"]),
)
@capture_options
@click.option(
    "--config",
    "config_path",
    type=click.Path(exists=True, dir_okay=False, path_type=Path),
)
def save_command(
    build_dir, output, resources, wheel, profile, bloaty, bloaty_symbols, config_path
):
    """Save observations before cleaning build outputs; no HTML is generated."""
    from .pipeline import BuildInputs, read_inputs
    from .storage.archive import save
    from .config import load_config

    try:
        settings = load_config(config_path)
        snapshot = read_inputs(
            BuildInputs(
                build_dir,
                resources=resources,
                wheel=wheel,
                profile=profile,
                settings=settings,
                bloaty=request(bloaty, bloaty_symbols, settings),
            )
        )
        assert snapshot.run is not None
        save(snapshot.run, output)
        if bloaty or bloaty_symbols:
            from .analyzers.presentation import check_capture

            check_capture(snapshot.run)
    except (OSError, ValueError, KeyError, RuntimeError) as exc:
        raise click.ClickException(str(exc)) from exc
    click.echo(f"Saved run {snapshot.run.id} to {output}")


@main.command("validate")
@click.argument(
    "archive", type=click.Path(exists=True, file_okay=False, path_type=Path)
)
def validate_command(archive):
    """Validate schemas, digests, counts and references completely offline."""
    from .storage.archive import load

    try:
        run = load(archive)
    except (OSError, ValueError, KeyError, RuntimeError) as exc:
        raise click.ClickException(str(exc)) from exc
    click.echo(f"Valid run {run.id} ({run.completeness.status})")


main.add_command(wheel)


if __name__ == "__main__":
    main()
