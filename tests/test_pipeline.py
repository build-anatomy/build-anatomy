"""CLI and CI share analysis; producing metrics never renders a site."""

from build_anatomy.pipeline import BuildInputs, read_inputs, analyze, comparison_values
from build_anatomy.ci.analysis import analyze_run


def test_shared_analysis_and_multioutput_without_rendering(tmp_path, monkeypatch):
    root = tmp_path / "build"
    root.mkdir()
    (root / "build.ninja").write_text("build a.o b.o: cc source.c\n")
    (root / ".ninja_log").write_text(
        "# ninja log v7\n0\t2000\t0\ta.o\tab\n0\t2000\t0\tb.o\tab\n"
    )
    snapshot = read_inputs(BuildInputs(root, profile="meson-python"))
    report = analyze(snapshot)
    expected = comparison_values(report)
    assert expected["duration"] == 2
    assert len(expected["targets"]) == 1
    assert expected["cpu_s"] is None
    assert expected["wheel_size_bytes"] is None
    assert expected["peak_process_rss_bytes"] is None
    seen = []
    monkeypatch.setattr(
        "build_anatomy.ci.analysis.render", lambda *a, **k: seen.append(a)
    )
    assert analyze_run(tmp_path, tmp_path / "report", "CI", wheel=None) == expected
    assert len(seen) == 1
