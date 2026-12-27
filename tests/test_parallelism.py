"""Known schedules distinguish dependency slack from actual scheduling delays."""

import json

import pandas as pd
import pytest

from ninja_buildalyzer.ninja_parser import parse_ninja_file
from ninja_buildalyzer.parallelism import analyze_parallelism, recorded_jobs
from ninja_buildalyzer.parallelism_page import render_parallelism


def manifest(tmp_path, text):
    path = tmp_path / "build.ninja"
    path.write_text(text)
    return parse_ninja_file(path)


def log(*commands):
    rows = []
    for i, (outputs, start, end) in enumerate(commands):
        for output in outputs.split(","):
            rows.append(
                {
                    "command_id": i,
                    "build_id": 0,
                    "target": output,
                    "start_ms": int(start * 1000),
                    "end_ms": int(end * 1000),
                }
            )
    return pd.DataFrame(
        rows, columns=["command_id", "build_id", "target", "start_ms", "end_ms"]
    )


def test_dependency_path_slack_and_observed_wait_are_separate(tmp_path):
    build = manifest(
        tmp_path,
        """
build generated: gen
build slow: cc generated
build fast: cc generated
build link: ld slow fast
build independent: cc
""",
    )
    data = analyze_parallelism(
        log(
            ("generated", 0, 10),
            ("slow", 20, 60),
            ("fast", 10, 30),
            ("link", 70, 80),
            ("independent", 0, 50),
        ),
        build,
        jobs=4,
    )
    assert data["model"]["critical_path_s"] == 60
    assert data["work_s"] == 130
    assert data["elapsed_s"] == 80
    assert data["average_jobs"] == 130 / 80
    assert data["peak_jobs"] == 3
    commands = {c["name"]: c for c in data["commands"]}
    assert commands["fast"]["slack_s"] == 20
    assert commands["independent"]["slack_s"] == 10
    assert commands["fast"]["earliest_start_s"] == 10
    assert commands["fast"]["latest_start_s"] == 30
    assert commands["slow"]["start_gap_s"] == 10
    assert commands["link"]["start_gap_s"] == 10
    assert commands["slow"]["slack_s"] == 0
    assert data["model"]["selected_path"] == [0, 1, 3]
    assert (
        sum((s["end_s"] - s["start_s"]) * s["jobs"] for s in data["segments"])
        == data["work_s"]
    )
    assert (
        sum((s["end_s"] - s["start_s"]) * s["path_jobs"] for s in data["segments"])
        == 60
    )
    assert {b["jobs"]: b["lower_bound_s"] for b in data["bounds"]} == {4: 60, 8: 60}
    assert data["model"]["barriers"][0]["commands"] == 3
    assert "not CPU-seconds" in render_parallelism(data)


def test_multi_output_phony_implicit_and_order_only_dependencies(tmp_path):
    build = manifest(
        tmp_path,
        """
build gen.c | gen.h: gen
build alias: phony gen.h
build object: cc gen.c | alias
build lib.a: archive object
build consumer.o: cc || lib.a
""",
    )
    data = analyze_parallelism(
        log(
            ("gen.c,gen.h", 0, 10),
            ("object", 10, 30),
            ("lib.a", 30, 35),
            ("consumer.o", 35, 65),
        ),
        build,
    )
    assert len(data["commands"]) == 4
    assert data["work_s"] == data["model"]["critical_path_s"] == 65
    assert "Ordering to review" in render_parallelism(data)


def test_validations_do_not_order_the_requesting_command(tmp_path):
    build = manifest(
        tmp_path,
        "build a: cc |@ validation\nbuild b: link a\nbuild validation: check b\n",
    )
    data = analyze_parallelism(
        log(("a", 0, 10), ("b", 10, 20), ("validation", 20, 30)), build
    )
    assert data["model"]["status"] == "modeled"
    assert data["model"]["critical_path_s"] == 30


def test_pools_limit_schedule_but_not_dependency_model(tmp_path):
    build = manifest(
        tmp_path,
        """
pool links
  depth = 1
rule link
  command = c++ -flto $in -o $out
  pool = links
build a: link
build b: link
build c: link
  pool =
""",
    )
    data = analyze_parallelism(
        log(("a", 0, 10), ("b", 10, 20), ("c", 0, 10)), build, jobs=4
    )
    assert data["model"]["critical_path_s"] == 10
    assert data["elapsed_s"] == 20
    assert [c["pool"] for c in data["commands"]] == ["links", "links", ""]
    assert all(c["critical"] for c in data["commands"])
    assert len(data["model"]["selected_path"]) == 1
    assert data["commands"][1]["start_gap_s"] == 10
    assert "enables LTO" in render_parallelism(data)
    assert "Recorded pools" in render_parallelism(data)
    assert data["model"]["pools"]["links"] == 1


