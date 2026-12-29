"""Thin CLI for standalone wheel analysis; inputs are never installed."""

from __future__ import annotations

import json
from pathlib import Path

import click

from .analyzers.options import capture_options, request
from .config import load_config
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
        if not output.parent.is_dir():
            raise ValueError(f"Output directory does not exist: {output.parent}")
    if len({p.resolve() for p in outputs}) != len(outputs):
        raise ValueError("Output paths must be different")


def output_paths(json_output: str | None, html_output: Path | None) -> tuple[Path, ...]:
    paths = (Path(json_output),) if json_output and json_output != "-" else ()
    if html_output:
        if str(html_output) == "-":
            raise ValueError("--html requires a file path; use --json - for stdout")
        paths += (html_output,)
    return paths


def write_html(text: str, destination: Path) -> None:
    with destination.open("x", encoding="utf-8") as stream:
        stream.write(text)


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
    "--html",
    "html_output",
    type=click.Path(dir_okay=False, path_type=Path),
    help="Write a self-contained offline HTML report.",
)
@click.option(
    "--top",
    type=click.IntRange(min=1),
    default=10,
    show_default=True,
    help="Number of entries per terminal table; never truncates saved observations.",
)
@capture_options
@click.option(
    "--bloaty-in",
    type=click.Path(exists=True, dir_okay=False, path_type=Path),
    help="Replay explicit ELF evidence for this wheel or snapshot.",
)
@click.option(
    "--bloaty-out",
    type=click.Path(dir_okay=False, path_type=Path),
    help="Save reusable ELF evidence separately from the snapshot.",
)
@click.option(
    "--config",
    "config_path",
    type=click.Path(exists=True, dir_okay=False, path_type=Path),
)
def inspect_command(
    input: Path,
    json_output: str | None,
    html_output: Path | None,
    top: int,
    bloaty: bool,
    bloaty_symbols: int | None,
    bloaty_in: Path | None,
    bloaty_out: Path | None,
    config_path: Path | None,
) -> None:
    """Explain download and unpacked payload sizes in INPUT (wheel or snapshot)."""
    try:
        capture = request(bloaty, bloaty_symbols, load_config(config_path))
        if capture and bloaty_in:
            raise ValueError("Choose live --bloaty or --bloaty-in, not both")
        if capture and input.suffix.lower() == ".json":
            raise ValueError(
                "Live Bloaty needs the original wheel; snapshots contain no binary payload. Use --bloaty-in for replay."
            )
        if bloaty_out and not (capture or bloaty_in):
            raise ValueError("--bloaty-out requires capture or supplied evidence")
        check_outputs(
            (input,) + ((bloaty_in,) if bloaty_in else ()),
            output_paths(json_output, html_output)
            + ((bloaty_out,) if bloaty_out else ()),
        )
        observed = load_wheel(input)
        evidence, model = None, None
        if capture or bloaty_in:
            from .analyzers.capture import capture_wheel
            from .analyzers.evidence import load_wheel_evidence
            from .analyzers.presentation import wheel_view

            if capture:
                evidence = capture_wheel(input, observed, capture.runner())
            else:
                assert bloaty_in is not None
                evidence = load_wheel_evidence(bloaty_in, observed)
            model = wheel_view(evidence)
        for warning in inspect_wheel(observed)["warnings"]:
            click.echo("Warning: " + warning, err=True)
        document = encode_snapshot(observed)
        if html_output:
            from .wheel_report import render_wheel_report

            write_html(
                render_wheel_report(observed, top=top, binary_analysis=model),
                html_output,
            )
        write_json(document, json_output)
        if json_output != "-":
            click.echo(inspection_text(observed, top))
        if evidence is not None:
            from .analyzers.evidence import all_failed
            from .analyzers.presentation import terminal_summary

            write_json(evidence, str(bloaty_out) if bloaty_out else None)
            click.echo(terminal_summary(evidence), err=json_output == "-")
            if capture and all_failed(evidence):
                raise ValueError(
                    "Bloaty failed for every attempted eligible binary; requested outputs were preserved"
                )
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
    "--html",
    "html_output",
    type=click.Path(dir_okay=False, path_type=Path),
    help="Write a self-contained offline HTML comparison.",
)
@click.option(
    "--top",
    type=click.IntRange(min=1),
    default=10,
    show_default=True,
    help="Entries per terminal change table; saved inventories remain complete.",
)
@capture_options
@click.option(
    "--baseline-bloaty", type=click.Path(exists=True, dir_okay=False, path_type=Path)
)
@click.option(
    "--candidate-bloaty", type=click.Path(exists=True, dir_okay=False, path_type=Path)
)
@click.option(
    "--bloaty-out",
    type=click.Path(dir_okay=False, path_type=Path),
    help="Save a separate, reusable ELF comparison document.",
)
@click.option(
    "--config",
    "config_path",
    type=click.Path(exists=True, dir_okay=False, path_type=Path),
)
def compare_command(
    baseline: Path,
    candidate: Path,
    json_output: str | None,
    html_output: Path | None,
    top: int,
    bloaty: bool,
    bloaty_symbols: int | None,
    baseline_bloaty: Path | None,
    candidate_bloaty: Path | None,
    bloaty_out: Path | None,
    config_path: Path | None,
) -> None:
    """Explain CANDIDATE minus BASELINE (local wheels or single-wheel snapshots)."""
    from .wheel_compare import encode_comparison, comparison_text

    try:
        capture = request(bloaty, bloaty_symbols, load_config(config_path))
        supplied = tuple(p for p in (baseline_bloaty, candidate_bloaty) if p)
        if capture and supplied:
            raise ValueError("Choose live capture or supplied evidence, not both")
        if capture and any(p.suffix.lower() == ".json" for p in (baseline, candidate)):
            raise ValueError(
                "Live Bloaty comparison needs two original wheels; snapshots contain no binary payload"
            )
        if bloaty_out and not (capture or supplied):
            raise ValueError("--bloaty-out requires capture or supplied evidence")
        check_outputs(
            (baseline, candidate) + supplied,
            output_paths(json_output, html_output)
            + ((bloaty_out,) if bloaty_out else ()),
        )
        old, new = load_wheel(baseline), load_wheel(candidate)
        elf_document, model = None, None
        evidence = []
        if capture or supplied:
            from .analyzers.capture import capture_wheel
            from .analyzers.evidence import load_wheel_evidence
            from .analyzers.comparison import encode_delta, comparison_view

            runner = capture.runner() if capture else None
            for path, observed, sidecar in (
                (baseline, old, baseline_bloaty),
                (candidate, new, candidate_bloaty),
            ):
                evidence.append(
                    capture_wheel(path, observed, runner)
                    if runner
                    else load_wheel_evidence(sidecar, observed)
                    if sidecar
                    else None
                )
            elf_document = encode_delta(old, new, *evidence)
            model = comparison_view(elf_document)
        document = encode_comparison(old, new)
        for warning in document["analysis"]["warnings"]:
            click.echo("Warning: " + warning, err=True)
        if html_output:
            from .wheel_report import render_wheel_report

            write_html(
                render_wheel_report(old, new, top=top, binary_analysis=model),
                html_output,
            )
        write_json(document, json_output)
        if json_output != "-":
            click.echo(comparison_text(old, new, top))
        if elf_document is not None:
            from .analyzers.evidence import all_failed
            from .analyzers.presentation import terminal_summary

            write_json(elf_document, str(bloaty_out) if bloaty_out else None)
            for side, item in zip(("Baseline", "Candidate"), evidence):
                if item is not None:
                    click.echo(
                        side + ": " + terminal_summary(item), err=json_output == "-"
                    )
            for warning in elf_document["analysis"]["warnings"]:
                click.echo("Warning: " + warning, err=True)
            if capture and any(all_failed(item) for item in evidence if item):
                raise ValueError(
                    "Bloaty failed for every attempted eligible binary on a side; requested outputs were preserved"
                )
    except (OSError, ValueError) as exc:
        raise click.ClickException(str(exc)) from exc
