"""Bounded extraction and CLI behavior; normal tests need no external analyzer."""

import json
from pathlib import Path
import struct
import time
import zipfile

from click.testing import CliRunner
import pytest

from build_anatomy.analyzers.bloaty import Config, Runner, SECTION_KEY
from build_anatomy.analyzers.capture import capture_wheel
from build_anatomy.wheel_cli import wheel
from build_anatomy.wheel_snapshot import load_wheel


def elf_bytes():
    value = bytearray(80)
    value[:7] = b"\x7fELF\x02\x01\x01"
    struct.pack_into("<HH", value, 16, 3, 183)
    return bytes(value)


class FakeRunner(Runner):
    def __init__(self, config=Config(), symbols=0):
        self.config, self.symbols = config, symbols
        self.debug_roots = None
        self.deadline = time.monotonic() + 300
        self.expanded_bytes = self.candidates = 0
        self.cache = {}
        self.tool = dict(name="bloaty", version="1.1", sha256="a" * 64)
        self.paths = []

    def run(self, args):
        path = Path(args[-1])
        self.paths.append(path)
        return f"sections,vmsize,filesize\n.text,80,{path.stat().st_size}\n"


def make_wheel(path, members):
    with zipfile.ZipFile(path, "w") as archive:
        for name, content in members.items():
            archive.writestr(name, content)
    return path


def test_selection_limits_cleanup_and_digest_binding(tmp_path):
    path = make_wheel(
        tmp_path / "sample.whl",
        {
            "pkg/a/one.so": elf_bytes(),
            "pkg/b/one.so": elf_bytes(),
            "pkg/tests/large.so": elf_bytes() + b"xx",
            "pkg.libs/libfoo.so.1": elf_bytes(),
            "pkg/decoy.so": b"not ELF",
            "pkg/data.bin": elf_bytes(),
            "pkg/something.dll": elf_bytes(),
            "pkg/object.o": elf_bytes(),
        },
    )
    observed = load_wheel(path)
    runner = FakeRunner()
    document = capture_wheel(path, observed, runner)
    assert document["coverage"]["candidate_files"] == 5
    assert document["coverage"]["analyzed_files"] == 4
    assert len(runner.paths) == 2  # identical contents share the invocation cache
    assert all(not path.exists() and not path.parent.exists() for path in runner.paths)
    limited = capture_wheel(path, observed, FakeRunner(Config(max_binary_bytes=81)))
    assert limited["coverage"]["skipped_files"] == 2
    assert limited["coverage"]["analyzed_files"] == 3
    path.write_bytes(b"replaced")
    with pytest.raises(ValueError, match="changed"):
        capture_wheel(path, observed, FakeRunner())


def test_plain_cli_never_opens_member_or_resolves_tool(tmp_path, monkeypatch):
    path = make_wheel(tmp_path / "sample.whl", {"module.so": elf_bytes()})

    def forbidden(*args, **kwargs):
        pytest.fail("ordinary inventory invoked optional collection")

    monkeypatch.setattr(zipfile.ZipFile, "open", forbidden)
    monkeypatch.setattr("build_anatomy.analyzers.bloaty.shutil.which", forbidden)
    result = CliRunner().invoke(wheel, ["inspect", str(path), "--json", "-"])
    assert result.exit_code == 0, result.output
    assert json.loads(result.stdout)["kind"] == "build-anatomy.wheel-snapshot"


def test_capture_cli_replay_and_output_protection(tmp_path, monkeypatch):
    path = make_wheel(tmp_path / "sample.whl", {"pkg/module.so": elf_bytes()})
    monkeypatch.setattr("build_anatomy.analyzers.options.Runner", FakeRunner)
    snapshot, evidence, html = (
        tmp_path / name for name in ("wheel.json", "elf.json", "live.html")
    )
    args = [
        "inspect",
        str(path),
        "--bloaty",
        "--json",
        str(snapshot),
        "--bloaty-out",
        str(evidence),
        "--html",
        str(html),
    ]
    result = CliRunner().invoke(wheel, args)
    assert result.exit_code == 0, result.output
    assert "1/1 binaries" in result.output
    from build_anatomy.wheel_report import render_wheel_report

    assert html.read_text() == render_wheel_report(load_wheel(path))
    path.unlink()
    monkeypatch.setattr("build_anatomy.analyzers.bloaty.shutil.which", lambda _: None)
    replay = tmp_path / "replay.html"
    result = CliRunner().invoke(
        wheel,
        ["inspect", str(snapshot), "--bloaty-in", str(evidence), "--html", str(replay)],
    )
    assert result.exit_code == 0, result.output
    assert replay.read_bytes() == html.read_bytes()
    result = CliRunner().invoke(wheel, ["inspect", str(snapshot), "--bloaty"])
    assert result.exit_code != 0 and "original wheel" in result.output
    result = CliRunner().invoke(
        wheel,
        [
            "inspect",
            str(snapshot),
            "--bloaty-in",
            str(evidence),
            "--bloaty-out",
            str(snapshot),
        ],
    )
    assert result.exit_code != 0 and "overwrite" in result.output