def test_dyndep_and_unmeasured_producer(tmp_path):
    (tmp_path / "dynamic.dd").write_text(
        "ninja_dyndep_version = 1\nbuild b: dyndep | a\n"
    )
    build = manifest(
        tmp_path,
        "build clean: gen\nbuild a: cc clean\nbuild b: cc\n  dyndep = dynamic.dd\n",
    )
    data = analyze_parallelism(log(("a", 0, 2), ("b", 2, 5)), build)
    assert data["model"]["critical_path_s"] == 5
    assert data["model"]["unmeasured_producers"] == 1
    assert data["model"]["loaded_dyndeps"] == 1
    assert data["commands"][1]["known_ready_s"] == 2


def test_missing_dyndep_is_reported(tmp_path):
    with pytest.warns(UserWarning, match="Missing Ninja dyndep"):
        build = manifest(tmp_path, "build a: cc\n  dyndep = absent.dd\n")
    data = analyze_parallelism(log(("a", 0, 1)), build)
    assert any(
        "dynamic-dependency files are missing" in note
        for note in data["model"]["notes"]
    )


@pytest.mark.parametrize(
    "text,commands,message",
    [
        ("build a: cc b\nbuild b: cc a", (("a", 0, 1), ("b", 1, 2)), "cycle"),
        ("build a: cc\nbuild b: cc a", (("a", 0, 10), ("b", 5, 6)), "started before"),
        ("build a: cc", (("a", 0, 1), ("a", 1, 2)), "more than once"),
        ("build a: cc\nbuild b: cc", (("a,b", 0, 1),), "multiple manifest"),
    ],
)
def test_inconsistent_models_withhold_metrics(tmp_path, text, commands, message):
    data = analyze_parallelism(log(*commands), manifest(tmp_path, text))
    assert data["model"]["status"] == "inconsistent"
    assert data["model"]["critical_path_s"] is None
    assert any(message in note for note in data["model"]["notes"])
    assert all(c["slack_s"] is None and c["critical"] is None for c in data["commands"])
    assert data["work_s"] > 0
    assert data["segments"]


def test_unknown_manifest_preserves_observations_and_unmatched_is_flagged(tmp_path):
    frame = log(("a", 2, 4), ("unknown", 4, 5))
    data = analyze_parallelism(frame)
    assert data["model"]["critical_path_s"] is None
    assert data["elapsed_s"] == data["work_s"] == 3
    assert data["configured_jobs"] is None
    data = analyze_parallelism(frame, manifest(tmp_path, "build a: cc"))
    assert data["model"]["unmatched_commands"] == 1


def test_half_open_intervals_idle_gaps_and_tail(tmp_path):
    frame = log(
        ("a", 0, 10), ("b", 0, 5), ("c", 5, 10), ("d", 12, 14), ("zero", 10, 10)
    )
    data = analyze_parallelism(frame, jobs=2)
    assert data["peak_jobs"] == 2  # b -> c handoff is never three jobs.
    assert data["tail_start_s"] == 10
    assert data["tail_s"] == 4
    assert any(
        s["jobs"] == 0 and s["start_s"] == 10 and s["end_s"] == 12
        for s in data["segments"]
    )
    assert data["work_s"] == 22
    assert data["commands"][3]["tail_overlap_s"] == 2
    assert analyze_parallelism(frame, jobs=0)["configured_jobs"] == 0


def test_zero_duration_empty_and_combined_invocations(tmp_path):
    for frame in (log(), log(("zero", 0, 0))):
        data = analyze_parallelism(frame)
        assert data["average_jobs"] == 0
        assert "nan" not in render_parallelism(data).lower()
    frame = log(("a", 0, 1), ("b", 1, 2))
    frame.loc[1, "build_id"] = 1
    assert analyze_parallelism(frame)["model"]["status"] == "inconsistent"


@pytest.mark.parametrize(
    "args,expected",
    [
        (["/bin/ninja", "-j", "8"], 8),
        (["ninja", "-j4"], 4),
        (["ninja", "-j0"], 0),
        (["ninja", "-j2", "-j3"], 3),
        (["ninja"], None),
        (["python", "-m", "build", "-j8"], None),
        (["ninja", "--", "-j8"], None),
    ],
)
def test_only_explicit_ninja_job_limits_are_inferred(tmp_path, args, expected):
    (tmp_path / "capture.json").write_text(json.dumps({"command": args}))
    assert recorded_jobs(tmp_path) == expected


def test_embedded_chart_data_cannot_close_script(tmp_path):
    frame = log(("</script><script>alert(1)</script>", 0, 1))
    page = render_parallelism(analyze_parallelism(frame, manifest(tmp_path, "")))
    assert "<script>alert(1)" not in page
    assert "\\u003c" in page
