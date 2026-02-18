"""Command-line interface for ninja-buildalyzer."""

import click
from rich.console import Console

from . import __version__
from .analyzer import analyze_build_log

console = Console()


@click.group()
@click.version_option(version=__version__)
def main() -> None:
    """Analyze build performance of Meson/Ninja projects."""
    pass


@main.command()
@click.argument("log_file", type=click.Path(exists=True))
@click.option(
    "--top",
    "-n",
    default=10,
    help="Number of slowest targets to show.",
)
def analyze(log_file: str, top: int) -> None:
    """Analyze a ninja build log file."""
    results = analyze_build_log(log_file)

    console.print(f"\n[bold]Build Analysis for:[/bold] {log_file}")
    console.print(f"[bold]Total build time:[/bold] {results['total_time']:.2f}s")
    console.print(f"[bold]Total targets:[/bold] {results['total_targets']}")

    console.print(f"\n[bold]Top {top} slowest targets:[/bold]")
    for i, target in enumerate(results["slowest_targets"][:top], 1):
        console.print(f"  {i}. {target['name']} ({target['duration']:.2f}s)")


if __name__ == "__main__":
    main()
