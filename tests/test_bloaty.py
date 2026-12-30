"""Adapter checks use captured CSV and controlled subprocesses, not Bloaty."""

from pathlib import Path
import sys

import pytest

from build_anatomy.analyzers.bloaty import (
    Config,
    Runner,
    ToolError,
    parse_csv,
    run_bounded,
    validate_config,
)

FIXTURE = Path(__file__).parent / "fixtures/bloaty"


def test_captured_csv():
    sections = parse_csv((FIXTURE / "sections.csv").read_text(), "sections")
    assert any(r.label == ".text" and r.file_bytes > 0 for r in sections)
    assert any(
        r.label == ".bss" and r.vm_bytes > 0 and r.file_bytes == 0 for r in sections
    )
    symbols = parse_csv((FIXTURE / "symbols.csv").read_text(), "symbols")
    assert any(r.label == "long combine<int, long>(int, long)" for r in symbols)
    assert any(r.kind == "other" for r in symbols)
    stripped = parse_csv((FIXTURE / "stripped-symbols.csv").read_text(), "symbols")
    assert all(r.kind != "symbol" for r in stripped)


def test_duplicate_labels_and_zero():
    rows = parse_csv("sections,filesize,vmsize\nx,0,9\nx,4,0\ny,0,0\n", "sections")
    assert [(r.label, r.file_bytes, r.vm_bytes) for r in rows] == [
        ("x", 4, 9),
        ("y", 0, 0),
    ]


@pytest.mark.parametrize(
    "text",
    [
        "",
        "sections,filesize\nx,1",
        "sections,filesize,vmsize\nx,-1,0",
        "sections,filesize,vmsize\nx,1k,0",
        "sections,filesize,vmsize",
        'sections,filesize,vmsize\n"broken,1,2',
    ],
)
def test_invalid_csv(text):
    with pytest.raises(ToolError):
        parse_csv(text, "sections")


@pytest.mark.parametrize(
    "code,timeout,limit,reason",
    [
        ("import time; time.sleep(10)", 0.05, 1000, "timeout"),
        ("raise SystemExit(4)", 5, 1000, "nonzero_exit"),
        ("import sys; sys.stderr.write('x'*100000)", 5, 100, "output_limit"),
    ],
)
def test_subprocess_limits(code, timeout, limit, reason):
    with pytest.raises(ToolError, match=reason):
        run_bounded([sys.executable, "-c", code], timeout, max_output=limit)


def test_missing_tool_and_config(monkeypatch):
    monkeypatch.setenv("PATH", "")
    with pytest.raises(ValueError, match="not on PATH"):
        Runner(Config())
    for values in ({"unknown": 1}, {"max_candidates": 0}, {"timeout_seconds": True}):
        with pytest.raises(ValueError):
            validate_config(values)


def test_failed_debug_query_retains_only_safe_reason_and_actual_output_count():
    message = "private/root: Data is in new DWARF format we don't understand"
    with pytest.raises(ToolError) as raised:
        run_bounded(
            [
                sys.executable,
                "-c",
                f"import sys; sys.stderr.write({message!r}); sys.exit(1)",
            ],
            5,
        )
    assert raised.value.code == "unsupported_debug_format"
    assert raised.value.output_bytes == len(message)
    assert "private" not in str(raised.value)


def test_compileunit_paths_are_portable_and_keep_distinct_sources():
    from build_anatomy.analyzers.bloaty import Row, portable_compileunits

    paths = ["/private/project/a.cc", "../a.cc", "/sdk/one/a.cc", "/sdk/two/a.cc"]
    rows = portable_compileunits(
        [Row(p, 10, 5, "compileunit") for p in paths],
        {"source": "/private/project", "build": "/private/project/build"},
    )
    assert len(rows) == 4
    assert next(r for r in rows if r.label == "source/a.cc").file_bytes == 10
    assert all(
        not r.label.startswith("/")
        and "private" not in r.label
        and "sdk" not in r.label
        for r in rows
    )
    assert sum(r.file_bytes for r in rows) == 40


@pytest.mark.parametrize("debug", [False, True, "unsupported"])
def test_source_attribution_enriches_without_replacing_sections(debug):
    from build_anatomy.analyzers.bloaty import COMPILEUNIT_KEY, SECTION_KEY, SYMBOL_KEY
    from build_anatomy.analyzers.evidence import validate_extensions
    from tests.test_bloaty_capture import FakeRunner

    class DetailRunner(FakeRunner):
        def run(self, args):
            self.paths.append(args)
            source = args[1]
            if source == "sections":
                return "sections,filesize,vmsize\n.text,40,40\n" + (
                    ".debug_info,60,0\n" if debug else ".rodata,60,60\n"
                )
            assert args[args.index("-s") + 1] == "vm"
            if source == "symbols":
                return "symbols,filesize,vmsize\nfunction,40,40\n[Others],60,0\n"
            if debug == "unsupported":
                raise ToolError("unsupported_debug_format")
            return "compileunits,filesize,vmsize\n/private/project/main.cc,100,40\n"

    runner = DetailRunner(symbols=20)
    runner.debug_roots = {"source": "/private/project"}
    result = runner.analyze(
        Path("unused"), 100, "1" * 64, {"class": 64, "machine": 183}
    )
    validate_extensions(result)
    assert (
        result[SECTION_KEY]["data"]["status"]
        == result[SYMBOL_KEY]["data"]["status"]
        == "ok"
    )
    units = result[COMPILEUNIT_KEY]["data"]
    if debug is True:
        assert units["rows"][0]["label"] == "source/main.cc"
    else:
        assert units["status"] == "unavailable"
        assert units["reason"] == (
            "unsupported_debug_format" if debug else "no_debug_info"
        )
    assert len(runner.paths) == (3 if debug else 2)


def test_successful_query_counts_discarded_stderr_too():
    text, size = run_bounded(
        [
            sys.executable,
            "-c",
            "import sys; sys.stdout.write('data'); sys.stderr.write('warning')",
        ],
        5,
    )
    assert text == "data" and size == len("datawarning")
