"""Adapt CI's artifact layout to the shared report pipeline."""

from pathlib import Path

from ..pipeline import BuildInputs, read_inputs, analyze, metrics, render


def analyze_run(
    output: Path,
    report_dir: Path,
    title: str,
    *,
    wheel: Path | None,
    site_url: str | None = None,
    profile: str = "meson-python",
) -> dict:
    resources = output / "resources"
    snapshot = read_inputs(
        BuildInputs(
            output / "build",
            resources if resources.exists() else None,
            wheel,
            profile=profile,
        )
    )
    report = analyze(snapshot, title=title)
    result = metrics(report)
    render(snapshot, report, report_dir, site_url=site_url)
    return result