def test_every_failure_preserves_outputs_and_empty_is_success(tmp_path, monkeypatch):
    class Broken(FakeRunner):
        def run(self, args):
            return "malformed"

    monkeypatch.setattr("build_anatomy.analyzers.options.Runner", Broken)
    path = make_wheel(tmp_path / "sample.whl", {"module.so": elf_bytes()})
    target = tmp_path / "output.json"
    result = CliRunner().invoke(
        wheel, ["inspect", str(path), "--bloaty", "--json", str(target)]
    )
    assert result.exit_code != 0 and target.is_file()
    pure = make_wheel(tmp_path / "pure.whl", {"pkg/__init__.py": b""})
    result = CliRunner().invoke(
        wheel, ["inspect", str(pure), "--bloaty", "--json", "-"]
    )
    assert result.exit_code == 0, result.output
    assert json.loads(result.stdout)["filename"] == "pure.whl"
    assert "0/0 binaries" in result.stderr


def test_crc_failure_and_links_are_not_analyzed(tmp_path):
    path = tmp_path / "bad.whl"
    link = zipfile.ZipInfo("link.so")
    link.external_attr = 0o120777 << 16
    with zipfile.ZipFile(path, "w") as archive:
        archive.writestr("bad.so", elf_bytes())
        archive.writestr(link, b"somewhere")
    content = path.read_bytes().replace(elf_bytes(), elf_bytes()[:-1] + b"!")
    path.write_bytes(content)
    document = capture_wheel(path, load_wheel(path), FakeRunner())
    assert document["coverage"]["failed_files"] == 2
    reasons = {
        m["extensions"][SECTION_KEY]["data"]["reason"] for m in document["members"]
    }
    assert reasons == {"non_regular_member", "read_error"}


def test_symbols_can_fail_without_losing_sections(tmp_path):
    from build_anatomy.analyzers.bloaty import SYMBOL_KEY, ToolError

    class Partial(FakeRunner):
        def run(self, args):
            if args[1] == "symbols":
                raise ToolError("nonzero_exit")
            return super().run(args)

    path = make_wheel(tmp_path / "sample.whl", {"module.so": elf_bytes()})
    doc = capture_wheel(path, load_wheel(path), Partial(symbols=20))
    assert doc["coverage"]["analyzed_files"] == 1
    result = doc["members"][0]["extensions"]
    assert result[SECTION_KEY]["data"]["status"] == "ok"
    assert result[SYMBOL_KEY]["data"]["status"] == "failed"


def test_cumulative_candidate_and_time_budgets(tmp_path):
    path = make_wheel(
        tmp_path / "sample.whl", {"a.so": elf_bytes(), "b.so": elf_bytes()}
    )
    for config, reason in (
        (Config(max_candidates=1), "candidate_limit"),
        (Config(max_total_bytes=80), "total_size_limit"),
    ):
        doc = capture_wheel(path, load_wheel(path), FakeRunner(config))
        assert doc["coverage"]["analyzed_files"] == 1
        assert doc["members"][1]["extensions"][SECTION_KEY]["data"]["reason"] == reason
    runner = FakeRunner()
    runner.deadline = 0
    doc = capture_wheel(path, load_wheel(path), runner)
    assert doc["coverage"]["skipped_files"] == 2
    assert not runner.paths


def test_executable_script_candidates(tmp_path):
    path = tmp_path / "scripts.whl"
    with zipfile.ZipFile(path, "w") as archive:
        for name, mode, content in (
            ("pkg-1.data/scripts/tool", 0o100755, elf_bytes()),
            ("pkg-1.data/scripts/python-tool", 0o100755, b"#!/usr/bin/python"),
            ("pkg-1.data/scripts/data", 0o100644, elf_bytes()),
            ("pkg/extensionless", 0o100755, elf_bytes()),
        ):
            info = zipfile.ZipInfo(name)
            info.external_attr = mode << 16
            archive.writestr(info, content)
    doc = capture_wheel(path, load_wheel(path), FakeRunner())
    assert doc["coverage"]["candidate_files"] == 2
    assert doc["coverage"]["analyzed_files"] == 1
    assert doc["coverage"]["skipped_files"] == 1
