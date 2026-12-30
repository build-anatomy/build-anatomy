"""Final wheel comparison replays without original binaries or Bloaty."""

from copy import deepcopy
import zipfile

from build_anatomy.ci.wheel_comparison import retain, render_wheels, select_wheel
from build_anatomy.ci.compare import write_comparison
from build_anatomy.ci.comparison_model import make_model
from build_anatomy.wheel_snapshot import encode_snapshot
from tests.pr_comparison_fixture import comparison_fixture
from tests.test_wheel_standalone import make_wheel


def observations(tmp_path):
    from build_anatomy.wheel_snapshot import load_wheel
    from build_anatomy.analyzers.evidence import make_wheel_evidence
    from build_anatomy.analyzers.bloaty import Config
    from tests.test_bloaty_evidence import extension

    wheels, evidence = [], []
    for version, size in ((1, 100), (2, 200)):
        wheel = load_wheel(
            make_wheel(
                tmp_path / f"pkg-{version}-py3-none-any.whl",
                {"pkg/core.so": b"a" * size},
            )
        )
        wheels.append(wheel)
        evidence.append(
            make_wheel_evidence(
                wheel,
                [dict(path="pkg/core.so", file_bytes=size, extensions=extension(size))],
                Config(),
                0,
            )
        )
    return wheels, evidence


def test_replay_sections_and_offline_links_after_cleanup(tmp_path, monkeypatch):
    wheels, evidence = observations(tmp_path)
    metadata, results = comparison_fixture()
    for side, wheel, elf in zip(("base", "head"), wheels, evidence):
        results[side]["wheel_observation"] = encode_snapshot(wheel)
        results[side]["wheel_evidence"] = elf
        results[side]["metrics"]["wheel_size_bytes"] = wheel.archive_bytes
    for path in tmp_path.glob("*.whl"):
        path.unlink()
    monkeypatch.setenv("PATH", "")
    output = tmp_path / "site"
    write_comparison(output, metadata, results)
    html = (output / "index.html").read_text()
    assert "What grew?" in html and "code sections" in html
    assert (output / "wheel-comparison.html").is_file()
    assert (output / "wheel-elf.html").is_file()
    assert ".text" in (output / "wheel-elf.html").read_text()
    assert "ZIP compression" in html
    # The full page is self-contained; the top page's local assets/JSON and
    # linked details are all present in the assembled artifact.
    from html.parser import HTMLParser

    class Links(HTMLParser):
        def handle_starttag(self, tag, attrs):
            for key, value in attrs:
                if (
                    key in {"href", "src"}
                    and value
                    and not value.startswith(("http", "#"))
                ):
                    assert (output / value).is_file(), value

    Links().feed(html)


def test_missing_invalid_or_different_stages_do_not_block_inventory(tmp_path):
    wheels, evidence = observations(tmp_path)
    metadata, results = comparison_fixture()
    for side, wheel in zip(("base", "head"), wheels):
        results[side]["wheel_observation"] = encode_snapshot(wheel)
        results[side]["metrics"]["wheel_size_bytes"] = wheel.archive_bytes
    html = render_wheels(tmp_path, results, comparable=True)
    assert "wheel-comparison.html" in html and "evidence is unavailable" in html
    results["base"]["wheel_evidence"] = evidence[0]
    results["head"]["wheel_evidence"] = {"invalid": True}
    html = render_wheels(tmp_path, results, comparable=True)
    assert "Invalid optional" in html and "What grew?" not in html
    results["base"]["wheel_repaired"] = False
    assert not make_model(metadata, results)["wheel_comparable"]
    assert "suppress package deltas" in render_wheels(
        tmp_path, results, comparable=False
    )


def test_compression_only_does_not_claim_section_growth(tmp_path):
    from build_anatomy.wheel_snapshot import load_wheel
    from build_anatomy.analyzers.evidence import make_wheel_evidence
    from build_anatomy.analyzers.bloaty import Config
    from tests.test_bloaty_evidence import extension

    results = {}
    for side, compression in (
        ("base", zipfile.ZIP_STORED),
        ("head", zipfile.ZIP_DEFLATED),
    ):
        directory = tmp_path / side
        directory.mkdir()
        wheel = load_wheel(
            make_wheel(
                directory / "pkg-1-py3-none-any.whl",
                {"pkg/a.so": b"a" * 200},
                compression=compression,
            )
        )
        elf = make_wheel_evidence(
            wheel,
            [dict(path="pkg/a.so", file_bytes=200, extensions=extension(200))],
            Config(),
            0,
        )
        results[side] = dict(
            wheel_observation=encode_snapshot(wheel),
            wheel_evidence=elf,
            metrics=dict(wheel_size_bytes=wheel.archive_bytes),
        )
    html = render_wheels(tmp_path, results, comparable=True)
    assert "What grew?" not in html and "wheel-comparison.html" in html


def test_capture_missing_tool_ambiguous_wheel_and_size_mismatch(tmp_path, monkeypatch):
    directory = tmp_path / "wheels"
    directory.mkdir()
    path = make_wheel(directory / "pkg-1-py3-none-any.whl", {"pkg/a.so": b"library"})
    assert select_wheel(tmp_path) == path
    result = dict(status="success", metrics=dict(wheel_size_bytes=path.stat().st_size))

    def missing(*args, **kwargs):
        raise ValueError("missing tool")

    monkeypatch.setattr("build_anatomy.analyzers.options.Request.runner", missing)
    retain(path, result, bloaty=True)
    assert result["status"] == "success" and result["wheel_observation"]
    assert "Optional ELF" in result["wheel_note"]
    bad = deepcopy(result)
    bad.pop("wheel_observation")
    bad["metrics"]["wheel_size_bytes"] += 1
    retain(path, bad)
    assert "wheel_observation" not in bad and "verified" in bad["wheel_note"]
    make_wheel(directory / "pkg-2-py3-none-any.whl", {"pkg/a.so": b"library"})
    assert select_wheel(tmp_path) is None


def test_capture_once_and_added_removed_members(tmp_path, monkeypatch):
    from build_anatomy.analyzers.evidence import make_wheel_evidence
    from build_anatomy.analyzers.bloaty import Config
    from tests.test_bloaty_evidence import extension

    calls = []

    def capture(path, wheel, runner):
        calls.append(path)
        return make_wheel_evidence(
            wheel,
            [
                dict(
                    path=m.path,
                    file_bytes=m.uncompressed_bytes,
                    extensions=extension(m.uncompressed_bytes),
                )
                for m in wheel.members
            ],
            Config(),
            0,
        )

    monkeypatch.setattr(
        "build_anatomy.analyzers.options.Request.runner", lambda *a: object()
    )
    monkeypatch.setattr("build_anatomy.analyzers.capture.capture_wheel", capture)
    results = {}
    for side, version, name in (("base", 1, "old.so"), ("head", 2, "new.so")):
        path = make_wheel(
            tmp_path / f"pkg-{version}-py3-none-any.whl", {f"pkg/{name}": b"library"}
        )
        result = dict(
            status="success", metrics=dict(wheel_size_bytes=path.stat().st_size)
        )
        retain(path, result, bloaty=True)
        results[side] = result
        path.unlink()
    assert len(calls) == 2
    html = render_wheels(tmp_path, results, comparable=True)
    assert "old.so" in html and "new.so" in html
    assert "What grew?" not in html
    assert "0 comparable binary pairs" in html
    assert len(calls) == 2
