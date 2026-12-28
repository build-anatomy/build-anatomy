"""Semantic replay assertions shared by the existing offline builds."""

from build_anatomy.pipeline import analyze, read_run, comparison_values
from build_anatomy.storage.archive import save


def preserve(snapshot, destination):
    report = analyze(snapshot)
    save(snapshot.run, destination)
    return report


def check_replay(original, archive):
    report = analyze(read_run(archive))
    assert comparison_values(report) == comparison_values(original)
    for key in (
        "parallelism",
        "header_exposure",
        "diagnostics",
        "wheel_contents",
        "largest_output",
    ):
        assert getattr(report, key) == getattr(original, key), key
