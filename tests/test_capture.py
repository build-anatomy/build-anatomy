"""Exercise the real subprocess boundary used by compiler resource capture."""

from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
import json
import os
from pathlib import Path
import shlex
import signal
import subprocess
import sys
import time

import pytest
from click.testing import CliRunner

from build_anatomy import _measure
from build_anatomy.analyzer import analyze_build_log
from build_anatomy.capture import attach_resources, capture_build
from build_anatomy.cli import main
from build_anatomy.report import BuildReport, TimingSection


pytestmark = pytest.mark.skipif(
    not sys.platform.startswith("linux"),
    reason="Resource capture is Linux-only",
)


def launcher(directory: Path, *command: str) -> list[str]:
    return [
        sys.executable,
        "-I",
        "-S",
        _measure.__file__,
        str(directory),
        "--",
        *command,
    ]


def records(directory: Path) -> list[dict]:
    return [json.loads(p.read_text()) for p in directory.glob("*.json")]


def test_descendant_accounting_and_streams(tmp_path: Path) -> None:
    # A GCC driver is small; cc1plus is a child. Exercise that same shape rather
    # than merely checking the launcher's or driver's own memory consumption.
    grandchild = "data = bytearray(64 * 1024**2); print('compiler stdout')"
    driver = (
        "import subprocess, sys; "
        f"subprocess.run([sys.executable, '-I', '-S', '-c', {grandchild!r}], check=True); "
        "print('compiler stderr', file=sys.stderr)"
    )
    result = subprocess.run(
        launcher(tmp_path, sys.executable, "-I", "-S", "-c", driver),
        capture_output=True,
        text=True,
        timeout=30,
    )
    assert result.returncode == 0, result.stderr
    assert result.stdout == "compiler stdout\n"
    assert result.stderr == "compiler stderr\n"
    (record,) = records(tmp_path)
    assert record["peak_process_rss_bytes"] >= 64 * 1024**2
    assert record["user_s"] + record["system_s"] > 0
    assert record["elapsed_s"] > 0


@pytest.mark.parametrize(
    "mode, expected", [("exit", 23), ("signal", -signal.SIGTERM), ("missing", 127)]
)
def test_failure_status_is_preserved(tmp_path: Path, mode: str, expected: int) -> None:
    command = [sys.executable, "-c", "raise SystemExit(23)"]
    if mode == "signal":
        command = [
            sys.executable,
            "-c",
            "import os, signal; os.kill(os.getpid(), signal.SIGTERM)",
        ]
    elif mode == "missing":
        command = [str(tmp_path / "missing-compiler")]
    result = subprocess.run(
        launcher(tmp_path, *command), capture_output=True, timeout=30
    )
    assert result.returncode == expected
    (record,) = records(tmp_path)
    assert record["exit_code"] == expected


def test_signal_to_launcher_reaches_child(tmp_path: Path) -> None:
    ready = tmp_path / "ready"
    code = f"from pathlib import Path; import time; Path({str(ready)!r}).touch(); time.sleep(60)"
    process = subprocess.Popen(launcher(tmp_path, sys.executable, "-c", code))
    try:
        deadline = time.monotonic() + 15
        while not ready.exists() and time.monotonic() < deadline:
            time.sleep(0.01)
        assert ready.exists()
        process.terminate()
        assert process.wait(timeout=15) == -signal.SIGTERM
        (record,) = records(tmp_path)
        assert record["exit_code"] == -signal.SIGTERM
    finally:
        if process.poll() is None:
            process.kill()
            process.wait()


def test_concurrent_records_are_independent(tmp_path: Path) -> None:
    def invoke(index: int) -> None:
        subprocess.run(
            launcher(tmp_path, sys.executable, "-c", f"x = {index}"),
            check=True,
            timeout=30,
        )

    with ThreadPoolExecutor(max_workers=4) as executor:
        list(executor.map(invoke, range(8)))
    measurements = records(tmp_path)
    assert len(measurements) == len({r["id"] for r in measurements}) == 8
    assert not list(tmp_path.glob("*.tmp"))


def test_response_files_are_retained(tmp_path: Path, monkeypatch) -> None:
    monkeypatch.chdir(tmp_path)
    (tmp_path / "outer.rsp").write_text('@inner.rsp -c "source file.cpp"')
    (tmp_path / "inner.rsp").write_text('-o "output file.o"')
    output, responses = _measure.compiler_output(["compiler", "@outer.rsp"])
    assert output == "output file.o"
    assert responses[str(tmp_path / "inner.rsp")] == '-o "output file.o"'
    assert _measure.compiler_output(["compiler", "-ofile.o"])[0] == "file.o"
    (tmp_path / "inner.rsp").write_text("@outer.rsp")
    with pytest.raises(ValueError, match="nested"):
        _measure.compiler_output(["compiler", "@outer.rsp"])


