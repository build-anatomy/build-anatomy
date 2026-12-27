"""Command-line interface for ninja-buildalyzer."""

from pathlib import Path

import click
from rich.console import Console

from . import __version__
from .analyzer import analyze_build_log
from .graph import generate_dot, get_build_times_from_log, render_graph
from .site_generator import generate_site, serve_site
from .ninja_parser import parse_ninja_file
from .report import BuildReport

console = Console()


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
    """Analyze build performance of Meson/Ninja projects."""
    pass


@main.command()
@click.option("--output", required=True, type=click.Path(path_type=Path),
              help="New directory for compiler resource records.")
@click.option("--cc", help="C compiler command; defaults to CC if set.")
@click.option("--cxx", help="C++ compiler command; defaults to CXX if set.")
@click.option("--fc", help="Fortran compiler command; defaults to FC if set.")
@click.option("--native-file", type=click.Path(path_type=Path),
              help="Also write a new Meson native file with the wrapped compilers.")
@click.argument("command", nargs=-1, required=True, type=click.UNPROCESSED)
def capture(output: Path, cc: str | None, cxx: str | None, fc: str | None,
            native_file: Path | None, command: tuple[str, ...]) -> None:
    """Capture compiler peak RSS and CPU time on Linux.

    Supply compiler commands explicitly or set CC/CXX/FC in the active build
    environment. Use a fresh build directory and put -- before COMMAND.
    """
    from .capture import capture_build
    from ._measure import exit_with_status

    try:
        status = capture_build(output, list(command), {"CC": cc, "CXX": cxx, "FC": fc},
                               native_file=native_file)
    except (OSError, ValueError) as exc:
        raise click.ClickException(str(exc)) from exc
    exit_with_status(status)


@main.command()
@click.argument("log_file", type=click.Path(exists=True, dir_okay=False), required=False)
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
def analyze(log_file: str | None, build_dir: str | None, top: int) -> None:
    """Analyze a ninja build log file.

    Provide either a direct path to a .ninja_log file, or use --build-dir
    to specify a build directory containing ninja files.
    """
    ninja_log_path, build_ninja_path = resolve_build_paths(log_file, build_dir)

    if ninja_log_path is None:
        raise click.UsageError("No .ninja_log file found.")

    results = analyze_build_log(ninja_log_path)

    console.print(f"\n[bold]Build Analysis for:[/bold] {ninja_log_path}")
    console.print(f"[bold]Total build time:[/bold] {results['total_time']:.2f}s")
    console.print(f"[bold]Total targets:[/bold] {results['total_targets']}")

    if build_ninja_path:
        console.print(f"[dim]Build file:[/dim] {build_ninja_path}")

    console.print(f"\n[bold]Top {top} slowest targets:[/bold]")
    for i, target in enumerate(results["slowest_targets"][:top], 1):
        console.print(f"  {i}. {target['name']} ({target['duration']:.2f}s)")


