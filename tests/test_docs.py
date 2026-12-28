"""Exercise the manual's commands and mounted links without upstream builds."""

from pathlib import Path
import shutil
import subprocess
import sys

import pytest

from tools.check_docs import check_links
from tools.docs import ROOT, build, install


@pytest.mark.parametrize("mount", ["/build-anatomy/", "/"])
def test_manual_build_and_mount(tmp_path, mount):
    site = build(tmp_path / "manual", "https://example.test" + mount)
    # Unlisted development notes must not leak into public documentation.
    assert not (site / "history-experiment").exists()
    assert not (site / "ci-operations").exists()
    assembled = tmp_path / "assembled"
    shutil.copytree(site, assembled / "docs")
    for path in (
        "index.html",
        "scipy/dev/index.html",
        "native/ninja/release/index.html",
    ):
        target = assembled / path
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(
            '<a href="'
            + ("docs/" if path == "index.html" else "../../../")
            + '">Home</a>'
        )
    check_links(
        assembled,
        base="https://example.test" + mount,
        pages=list((assembled / "docs").rglob("*.html")),
    )


def test_quickstart_survives_build_cleanup(tmp_path):
    directory = tmp_path / "example-build"
    shutil.copytree(ROOT / "docs/assets/example", directory)
    subprocess.run(["ninja", "-f", "build.ninja"], cwd=directory, check=True)
    cli = [sys.executable, "-m", "build_anatomy.cli"]

    def run(*args):
        return subprocess.run(
            cli + list(args), cwd=tmp_path, check=True, capture_output=True, text=True
        )

    run("analyze", "example-build/.ninja_log")
    run("report", "example-build", "-o", "example-report", "--no-graph")
    run("save", "--build-dir", "example-build", "--output", "example-run")
    shutil.rmtree(directory)
    run("validate", "example-run")
    run("report", "--run", "example-run", "-o", "example-replay", "--no-graph")
    assert (tmp_path / "example-replay/site/index.html").is_file()
    from build_anatomy.pipeline import read_run

    snapshot = read_run(tmp_path / "example-run")
    assert len(snapshot.run.actions) == 3


def test_ci_report_step_uses_existing_build(tmp_path):
    import yaml

    directory = tmp_path / "build"
    shutil.copytree(ROOT / "docs/assets/example", directory)
    subprocess.run(["ninja"], cwd=directory, check=True)
    before = (directory / ".ninja_log").read_bytes()
    workflow = yaml.safe_load((ROOT / "docs/assets/report-workflow.yml").read_text())
    step = next(
        s
        for s in workflow["jobs"]["build"]["steps"]
        if s.get("name") == "Report existing build"
    )
    subprocess.run(step["run"], shell=True, cwd=tmp_path, check=True)
    assert (tmp_path / "build-report/site/index.html").is_file()
    assert (directory / ".ninja_log").read_bytes() == before


def test_cli_reference_includes_current_commands():
    from tools.docs import cli_help
    from build_anatomy.cli import main

    help_text = cli_help()
    for name in main.commands:
        assert f"## {name}\n" in help_text
        assert f"build-anatomy {name}" in help_text


def test_install_keeps_catalog_and_rejects_collisions(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    site, manual = Path("site"), Path("manual")
    site.mkdir()
    manual.mkdir()
    original = '<h1>Catalog</h1><a href="docs/">Documentation</a>'
    (site / "index.html").write_text(original)
    (manual / "index.html").write_text('<a href="../index.html">Catalog</a>')
    install(site, manual, "https://example.test/project/")
    assert (site / "index.html").read_text() == original
    assert (site / "docs/index.html").is_file()
    with pytest.raises(ValueError, match="namespace"):
        install(site, manual, "https://example.test/project/")


def test_install_rejects_symlinks(tmp_path):
    site, manual = tmp_path / "site", tmp_path / "manual"
    site.mkdir()
    manual.mkdir()
    for path in (site, manual):
        (path / "index.html").write_text("<h1>Entry point</h1>")
    (manual / "unexpected").symlink_to(tmp_path)
    with pytest.raises(ValueError, match="symlink"):
        install(site, manual, "https://example.test/")
    assert not (site / "docs").exists()


def test_link_checker_rejects_broken_assets_and_fragments(tmp_path):
    page = tmp_path / "index.html"
    page.write_text('<a href="next/#missing">Next</a><img src="missing.svg">')
    (tmp_path / "next").mkdir()
    (tmp_path / "next/index.html").write_text('<h1 id="present">Next</h1>')
    with pytest.raises(ValueError) as error:
        check_links(tmp_path, base="https://example.test/prefix/")
    assert "missing fragment" in str(error.value)
    assert "missing file" in str(error.value)


def test_optional_examples_do_not_mask_missing_manual_pages(tmp_path):
    (tmp_path / "index.html").write_text('<a href="project/">Example</a>')
    assert check_links(
        tmp_path,
        base="https://example.test/",
        optional=["https://example.test/project/"],
    )
    (tmp_path / "index.html").write_text('<a href="docs/missing/">Guide</a>')
    with pytest.raises(ValueError, match="missing file"):
        check_links(
            tmp_path,
            base="https://example.test/",
            optional=["https://example.test/project/"],
        )
