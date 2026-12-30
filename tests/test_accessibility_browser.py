"""Representative report states, scanned only by the explicit accessibility task."""

from copy import deepcopy
from types import SimpleNamespace

import pytest

pytest.importorskip("playwright.sync_api")
from playwright.sync_api import expect  # noqa: E402

from tests.accessibility import check  # noqa: E402
from tests.test_wheel_standalone import make_wheel  # noqa: E402
from tests.test_bloaty_evidence import extension  # noqa: E402
from build_anatomy.analyzers.bloaty import SECTION_KEY, SYMBOL_KEY, COMPILEUNIT_KEY  # noqa: E402
from build_anatomy.analyzers.presentation import build_view  # noqa: E402
from build_anatomy.model.artifacts import Artifact  # noqa: E402
from build_anatomy.report import BuildReport  # noqa: E402
from build_anatomy.site_generator import generate_site  # noqa: E402
from build_anatomy.ci.compare import write_comparison  # noqa: E402
from build_anatomy.wheel_report import render_wheel_report  # noqa: E402
from build_anatomy.wheel_snapshot import load_wheel  # noqa: E402


@pytest.fixture
def page(browser):
    page = browser.new_page(viewport={"width": 1440, "height": 1000})
    remote = []

    def route(request):
        url = request.request.url
        if url.startswith(("file:", "http://127.0.0.1:")):
            request.continue_()
        else:
            remote.append(url)
            request.abort()

    page.route("**/*", route)
    yield page
    page.close()
    assert not remote, f"Unexpected network requests: {remote}"


def test_scanner_detects_unnamed_button(page):
    page.set_content(
        '<html lang="en"><head><title>Harness probe</title></head><body><main><h1>Probe</h1><button></button></main></body></html>'
    )
    with pytest.raises(AssertionError, match="button-name"):
        check(page, "synthetic/unnamed-button")


def test_build_pages(page, report_site, report_url, pytestconfig):
    page.goto((report_site / "index.html").as_uri())
    expect(page.locator(".report-card").first).to_be_visible()
    check(page, "build/index", pytestconfig)
    page.goto(report_url + "/timing.html")
    table = page.locator("article table").first
    expect(table).to_have_attribute("data-sortable-ready", "true")
    header = table.get_by_role("columnheader", name="Duration", exact=True)
    header.focus()
    header.press("Enter")
    expect(header).to_be_focused()
    expect(header).to_have_attribute("aria-sort", "ascending")
    header.press("Space")
    expect(header).to_be_focused()
    expect(header).to_have_attribute("aria-sort", "descending")
    check(page, "build/timing-sorted", pytestconfig)
    page.evaluate("window.accessibilityNavigationToken = true")
    page.get_by_role("link", name="Extension modules", exact=True).first.click()
    page.get_by_role("link", name="probe.fast", exact=True).click()
    expect(page.get_by_role("heading", name="probe.fast", exact=True)).to_be_visible()
    assert page.evaluate("window.accessibilityNavigationToken")
    check(page, "build/extension", pytestconfig)


def test_comparison(page, tmp_path, pytestconfig):
    results = {}
    for label, durations in [("base", (10, 20)), ("head", (20, 10))]:
        results[label] = dict(
            sha="a" * 40,
            status="success",
            metrics=dict(
                targets=[
                    dict(name=name, duration=duration, cpu_s=duration)
                    for name, duration in zip(("grow.o", "shrink.o"), durations)
                ]
            ),
        )
    write_comparison(
        tmp_path,
        dict(
            repository="numpy/numpy",
            pr=123,
            architecture="aarch64",
            title="Size and timing changes",
            pr_url="https://github.com/numpy/numpy/pull/123",
            image="manylinux@test",
        ),
        results,
    )
    page.goto((tmp_path / "index.html").as_uri())
    expect(page.locator("article table").first).to_have_attribute(
        "data-sortable-ready", "true"
    )
    text = page.locator("article").inner_text()
    assert "+100.0%" in text and "-50.0%" in text
    check(page, "comparison/changes", pytestconfig)


def test_fft_comparison(page, tmp_path, pytestconfig):
    from tests.pr_comparison_fixture import comparison_fixture

    write_comparison(tmp_path, *comparison_fixture())
    page.goto((tmp_path / "index.html").as_uri())
    expect(page.locator("#pr-targets")).to_have_attribute("data-sortable-ready", "true")
    check(page, "comparison/fft", pytestconfig)
    summary = page.locator("#pr-targets summary").filter(has_text="pyduccfft")
    summary.focus()
    summary.press("Enter")
    check(page, "comparison/expanded", pytestconfig)
    page.set_viewport_size({"width": 320, "height": 900})
    assert page.evaluate("document.documentElement.scrollWidth <= innerWidth")
    check(page, "comparison/narrow", pytestconfig)


def test_pr_wheel_details(page, tmp_path, pytestconfig):
    from tests.pr_comparison_fixture import comparison_fixture
    from tests.test_pr_wheels import observations
    from build_anatomy.wheel_snapshot import encode_snapshot

    wheels, evidence = observations(tmp_path)
    metadata, results = comparison_fixture()
    for side, wheel, elf in zip(("base", "head"), wheels, evidence):
        results[side]["wheel_observation"] = encode_snapshot(wheel)
        results[side]["wheel_evidence"] = elf
        results[side]["metrics"]["wheel_size_bytes"] = wheel.archive_bytes
    destination = tmp_path / "site"
    write_comparison(destination, metadata, results)
    page.goto((destination / "index.html").as_uri())
    page.get_by_text("What grew?", exact=True).click()
    check(page, "comparison/wheel", pytestconfig)
    page.get_by_role("link", name="Detailed ELF section changes").click()
    expect(
        page.get_by_role("heading", name="Wheel ELF section changes", exact=True)
    ).to_be_visible()
    check(page, "comparison/sections", pytestconfig)
    page.get_by_role("link", name="Back to PR comparison").click()
    page.get_by_role("link", name="Explore the full offline wheel comparison").click()
    expect(page.locator("#table-count")).to_contain_text("matching entries")


