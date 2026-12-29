"""Thin CLI for standalone wheel analysis; inputs are never installed."""

from __future__ import annotations

import json
from pathlib import Path

import click

from .wheel_analysis import inspection_text, inspect_wheel
from .wheel_snapshot import encode_snapshot, load_wheel


def check_outputs(inputs: tuple[Path, ...], outputs: tuple[Path, ...]) -> None:
    for output in outputs:
        if any(
            output.resolve() == source.resolve()
            or (output.exists() and output.samefile(source))
            for source in inputs
        ):
            raise ValueError(f"Output would overwrite an input: {output}")
        if output.exists() or output.is_symlink():
            raise ValueError(f"Output already exists: {output}; choose a new path")
    if len({p.resolve() for p in outputs}) != len(outputs):
        raise ValueError("Output paths must be different")


def write_json(data: dict, destination: str | None) -> None:
    if destination is None:
        return
    text = json.dumps(data, indent=2, ensure_ascii=True) + "\n"
    if destination == "-":
        click.echo(text, nl=False)
    else:
        with Path(destination).open("x", encoding="utf-8") as stream:
            stream.write(text)


@click.group()
def wheel() -> None:
    """Inspect or compare local wheels without installing or building them."""


@wheel.command("inspect")
@click.argument("input", type=click.Path(exists=True, dir_okay=False, path_type=Path))
@click.option(
    "--json",
    "json_output",
    help="Save a portable snapshot; - writes only JSON to stdout.",
)
@click.option(
    "--top",
    type=click.IntRange(min=1),
    default=10,
    show_default=True,
    help="Number of entries per terminal table; never truncates saved observations.",
)
def inspect_command(input: Path, json_output: str | None, top: int) -> None:
    """Explain download and unpacked payload sizes in INPUT (wheel or snapshot)."""
    try:
        outputs = (Path(json_output),) if json_output and json_output != "-" else ()
        check_outputs((input,), outputs)
        observed = load_wheel(input)
        for warning in inspect_wheel(observed)["warnings"]:
            click.echo("Warning: " + warning, err=True)
        document = encode_snapshot(observed)
        write_json(document, json_output)
        if json_output != "-":
            click.echo(inspection_text(observed, top))
    except (OSError, ValueError) as exc:
        raise click.ClickException(str(exc)) from exc


@wheel.command("compare")
@click.argument(
    "baseline", type=click.Path(exists=True, dir_okay=False, path_type=Path)
)
@click.argument(
    "candidate", type=click.Path(exists=True, dir_okay=False, path_type=Path)
)
@click.option(
    "--json",
    "json_output",
    help="Save the complete comparison; - writes only JSON to stdout.",
)
@click.option(
    "--top",
    type=click.IntRange(min=1),
    default=10,
    show_default=True,
    help="Entries per terminal change table; saved inventories remain complete.",
)
def compare_command(
    baseline: Path, candidate: Path, json_output: str | None, top: int
) -> None:
    """Explain CANDIDATE minus BASELINE (local wheels or single-wheel snapshots)."""
    from .wheel_compare import encode_comparison, comparison_text

    try:
        outputs = (Path(json_output),) if json_output and json_output != "-" else ()
        check_outputs((baseline, candidate), outputs)
        old, new = load_wheel(baseline), load_wheel(candidate)
        document = encode_comparison(old, new)
        for warning in document["analysis"]["warnings"]:
            click.echo("Warning: " + warning, err=True)
        write_json(document, json_output)
        if json_output != "-":
            click.echo(comparison_text(old, new, top))
    except (OSError, ValueError) as exc:
        raise click.ClickException(str(exc)) from exc