@main.command()
@click.argument("ninja_file", type=click.Path(exists=True, dir_okay=False), required=False)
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
def graph(
    ninja_file: str | None,
    build_dir: str | None,
    target: str | None,
    output: str | None,
    format: str,
    max_depth: int | None,
    with_times: bool,
) -> None:
    """Generate a dependency graph from build.ninja.

    Provide either a direct path to a build.ninja file, or use --build-dir
    to specify a build directory.
    """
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
            console.print(
                "[yellow]Warning:[/yellow] --with-times requires .ninja_log, "
                "use --build-dir to auto-detect or times will be omitted."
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
    output_file = render_graph(dot, output, format=format)
    console.print(f"[green]Graph saved to:[/green] {output_file}")


@main.command()
@click.argument("build_dir", type=click.Path(exists=True, file_okay=False))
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
    default=True,
    help="Include dependency graph in report.",
)
@click.option(
    "--resources", type=click.Path(exists=True, file_okay=False, path_type=Path),
    help="Directory of compiler resource records produced by capture.",
)
@click.option(
    "--wheel", type=click.Path(exists=True, dir_okay=False, path_type=Path),
    help="Built wheel to inspect for download and installed-size breakdowns.",
)
@click.option("--site-url", help="Published report URL; enables instant navigation.")
@click.option("--ninja-jobs", type=click.IntRange(min=0), help="Job limit used for the measured build (0: unlimited). Annotates the report; does not run or configure Ninja.")
@click.option(
    "--config", "config_path", type=click.Path(exists=True, dir_okay=False, path_type=Path),
    help="General report configuration. Defaults to ninja_buildalyzer.toml in the current directory, if present.",
)
def report(
    build_dir: str,
    output_dir: str,
    title: str,
    serve: bool,
    port: int,
    include_graph: bool,
    resources: Path | None,
    site_url: str | None,
    wheel: Path | None,
    ninja_jobs: int | None,
    config_path: Path | None,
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
    build_path = Path(build_dir)
    output_path = Path(output_dir)

    # Find ninja files
    ninja_log_path = build_path / ".ninja_log"
    build_ninja_path = build_path / "build.ninja"

    if not ninja_log_path.exists() and not build_ninja_path.exists():
        raise click.UsageError(
            f"No ninja files found in {build_dir}. "
            "Expected .ninja_log and/or build.ninja."
        )

    # Analyze log if available
    log_analysis = None
    if ninja_log_path.exists():
        console.print(f"[dim]Analyzing:[/dim] {ninja_log_path}")
        try:
            log_analysis = analyze_build_log(ninja_log_path, resources=resources)
        except (OSError, ValueError, KeyError) as exc:
            raise click.ClickException(f"Cannot load build measurements: {exc}") from exc
    elif resources is not None:
        raise click.UsageError("--resources requires a .ninja_log to match measurements")

    # Parse build.ninja if available
    ninja_build = None
    if build_ninja_path.exists():
        console.print(f"[dim]Parsing:[/dim] {build_ninja_path}")
        ninja_build = parse_ninja_file(build_ninja_path)

    # Create report
    build_report = BuildReport.from_analysis(
        log_analysis=log_analysis,
        ninja_build=ninja_build,
        build_dir=build_path,
        title=title,
        wheel_path=wheel,
        ninja_jobs=ninja_jobs,
    )
    build_report.site_url = site_url
    if "headers" in settings:
        from .header_components import group_components

        group_components(build_report.header_exposure, settings["headers"])

    # Get build times for graph annotations
    build_times: dict[str, float] | None = None
    if log_analysis:
        build_times = get_build_times_from_log(log_analysis)

    # Generate dependency graph if requested and build.ninja exists
    if include_graph and ninja_build:
        console.print("[dim]Generating dependency graph...[/dim]")
        dot = generate_dot(ninja_build, build_times=build_times)
        graph_path = output_path / "docs" / "deps"
        output_path.mkdir(parents=True, exist_ok=True)
        (output_path / "docs").mkdir(exist_ok=True)
        rendered = render_graph(dot, graph_path, format="svg")
        build_report.graph_svg_path = rendered

    # Generate site
    console.print(f"[dim]Generating report in:[/dim] {output_path}")
    site_path = generate_site(
        build_report,
        output_path,
        build=True,
        ninja_build=ninja_build,
        build_times=build_times,
        ninja_log_path=ninja_log_path if ninja_log_path.exists() else None,
    )

    console.print(f"\n[green]Report generated:[/green] {site_path}")
    console.print(f"[dim]Open {site_path}/index.html in a browser to view.[/dim]")

    if serve:
        console.print(f"\n[bold]Starting server at http://localhost:{port}[/bold]")
        console.print("[dim]Press Ctrl+C to stop.[/dim]")
        serve_site(output_path, port=port)


if __name__ == "__main__":
    main()