def test_bad_metadata_does_not_prevent_compilation(tmp_path: Path) -> None:
    result = subprocess.run(
        launcher(tmp_path, sys.executable, "-c", "pass", "@absent.rsp"),
        capture_output=True,
        timeout=30,
    )
    assert result.returncode == 0
    (record,) = records(tmp_path)
    assert record["output"] is None
    assert "metadata_error" in record


@pytest.fixture
def captured_build(tmp_path: Path, monkeypatch) -> tuple[Path, Path]:
    monkeypatch.chdir(tmp_path)
    for variable in ("CC", "CXX", "FC"):
        monkeypatch.delenv(variable, raising=False)
    # Spaces and an apostrophe exercise argv and shell quoting independently of
    # compiler naming conventions. This fake compiler behaves like GCC's -o.
    compiler = tmp_path / "compiler's script.py"
    compiler.write_text(
        "from pathlib import Path\nimport sys\n"
        "Path(sys.argv[sys.argv.index('-o') + 1]).write_text('object')\n"
    )
    command = shlex.join(
        [sys.executable, "-I", "-S", str(compiler), "--flag with space"]
    )
    monkeypatch.setenv("CXX", command)
    build_dir = tmp_path / "build"
    build_dir.mkdir()
    build_code = (
        "import os, shlex, subprocess; "
        f"os.chdir({str(build_dir)!r}); "
        "subprocess.run(shlex.split(os.environ['CXX']) + ['-o', 'file.o'], check=True)"
    )
    directory = tmp_path / "resources"
    result = capture_build(
        directory,
        [sys.executable, "-c", build_code],
        {"CC": None, "CXX": None, "FC": None},
    )
    assert result == 0
    assert os.environ["CXX"] == command  # Only the child environment changes.
    (build_dir / ".ninja_log").write_text(
        "# ninja log v7\n0\t25\t0\tfile.o\tabc\n0\t25\t0\tmodule.mod\tabc\n"
        "0\t30\t0\tunmeasured.o\tdef\n"
    )
    return build_dir, directory


def test_capture_to_report_and_multioutput(captured_build: tuple[Path, Path]) -> None:
    build_dir, directory = captured_build
    analysis = analyze_build_log(build_dir / ".ninja_log", resources=directory)
    assert analysis["resource_summary"] == {
        "recorded": 1,
        "matched": 1,
        "failed": 0,
        "unmatched": 0,
    }
    target = next(t for t in analysis["slowest_targets"] if "file.o" in t["outputs"])
    (record,) = records(directory / "records")
    assert target["cpu_s"] == record["user_s"] + record["system_s"]
    assert target["peak_process_rss_bytes"] > 0
    report = BuildReport.from_analysis(analysis, build_dir=build_dir)
    markdown = TimingSection().generate_markdown(report)
    assert "| Command | Duration | CPU Time | Peak RSS (MiB) |" in markdown
    assert "unmeasured.o</code> | 0.03s | — | — |" in markdown
    assert "**1 / 2** commands" in markdown
    assert markdown.count("| Command | Duration | CPU Time | Peak RSS (MiB) |") == 1


def test_rebuilt_outputs_do_not_get_stale_metrics(
    captured_build: tuple[Path, Path],
) -> None:
    build_dir, directory = captured_build
    (build_dir / "file.o").write_text("a different compilation")
    analysis = analyze_build_log(build_dir / ".ninja_log", resources=directory)
    assert analysis["resource_summary"]["matched"] == 0
    assert all("cpu_s" not in t for t in analysis["slowest_targets"])


def test_records_after_capture_are_ignored(captured_build: tuple[Path, Path]) -> None:
    build_dir, directory = captured_build
    (path,) = (directory / "records").glob("*.json")
    record = json.loads(path.read_text())
    manifest = json.loads((directory / "capture.json").read_text())
    record["started_ns"] = manifest["ended_ns"] + 1
    path.write_text(json.dumps(record))
    analysis = analyze_build_log(build_dir / ".ninja_log", resources=directory)
    assert analysis["resource_summary"]["recorded"] == 0


def test_same_filename_in_other_build_is_not_matched(
    captured_build: tuple[Path, Path],
) -> None:
    build_dir, directory = captured_build
    other = build_dir.parent / "other-build"
    other.mkdir()
    (other / ".ninja_log").write_text((build_dir / ".ninja_log").read_text())
    analysis = analyze_build_log(other / ".ninja_log", resources=directory)
    assert analysis["resource_summary"]["matched"] == 0


def test_repeated_outputs_are_ambiguous(captured_build: tuple[Path, Path]) -> None:
    build_dir, directory = captured_build
    targets = [{"name": "file.o"}, {"name": "file.o"}]
    assert attach_resources(targets, build_dir, directory)["matched"] == 0
    assert all("cpu_s" not in target for target in targets)


