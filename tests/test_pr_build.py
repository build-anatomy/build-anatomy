"""One tiny PR, using the real manylinux build/report controller end to end.

Only GitHub metadata and the Git remote location are substituted. All checkouts,
merges, containers, wheel builds/repair, resource capture, ELF analysis and report
rendering use production code. No live upstream PR needs to stay open, and these
reports are never eligible for publication.
"""

import json
from pathlib import Path
import platform
import shutil
import zipfile

import pytest

from build_anatomy.ci import pr
from build_anatomy.ci.comparison_model import make_model


def test_small_pr_comparison(tmp_path, monkeypatch, request):
    if not request.config.getoption("--run-pr-build"):
        pytest.skip("Run pixi run -e bloaty pr-build-smoke (requires Docker)")
    assert shutil.which("docker"), "The PR build smoke test requires Docker"
    assert shutil.which("bloaty"), "Run this test in the bloaty environment"
    root = tmp_path / "upstream"
    shutil.copytree(Path(__file__).parent / "fixtures/pr-meson", root)
    for key in ("AUTHOR", "COMMITTER"):
        monkeypatch.setenv(f"GIT_{key}_NAME", "Test")
        monkeypatch.setenv(f"GIT_{key}_EMAIL", "test@example.invalid")

    def git(*args):
        return pr.git(*args, cwd=root)

    git("init", "-q", "-b", "main")
    git("add", ".")
    git("commit", "-qm", "initial")
    old_base = git("rev-parse", "HEAD")
    git("checkout", "-qb", "topic")
    (root / "value.h").write_text("#define ANSWER 2\n")
    git("add", ".")
    git("commit", "-qm", "change the fixture value")
    head = git("rev-parse", "HEAD")
    git("update-ref", "refs/pull/1/head", head)
    git("checkout", "-q", "main")
    (root / "upstream.txt").write_text("intermediate target tip\n")
    git("add", ".")
    git("commit", "-qm", "advance main before generating the merge")
    merge_base = git("rev-parse", "HEAD")
    git("merge", "--no-ff", "-qm", "stale GitHub merge", "topic")
    git("update-ref", "refs/pull/1/merge", "HEAD")
    git("reset", "--hard", merge_base)
    (root / "upstream.txt").write_text("new target branch commit\n")
    git("add", ".")
    git("commit", "-qm", "advance main after the merge ref was generated")
    tip = git("rev-parse", "HEAD")
    payload = dict(
        state="open",
        mergeable=True,
        title="Change the fixture value",
        head={"sha": head},
        base=dict(sha=old_base, ref="main", repo={"private": False}),
    )
    monkeypatch.setattr(pr.GitHub, "repo_get", lambda *_: payload)
    real_git = pr.git

    def local_remote(*args, cwd):
        if args[:3] == ("remote", "add", "origin"):
            args = (*args[:3], str(root))
        return real_git(*args, cwd=cwd)

    monkeypatch.setattr(pr, "git", local_remote)
    output = tmp_path / "comparison"
    assert (
        pr.run("fixture/project", 1, platform.machine(), True, output, bloaty=True) == 0
    )
    saved = json.loads((output / "data/comparison.json").read_text())
    metadata, results = saved["metadata"], saved["results"]
    assert metadata["baseline_sha"] == tip != old_base
    assert metadata["head_sha"] == head
    assert metadata["merge_source"] == "local"
    assert pr.commit_parents(metadata["tested_merge_sha"], output / "resolution") == [
        tip,
        head,
    ]
    assert {r["new_path"] for r in metadata["changed_files"]} == {"value.h"}
    for side, answer in (("base", 1), ("head", 2)):
        result = results[side]
        assert result["status"] == "success" and result["wheel_repaired"]
        assert result["flags"]["optimization"] == "3"
        assert result["flags"]["debug"] is False
        assert result["metrics"]["extensions"]
        assert result["metrics"]["cpu_s"] > 0
        assert result["metrics"]["peak_process_rss_bytes"] > 0
        assert result["wheel_observation"] and result.get("wheel_evidence")
        assert not result.get("wheel_note"), result.get("wheel_note")
        (wheel,) = (output / f"data/{side}/wheels").glob("*.whl")
        assert "manylinux" in wheel.name
        with zipfile.ZipFile(wheel) as archive:
            # This installed header distinguishes the actual revisions without
            # depending on binary byte layout, timings or symbol-size changes.
            assert (
                archive.read("pr_fixture/value.h").decode()
                == f"#define ANSWER {answer}\n"
            )
        assert (output / f"site/{side}/index.html").is_file()
        assert not (output / f"source-{side}").exists()
        assert not (output / f"work-{side}").exists()
    model = make_model(metadata, results)
    assert model["paired"] and model["wheel_comparable"]
    assert any(
        r["affected"] and r["kind"] == "Extension" and r["rss"]["delta"] is not None
        for r in model["rows"]
    )
    for name in (
        "index.html",
        "wheel-comparison.html",
        "wheel-elf.html",
        "impact.json",
    ):
        assert (output / "site" / name).is_file(), name
