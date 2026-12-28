"""Capability-driven sites keep Python URLs while making native builds useful."""

import re
import json
import zipfile

import pytest

from build_anatomy.report import BuildReport
from build_anatomy.site_generator import generate_site
from tests.test_native_targets import fixture


def report_fixture(tmp_path, profile="meson", wheel=None):
    metadata, ninja, measured = fixture(tmp_path)
    metadata.targets[-1].installed = True
    metadata.targets[1].name = "same <script>|[x]"
    metadata.build_system = "meson"
    return BuildReport.from_analysis(
        dict(slowest_targets=measured),
        ninja,
        tmp_path,
        metadata=metadata,
        profile=profile,
        wheel_path=wheel,
    )


@pytest.mark.parametrize(
    "profile,wheel", [("meson", False), ("meson-python", False), ("meson-python", True)]
)
def test_site_capabilities_links_and_settings(tmp_path, profile, wheel):
    artifact = None
    if wheel:
        artifact = tmp_path / "example.whl"
        with zipfile.ZipFile(artifact, "w") as archive:
            archive.writestr("example/__init__.py", "")
    report = report_fixture(tmp_path, profile, artifact)
    site = generate_site(report, tmp_path / "report")
    assert (site / "build_targets.html").is_file()
    assert (site / "extension_modules.html").is_file() == (profile == "meson-python")
    assert (site / "package_size.html").is_file() == wheel
    for page in [
        site / "index.html",
        site / "build_targets.html",
        *site.glob("targets/*.html"),
    ]:
        content = page.read_text()
        assert "same <script>" not in content
        for link in re.findall(r'href="([^"#]+\.html)(?:#[^"]*)?"', content):
            if "://" not in link:
                assert (page.parent / link).exists(), (page, link)
    targets = json.loads((site / "native-targets.json").read_text())["targets"]
    assert len({t["filename"] for t in targets}) == 3
    assert len(list(site.glob("targets/*.settings.json"))) == 3
    diagnostics = (site / "diagnostics.html").read_text()
    assert ('id="unexpected-installed-files"' in diagnostics) == wheel
    if profile == "meson-python":
        assert (site / "extensions/plugin.html").exists()


def test_regeneration_removes_disabled_pages_and_exports(tmp_path):
    report = report_fixture(tmp_path, "meson-python")
    root = tmp_path / "report"
    generate_site(report, root)
    assert (root / "site/extensions/plugin.html").exists()
    report.extension_modules = []
    report.profile = "meson"
    generate_site(report, root)
    assert not (root / "site/extensions").exists()
    assert not (root / "site/extension_modules.html").exists()
    assert "extension_modules.html" not in (root / "site/index.html").read_text()


def test_bare_ninja_profile_has_no_python_sections(tmp_path):
    from build_anatomy.pipeline import (
        BuildInputs,
        read_inputs,
        analyze,
        comparison_values,
    )

    (tmp_path / "build.ninja").write_text("build plugin.so: link file.o\n")
    report = analyze(read_inputs(BuildInputs(tmp_path)))
    assert report.profile == "ninja"
    assert comparison_values(report)["wheel_size_bytes"] is None
    site = generate_site(report, tmp_path / "report")
    assert not (site / "build_targets.html").exists()
    assert not (site / "extension_modules.html").exists()