def test_empty_log_can_still_report_capture_summary(
    captured_build: tuple[Path, Path],
) -> None:
    build_dir, directory = captured_build
    (build_dir / ".ninja_log").write_text("# ninja log v7\n")
    analysis = analyze_build_log(build_dir / ".ninja_log", resources=directory)
    assert analysis["total_targets"] == 0
    assert analysis["resource_summary"]["unmatched"] == 1


def test_failed_capture_is_inspectable(tmp_path: Path, monkeypatch) -> None:
    for variable in ("CC", "CXX", "FC"):
        monkeypatch.delenv(variable, raising=False)
    result = CliRunner().invoke(
        main,
        [
            "capture",
            "--output",
            str(tmp_path / "records"),
            "--cc",
            sys.executable,
            "--",
            sys.executable,
            "-c",
            "import os, shlex, subprocess; "
            "raise SystemExit(subprocess.call(shlex.split(os.environ['CC']) + ['-c', 'exit(5)']))",
        ],
    )
    assert result.exit_code == 5, result.output
    summary = attach_resources([], tmp_path, tmp_path / "records")
    assert summary == {"recorded": 1, "matched": 0, "failed": 1, "unmatched": 0}
    manifest = json.loads((tmp_path / "records" / "capture.json").read_text())
    assert manifest["exit_code"] == 5


def test_capture_rejects_missing_compilers_and_reuse(
    tmp_path: Path, monkeypatch
) -> None:
    for variable in ("CC", "CXX", "FC"):
        monkeypatch.delenv(variable, raising=False)
    args = ["capture", "--output", str(tmp_path / "records")]
    command = ["--", sys.executable, "-c", "pass"]
    result = CliRunner().invoke(main, args + command)
    assert result.exit_code == 1
    assert "Set CC/CXX/FC" in result.output
    args += ["--cc", sys.executable]
    assert CliRunner().invoke(main, args + command).exit_code == 0
    result = CliRunner().invoke(main, args + command)
    assert result.exit_code == 1
    assert "File exists" in result.output


def test_explicit_compiler_overrides_environment(tmp_path: Path, monkeypatch) -> None:
    monkeypatch.setenv("CC", "nonexistent-compiler")
    native = tmp_path / "native.ini"
    capture_build(
        tmp_path / "records",
        [sys.executable, "-c", "pass"],
        {"CC": sys.executable},
        native_file=native,
    )
    manifest = json.loads((tmp_path / "records" / "capture.json").read_text())
    assert manifest["compilers"]["CC"] == [sys.executable]
    assert "[binaries]\nc = [" in native.read_text()


def test_native_export_rejects_unrepresentable_quotes(tmp_path: Path) -> None:
    compiler = shlex.join([sys.executable, "argument's value"])
    with pytest.raises(ValueError, match="apostrophes"):
        capture_build(
            tmp_path / "records",
            [sys.executable, "-c", "pass"],
            {"CC": compiler},
            native_file=tmp_path / "native.ini",
        )
    assert not (tmp_path / "records").exists()


def test_relative_compiler_keeps_its_symlink_name(tmp_path: Path, monkeypatch) -> None:
    monkeypatch.chdir(tmp_path)
    compiler = tmp_path / "custom-python"
    compiler.symlink_to(sys.executable)
    build_dir = tmp_path / "build"
    build_dir.mkdir()
    code = (
        "import os, shlex, subprocess; os.chdir('build'); "
        "subprocess.run(shlex.split(os.environ['CC']) + ['-c', 'pass'], check=True)"
    )
    result = capture_build(
        tmp_path / "records", [sys.executable, "-c", code], {"CC": "./custom-python"}
    )
    assert result == 0
    manifest = json.loads((tmp_path / "records" / "capture.json").read_text())
    assert manifest["compilers"]["CC"] == [str(compiler)]


def test_normalized_matches_survive_deleted_outputs(captured_build):
    from build_anatomy.model.actions import collect_actions, action_totals
    from build_anatomy.analyzer import parse_ninja_log, analyze_build_log

    build_dir, directory = captured_build
    timing = analyze_build_log(build_dir / ".ninja_log", resources=directory)
    actions, resources, _ = collect_actions(
        parse_ninja_log(build_dir / ".ninja_log"), timing
    )
    accepted = [r for r in resources if r.association == "accepted"]
    assert len(accepted) == 1
    before = action_totals(actions, resources)
    for action in actions:
        for output in action.outputs:
            (build_dir / output).unlink(missing_ok=True)
    assert action_totals(actions, resources) == before
    raw = analyze_build_log(build_dir / ".ninja_log", resources=directory)
    assert raw["resource_summary"]["matched"] == 0
    assert raw["resource_observations"][0]["reason"] == "missing-or-stale-output"
