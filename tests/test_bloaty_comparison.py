"""Section differences retain wheel matching and unknown coverage semantics."""

from copy import deepcopy
import json
import zipfile

from click.testing import CliRunner
import pytest

from build_anatomy.analyzers.bloaty import Config, SECTION_KEY
from build_anatomy.analyzers.comparison import encode_delta, validate_delta
from build_anatomy.analyzers.evidence import make_wheel_evidence
from build_anatomy.wheel_cli import wheel
from build_anatomy.wheel_snapshot import load_wheel
from tests.test_bloaty_capture import FakeRunner, elf_bytes
from tests.test_bloaty_evidence import extension
from tests.test_wheel_standalone import make_wheel


def observations(tmp_path, compression=zipfile.ZIP_DEFLATED):
    paths = [
        make_wheel(
            tmp_path / name,
            {"pkg/core.so": b"a" * 100, library: b"b" * 10},
            compression=method,
        )
        for name, library, method in (
            ("old.whl", "pkg.libs/a-hash1.so", zipfile.ZIP_STORED),
            ("new.whl", "pkg.libs/a-hash2.so", compression),
        )
    ]
    wheels = [load_wheel(p) for p in paths]
    sides = [
        make_wheel_evidence(
            w,
            [
                dict(
                    path=m.path,
                    file_bytes=m.uncompressed_bytes,
                    extensions=extension(m.uncompressed_bytes),
                )
                for m in w.members
            ],
            Config(),
            0,
        )
        for w in wheels
    ]
    return wheels, sides


def test_self_reversal_new_sections_compression_and_renames(tmp_path):
    wheels, sides = observations(tmp_path)
    unchanged = encode_delta(*wheels, *sides)["analysis"]
    assert unchanged["wheel_download_delta"] < 0
    assert all(r["file_bytes"] == 0 for r in unchanged["sections"])
    assert {p["status"] for p in unchanged["pairs"]} == {
        "comparable",
        "added",
        "removed",
    }
    core = next(m for m in sides[1]["members"] if m["path"] == "pkg/core.so")
    rows = core["extensions"][SECTION_KEY]["data"]["rows"]
    rows[0]["file_bytes"] -= 10
    rows.append(dict(label=".debug_info", file_bytes=10, vm_bytes=0, kind="section"))
    forward = encode_delta(*wheels, *sides)
    reverse = encode_delta(*reversed(wheels), *reversed(sides))
    assert {r["label"]: r["file_bytes"] for r in forward["analysis"]["sections"]} == {
        r["label"]: -r["file_bytes"] for r in reverse["analysis"]["sections"]
    }
    assert all(
        r["file_bytes"] == r["vm_bytes"] == 0
        for r in encode_delta(wheels[0], wheels[0], sides[0], sides[0])["analysis"][
            "sections"
        ]
    )
    mutated = deepcopy(forward)
    mutated["analysis"]["sections"][0]["file_bytes"] += 1
    with pytest.raises(ValueError, match="contradicts"):
        validate_delta(mutated)


def test_missing_incompatible_and_different_policies(tmp_path):
    wheels, sides = observations(tmp_path)
    assert not encode_delta(*wheels, sides[0], None)["analysis"]["sections"]
    for member in sides[1]["members"]:
        member["extensions"][SECTION_KEY]["data"]["tool"]["version"] = "2.0"
    result = encode_delta(*wheels, *sides)["analysis"]
    assert result["comparable_pairs"] == 0 and result["warnings"]
    sides[1]["policy"]["limits"]["max_candidates"] = 1
    assert not encode_delta(*wheels, *sides)["analysis"]["aggregate_available"]


def test_cli_live_and_replay_identical(tmp_path, monkeypatch):
    monkeypatch.setattr("build_anatomy.analyzers.options.Runner", FakeRunner)
    paths = [
        make_wheel(tmp_path / name, {"pkg/core.so": elf_bytes()})
        for name in ("old.whl", "new.whl")
    ]
    snapshots, evidence = [], []
    cli = CliRunner()
    for i, path in enumerate(paths):
        snapshot, sidecar = tmp_path / f"{i}.json", tmp_path / f"{i}.elf.json"
        result = cli.invoke(
            wheel,
            [
                "inspect",
                str(path),
                "--bloaty",
                "--json",
                str(snapshot),
                "--bloaty-out",
                str(sidecar),
            ],
        )
        assert result.exit_code == 0, result.output
        snapshots.append(snapshot)
        evidence.append(sidecar)
    live, replay = tmp_path / "live.json", tmp_path / "replay.json"
    html = tmp_path / "comparison.html"
    result = cli.invoke(
        wheel,
        [
            "compare",
            *map(str, paths),
            "--bloaty",
            "--bloaty-out",
            str(live),
            "--html",
            str(html),
        ],
    )
    assert result.exit_code == 0, result.output
    from build_anatomy.wheel_report import render_wheel_report

    assert html.read_text() == render_wheel_report(*(load_wheel(p) for p in paths))
    for path in paths:
        path.unlink()
    monkeypatch.setenv("PATH", "")
    result = cli.invoke(
        wheel,
        [
            "compare",
            *map(str, snapshots),
            "--baseline-bloaty",
            str(evidence[0]),
            "--candidate-bloaty",
            str(evidence[1]),
            "--bloaty-out",
            str(replay),
            "--json",
            "-",
        ],
    )
    assert result.exit_code == 0, result.output
    assert live.read_bytes() == replay.read_bytes()
    assert json.loads(result.stdout)["kind"] == "build-anatomy.wheel-comparison"
