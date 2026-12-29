"""Adapt CI's artifact layout to the shared report pipeline."""

from pathlib import Path
import json

from ..pipeline import BuildInputs, read_inputs, analyze, comparison_values, render


def analyze_run(
    output: Path,
    report_dir: Path,
    title: str,
    *,
    wheel: Path | None,
    site_url: str | None = None,
    profile: str = "meson-python",
    bloaty=None,
) -> dict:
    from ..storage.archive import save
    from ..pipeline import read_run

    archive = output / "normalized-run"
    if archive.exists():
        snapshot = read_run(archive)
    else:
        resources = output / "resources"
        snapshot = read_inputs(
            BuildInputs(
                output / "build",
                resources if resources.exists() else None,
                wheel,
                profile=profile,
                bloaty=bloaty,
            )
        )
        assert snapshot.run is not None
        save(snapshot.run, archive)
        if snapshot.bloaty_seconds is not None:
            timings_path = output / "stage-timings.json"
            timings = (
                json.loads(timings_path.read_text()) if timings_path.exists() else {}
            )
            timings["bloaty"] = snapshot.bloaty_seconds
            timings_path.write_text(json.dumps(timings, indent=2) + "\n")
    report = analyze(snapshot, title=title)
    result = comparison_values(report)
    render(snapshot, report, report_dir, site_url=site_url)
    from ..comparison_payload import write_public

    metadata_path = output / "metadata.json"
    metadata = json.loads(metadata_path.read_text()) if metadata_path.is_file() else {}
    if snapshot.run is not None:
        metadata["measurement_id"] = snapshot.run.id
    write_public(report_dir / "site", dict(metadata=metadata, metrics=result))
    if bloaty is not None:
        from ..analyzers.presentation import check_capture

        check_capture(snapshot.run)
    return result
