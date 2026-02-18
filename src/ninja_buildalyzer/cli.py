"""Command-line interface for ninja-buildalyzer."""

from pathlib import Path

import click
from rich.console import Console

from . import __version__
from .analyzer import analyze_build_log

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
@click.argument("log_file", type=click.Path(exists=True), required=False)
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


if __name__ == "__main__":
    main()