@pytest.fixture(scope="module")
def wheel_pages(tmp_path_factory):
    root = tmp_path_factory.mktemp("accessible-wheels")
    members = {
        "pkg/sub/a.py": b"a" * 300,
        "pkg/sub/b.py": b"b" * 100,
        "pkg/other.py": b"c",
        "pkg.libs/libdemo.so": b"native" * 100,
        "pkg-1.dist-info/METADATA": b"metadata",
    }
    old = load_wheel(make_wheel(root / "pkg-1-py3-none-any.whl", members))
    new = load_wheel(
        make_wheel(
            root / "pkg-2-py3-none-any.whl",
            {**members, "pkg/sub/a.py": b"a", "pkg/other.py": b"c" * 300},
        )
    )
    for name, other in [("inspect", None), ("compare", new)]:
        (root / f"{name}.html").write_text(render_wheel_report(old, other))
    return root


@pytest.mark.parametrize("palette", ["light", "dark"])
def test_wheels(page, wheel_pages, palette, pytestconfig):
    page.emulate_media(color_scheme=palette)
    page.goto((wheel_pages / "inspect.html").as_uri())
    expect(page.locator("#table-body tr")).to_have_count(5)
    check(page, f"wheel/{palette}/initial", pytestconfig)
    directory = page.get_by_role("button", name="Open directory pkg", exact=True)
    directory.focus()
    directory.press("Enter")
    expect(
        page.get_by_role("navigation", name="Directory breadcrumbs")
    ).to_contain_text("pkg")
    root = page.get_by_role("button", name="Wheel root", exact=True)
    expect(page.locator('#breadcrumbs [aria-current="location"]')).to_be_focused()
    check(page, f"wheel/{palette}/directory", pytestconfig)
    page.keyboard.press("Shift+Tab")
    expect(root).to_be_focused()
    root.press("Enter")
    expect(
        page.get_by_role("button", name="Open directory pkg", exact=True)
    ).to_be_visible()
    page.goto((wheel_pages / "compare.html").as_uri())
    page.get_by_label("View", exact=True).select_option("files")
    search = page.get_by_label("Filter", exact=True)
    search.fill("no-matching-file")
    expect(page.locator("#table-body tr")).to_have_count(0)
    expect(page.get_by_role("status")).to_contain_text("0")
    check(page, f"wheel/{palette}/empty", pytestconfig)
    search.clear()
    expect(page.locator("#table-body tr").first).to_be_visible()


def test_narrow_wheel(page, wheel_pages, pytestconfig):
    page.set_viewport_size({"width": 320, "height": 1000})
    page.goto((wheel_pages / "inspect.html").as_uri())
    expect(page.locator("#table-body tr")).to_have_count(5)
    assert page.evaluate("document.documentElement.scrollWidth <= innerWidth")
    check(page, "wheel/narrow", pytestconfig)


def test_elf(page, tmp_path, pytestconfig):
    evidence = extension(8192)
    for source, key, kind in [
        ("symbols", SYMBOL_KEY, "symbol"),
        ("compileunits", COMPILEUNIT_KEY, "compileunit"),
    ]:
        record = deepcopy(evidence[SECTION_KEY])
        record["data"]["options"].update(source=source, limit=20, sort="vm")
        record["data"]["rows"] = [
            dict(
                label="source/demo.cc" if kind == "compileunit" else "example_function",
                kind=kind,
                file_bytes=8192,
                vm_bytes=8192,
            )
        ]
        evidence[key] = record
    model = build_view(
        SimpleNamespace(
            artifacts=[
                Artifact("one", "pkg/core.so", file_bytes=8192, extensions=evidence)
            ]
        )
    )
    site = generate_site(BuildReport(binary_sizes=model), tmp_path / "elf")
    page.goto((site / "binary_sizes.html").as_uri())
    expect(page.locator('[data-elf="composition"] table')).to_be_visible()
    header = page.locator('[data-elf="composition"]').get_by_role(
        "button", name="File size (kB)", exact=True
    )
    header.focus()
    header.press("Enter")
    expect(header).to_be_focused()
    page.get_by_text("All ELF sections", exact=True).click()
    expect(page.locator('[data-elf="sections"] table')).to_be_visible()
    check(page, "elf/details", pytestconfig)


def test_version_comparison(page, tmp_path, pytestconfig):
    from build_anatomy.ci.version_compare import write_version_comparison
    from tests.test_version_compare import documents

    write_version_comparison(tmp_path, *documents())
    page.goto((tmp_path / "index.html").as_uri())
    table = page.locator("#version-commands")
    expect(table).to_have_attribute("data-sortable-ready", "true")
    check(page, "versions/initial", pytestconfig)
    summary = table.locator("summary").first
    summary.focus()
    summary.press("Enter")
    check(page, "versions/expanded", pytestconfig)
    page.set_viewport_size({"width": 320, "height": 900})
    assert page.evaluate("document.documentElement.scrollWidth <= innerWidth")
    check(page, "versions/narrow", pytestconfig)
