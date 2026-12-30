"""Exercise sorting in generated HTML, not just the presence of script tags.

Run with the optional browser-tests Pixi environment after installing Chromium.
The normal Python test suite does not require a browser installation.
"""

from __future__ import annotations

from functools import partial
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
import re
import zipfile
from threading import Thread

import pytest

playwright = pytest.importorskip("playwright.sync_api")
expect = playwright.expect

from build_anatomy.report import BuildReport  # noqa: E402
from build_anatomy.site_generator import generate_site  # noqa: E402


def row_names(table) -> list[str]:
    return table.locator("tbody tr td:first-child").all_text_contents()


@pytest.mark.parametrize("local_file", [False, True], ids=["http", "file"])
def test_sorting_numeric_metrics_and_missing_values(
    browser, report_site, report_url, local_file
):
    page = browser.new_page()
    # Sorting must not silently depend on fetching a CDN script.
    page.route(
        "**/*",
        lambda route: (
            route.continue_()
            if route.request.url.startswith((report_url, "file:"))
            else route.abort()
        ),
    )
    try:
        url = (
            (report_site / "timing.html").as_uri()
            if local_file
            else report_url + "/timing.html"
        )
        page.goto(url)
        table = page.locator("article table").first
        expect(table).to_have_attribute("data-sortable-ready", "true")
        assert row_names(table) == ["slow.o", "medium.o", "fast.o", "missing.o"]
        # Decoration must neither change the sortable values nor turn absent
        # measurements into zero. Ratios stay attached to rows after sorting.
        duration_bars = table.locator("tbody tr td:nth-child(2) .report-cell-bar")
        assert duration_bars.evaluate_all(
            "bars => bars.map(bar => Number(bar.style.getPropertyValue('--bar-ratio')))"
        ) == [1, 0.1, 0.02, 0.01]
        assert (
            table.locator("tbody tr")
            .first.locator("td:nth-child(3) .report-cell-bar")
            .count()
            == 0
        )
        assert table.locator("tbody tr").last.locator(".report-cell-bar").count() == 1
        duration = table.get_by_role("columnheader", name="Duration", exact=True)
        duration.click()
        assert row_names(table) == ["missing.o", "fast.o", "medium.o", "slow.o"]
        duration.click()
        assert row_names(table) == ["slow.o", "medium.o", "fast.o", "missing.o"]
        cpu = table.get_by_role("columnheader", name="CPU Time", exact=True)
        cpu.click()
        assert row_names(table) == ["slow.o", "fast.o", "medium.o", "missing.o"]
        cpu.click()
        assert row_names(table) == ["medium.o", "fast.o", "slow.o", "missing.o"]
        memory = table.get_by_role("columnheader", name="Peak RSS (MiB)", exact=True)
        memory.focus()
        memory.press("Enter")
        assert row_names(table) == ["medium.o", "slow.o", "fast.o", "missing.o"]
        memory.press("Space")
        assert row_names(table) == ["fast.o", "slow.o", "medium.o", "missing.o"]
        expect(memory).to_have_attribute("aria-sort", "descending")
        expect(memory.locator(".report-sort-indicator")).to_have_text("↓")
        assert (
            table.locator("tbody tr")
            .first.locator("td:last-child .report-cell-bar")
            .evaluate("bar => Number(bar.style.getPropertyValue('--bar-ratio'))")
            == 1
        )
        table.get_by_role("columnheader", name="Command", exact=True).click()
        assert row_names(table) == ["fast.o", "medium.o", "missing.o", "slow.o"]
    finally:
        page.close()


def test_extension_sorting_after_instant_navigation(browser, report_url):
    page = browser.new_page()
    try:
        page.goto(report_url + "/timing.html")
        expect(page.locator("article table").first).to_have_attribute(
            "data-sortable-ready", "true"
        )
        page.evaluate("window.navigationTestToken = 123")
        page.get_by_role("link", name="Extension modules", exact=True).first.click()
        expect(page).to_have_url(re.compile(r"/extension_modules.html$"))
        assert page.evaluate("window.navigationTestToken") == 123
        table = page.locator("article table")
        expect(table).to_have_count(1)
        expect(table).to_have_attribute("data-sortable-ready", "true")
        expect(page.locator(".admonition.info")).to_contain_text(
            "Understanding cumulative time"
        )
        calculation = page.locator("details.info")
        assert not calculation.evaluate("node => node.open")
        calculation.locator("summary").click()
        assert calculation.evaluate("node => node.open")
        size = table.get_by_role("columnheader", name="File Size (MiB)", exact=True)
        size.click()
        assert row_names(table) == [
            "probe.slow",
            "probe.fast",
            "probe.medium",
            "probe.missing",
        ]
        size.click()
        assert row_names(table) == [
            "probe.medium",
            "probe.fast",
            "probe.slow",
            "probe.missing",
        ]
        table.get_by_role("columnheader", name="Cumulative Time", exact=True).click()
        assert row_names(table) == [
            "probe.missing",
            "probe.fast",
            "probe.medium",
            "probe.slow",
        ]
        table.get_by_role("link", name="probe.fast", exact=True).click()
        expect(page).to_have_url(re.compile(r"/extensions/probe_fast.html$"))
        expect(
            page.get_by_role("heading", name="probe.fast", exact=True)
        ).to_be_visible()
    finally:
        page.close()


@pytest.mark.parametrize("width", [1440, 390], ids=["desktop", "mobile"])
def test_summary_cards_and_light_palette(browser, report_site, width):
    page = browser.new_page(
        viewport={"width": width, "height": 900}, color_scheme="dark"
    )
    try:
        page.goto((report_site / "index.html").as_uri())
        cards = page.locator(".report-card")
        expect(cards).to_have_count(8)
        if width == 1440:
            tops = cards.evaluate_all(
                "cards => cards.map(c => c.getBoundingClientRect().top)"
            )
            assert len(set(tops[:4])) == 1
            assert len(set(tops[4:])) == 1
            assert tops[4] > tops[0]
        expect(page.locator("body")).to_have_attribute(
            "data-md-color-scheme", "default"
        )
        expect(page.locator(".report-card--memory")).to_contain_text("100.0 MiB")
        expect(page.locator(".report-card--memory")).to_contain_text(
            "Largest measured process peak"
        )
        assert cards.evaluate_all(
            "cards => cards.every(card => { const r = card.getBoundingClientRect(); return r.left >= 0 && r.right <= innerWidth; })"
        )
        assert page.evaluate("document.documentElement.scrollWidth <= innerWidth")
        page.locator(".report-card--memory").click()
        expect(page).to_have_url(re.compile(r"/timing.html$"))
    finally:
        page.close()


@pytest.fixture(scope="module")
def long_path_site(tmp_path_factory: pytest.TempPathFactory):
    # The common suffix used to obscure the only difference between these
    # targets. Include HTML/Markdown metacharacters to exercise real rendering.
    suffix = (
        "/module.cpython-315-aarch64-linux-gnu.so.p/"
        + "nested/" * 12
        + 'source<&|"`>_*star*[link](url).cc.o'
    )
    names = ["zeta" + suffix, "alpha" + suffix]
    report = BuildReport(
        total_targets=2,
        slowest_targets=[
            {"name": name, "duration": 2 - i} for i, name in enumerate(names)
        ],
    )
    return generate_site(report, tmp_path_factory.mktemp("long-path-report")), names


@pytest.mark.parametrize("width", [1440, 390], ids=["desktop", "mobile"])
def test_full_target_paths_wrap_and_sort(browser, long_path_site, width):
    site, names = long_path_site
    page = browser.new_page(viewport={"width": width, "height": 900})
    try:
        page.goto((site / "timing.html").as_uri())
        table = page.locator("article table").first
        expect(table).to_have_attribute("data-sortable-ready", "true")
        assert row_names(table) == names
        labels = table.locator(".report-target")
        expect(labels.first).to_have_attribute("title", names[0])
        assert table.locator("tbody tr").first.locator("td").count() == 4
        assert labels.first.evaluate("node => node.scrollWidth <= node.clientWidth")
        assert page.evaluate("document.documentElement.scrollWidth <= innerWidth")
        table.get_by_role("columnheader", name="Command", exact=True).click()
        assert row_names(table) == sorted(names)
    finally:
        page.close()


def test_pr_comparison_sorting_offline(browser, tmp_path):
    from build_anatomy.ci.compare import write_comparison

    from tests.pr_comparison_fixture import comparison_fixture

    metadata, results = comparison_fixture()
    metadata["title"] = '<img src=x onerror="window.injected=true"> FFT update'
    write_comparison(tmp_path, metadata, results)
    page = browser.new_page(viewport={"width": 1440, "height": 1000})
    try:
        page.route(
            "**/*",
            lambda route: (
                route.continue_()
                if route.request.url.startswith("file:")
                else route.abort()
            ),
        )
        page.goto((tmp_path / "index.html").as_uri())
        table = page.locator("#pr-targets")
        expect(table).to_have_attribute("data-sortable-ready", "true")
        expect(page.locator(".findings")).to_contain_text("+1.4 MiB")
        expect(page.locator(".findings")).to_contain_text("+82.1 s")
        assert page.locator(".findings").bounding_box()["y"] < 900
        assert not page.evaluate("Boolean(window.injected)")
        visible = table.locator(":scope > tbody > tr:visible")
        expect(visible).to_have_count(1)
        rss = visible.first.locator(":scope > td").nth(2)
        expect(rss).to_contain_text("2800 MiB (+79.9%)")
        expect(rss).not_to_contain_text("+1244 MiB")
        evidence = page.locator(".finding-evidence")
        expect(evidence).not_to_have_attribute("open", "")
        evidence.locator("summary").focus()
        evidence.locator("summary").press("Enter")
        expect(evidence).to_have_attribute("open", "")
        expect(evidence).to_contain_text("This target uses files changed by the PR.")
        # All metrics fit at desktop width; narrow screens scroll the table only.
        scroll = page.get_by_role("region", name="Target changes")
        assert scroll.evaluate("el => el.scrollWidth <= el.clientWidth")
        memory_header = table.get_by_role("columnheader", name="Peak RSS", exact=False)
        memory_header.focus()
        memory_header.press("Enter")
        expect(memory_header).to_have_attribute("aria-sort", "ascending")
        memory_header.press("Space")
        expect(memory_header).to_have_attribute("aria-sort", "descending")
        header = table.locator(":scope > thead").get_by_role(
            "columnheader", name="CPU change", exact=False
        )
        header.focus()
        header.press("Enter")
        expect(header).to_be_focused()
        expect(header).to_have_attribute("aria-sort", "ascending")
        header.press("Space")
        expect(header).to_have_attribute("aria-sort", "descending")
        page.get_by_label("View", exact=True).select_option("all")
        expect(visible).to_have_count(9)
        page.get_by_label("Search targets").fill("no match")
        expect(visible).to_have_count(0)
        expect(page.locator("#target-count")).to_contain_text("0 matching")
        page.get_by_label("Search targets").fill("pyduccfft")
        expect(visible).to_have_count(1)
        summary = visible.locator(".target-details > summary")
        summary.focus()
        summary.press("Enter")
        expect(visible.locator(".target-details")).to_have_attribute("open", "")
        expect(summary).to_be_focused()
        commands = visible.locator(".command-breakdown")
        expect(commands).to_be_visible()
        expect(commands.locator("tbody tr")).to_have_count(2)
        expect(commands).to_contain_text("fft.o")
        commands.get_by_role("columnheader", name="CPU change (s)", exact=True).click()
        expect(commands.locator("tbody tr").first).to_contain_text("pyduccfft")
        # Sorting either level must retain the association and total; the open
        # row spans all columns but its original metric cells still drive sort.
        header.click()
        expect(visible.locator(".target-details")).to_have_attribute("open", "")
        expect(commands.locator("tfoot")).to_contain_text("+82.1")
        assert scroll.evaluate("el => el.scrollWidth <= el.clientWidth")
        visible.get_by_text("Output paths and dependency evidence", exact=True).click()
        expect(visible).to_contain_text("subprojects/duccfft/fft.h")
        for width in (320, 390):
            page.set_viewport_size({"width": width, "height": 900})
            assert page.evaluate("document.documentElement.scrollWidth <= innerWidth")
        summary.click()
        page.get_by_label("Search targets").fill("fft.o")
        expect(visible).to_have_count(1)
        expect(visible.locator(":scope > td").nth(1)).to_contain_text("+82.1 s")
    finally:
        page.close()


@pytest.mark.parametrize("width", [390, 1440], ids=["mobile", "desktop"])
def test_landing_catalog_layout_and_links(browser, tmp_path, width):
    from build_anatomy.ci.landing import write_landing

    title = '<img src=x onerror="window.injected=true"> A build change'
    write_landing(
        tmp_path,
        [
            {
                "kind": "package",
                "package": "scipy",
                "channel": "release",
                "version": "1.18.1",
                "path": "scipy",
                "created_at": "2026-12-27T00:00:00Z",
                "source": {"released_at": "2026-12-01T00:00:00Z"},
            },
            {
                "kind": "pr",
                "path": "prs/scipy/scipy/123/42-1/aarch64",
                "repository": "scipy/scipy",
                "pr": 123,
                "title": title,
                "architecture": "aarch64",
                "status": "failed",
                "run_id": 42,
                "run_attempt": 1,
            },
        ],
        "owner/reports",
    )
    (tmp_path / "scipy").mkdir()
    (tmp_path / "scipy/index.html").write_text("<h1>SciPy build report</h1>")
    page = browser.new_page(viewport={"width": width, "height": 900})
    try:
        page.route(
            "**/*",
            lambda route: (
                route.continue_()
                if route.request.url.startswith("file:")
                else route.abort()
            ),
        )
        page.goto((tmp_path / "index.html").as_uri())
        expect(page.get_by_role("heading", level=1)).to_have_text(
            "Understand your build."
        )
        assert page.evaluate("document.documentElement.scrollWidth <= innerWidth")
        expect(page.locator("a.version-link")).to_have_count(1)
        expect(page.locator("a.version-link time")).to_have_text("01 Dec 2026")
        assert page.locator(".brand img").evaluate(
            "node => node.complete && node.naturalWidth > 0"
        )
        expect(page.locator(".project-card.unavailable")).to_have_count(2)
        expect(page.locator(".pr-card p")).to_have_text(title)
        assert page.locator(".pr-card img").count() == 0
        expect(page.locator(".badge")).to_have_text("Incomplete")
        expect(page.get_by_role("link", name="Report workflows")).to_have_attribute(
            "href", "https://github.com/owner/reports/actions"
        )
        expect(
            page.get_by_role("link", name="Documentation", exact=True).first
        ).to_have_attribute("href", "docs/")
        page.locator("a.version-link").click()
        expect(page.get_by_role("heading", level=1)).to_have_text("SciPy build report")
    finally:
        page.close()


@pytest.mark.parametrize("width", [390, 1440], ids=["mobile", "desktop"])
def test_version_comparison_initial_order_and_sorting(browser, tmp_path, width):
    from build_anatomy.ci.version_compare import write_version_comparison
    from tests.test_version_compare import documents

    base, dev = documents()
    write_version_comparison(tmp_path, base, dev)
    page = browser.new_page(viewport={"width": width, "height": 900})
    try:
        page.goto((tmp_path / "index.html").as_uri())
        table = page.locator("#version-commands")
        expect(table).to_have_attribute("data-sortable-ready", "true")
        summaries = table.locator("tbody summary")
        assert summaries.all_text_contents() == ["increase.o", "decrease.o"]
        assert page.evaluate("document.documentElement.scrollWidth <= innerWidth")
        if width == 1440:
            assert table.evaluate(
                "el => el.parentElement.scrollWidth <= el.parentElement.clientWidth"
            )
        header = table.get_by_role("columnheader", name="Duration change", exact=False)
        header.focus()
        header.press("Enter")
        expect(header).to_be_focused()
        assert summaries.all_text_contents() == ["decrease.o", "increase.o"]
        table.get_by_role("columnheader", name="CPU change", exact=False).click()
        assert summaries.all_text_contents()[-1] == "decrease.o"  # unknown stays last
        page.get_by_role("searchbox", name="Search commands").fill("increase")
        expect(table.locator("tbody tr:visible")).to_have_count(1)
        summary = table.locator("tbody tr:visible summary")
        summary.focus()
        summary.press("Enter")
        expect(table.locator("tbody tr:visible details")).to_have_attribute("open", "")
        expect(table.locator("tbody tr:visible dl")).to_contain_text("10.0 s")
        expect(table.locator("tbody tr:visible dl")).to_contain_text("20.0 s")
        page.get_by_role("searchbox", name="Search commands").fill("")
        page.get_by_label("View", exact=True).select_option("unmatched")
        expect(table.locator("tbody tr:visible")).to_have_count(0)
        expect(page.locator("[data-comparison-count]")).to_contain_text("0 matching")
    finally:
        page.close()


@pytest.fixture(scope="module")
def package_size_site(tmp_path_factory):
    root = tmp_path_factory.mktemp("package-size")
    wheel = root / "example-1-cp315-cp315-linux_aarch64.whl"
    with zipfile.ZipFile(wheel, "w", compression=zipfile.ZIP_DEFLATED) as archive:
        archive.writestr(
            "example/large.cpython-315-aarch64-linux-gnu.so", b"a" * 500_000
        )
        archive.writestr(
            "example.libs/libblas.so.0",
            b"b" * 200_000,
            compress_type=zipfile.ZIP_STORED,
        )
        archive.writestr("example/tests/data/fixture.dat", b"c" * 15_000)
        archive.writestr("example/core.py", "# Python\n" * 300)
        archive.writestr("example/resources/table.dat", b"d" * 1_000)
        archive.writestr("example-1.dist-info/METADATA", "Name: example\n")
    report = BuildReport.from_analysis(wheel_path=wheel)
    return generate_site(report, root / "report"), report.wheel_contents


@pytest.mark.parametrize("width", [1440, 390], ids=["desktop", "mobile"])
def test_package_size_distribution_sorting_and_navigation(
    browser, package_size_site, width
):
    site, data = package_size_site
    page = browser.new_page(viewport={"width": width, "height": 1000})
    page.route(
        "**/*",
        lambda route: (
            route.continue_()
            if route.request.url.startswith("file:")
            else route.abort()
        ),
    )
    try:
        page.goto((site / "index.html").as_uri())
        page.locator('.report-card[href="package_size.html"]').click()
        expect(
            page.get_by_role("heading", name="Package Size", exact=True)
        ).to_be_visible()
        assert page.evaluate("document.documentElement.scrollWidth <= innerWidth")
        panels = page.locator(".size-panel")
        expect(panels).to_have_count(2)
        for i, key in enumerate(("wheel_bytes", "installed_bytes")):
            segments = panels.nth(i).locator(".size-segment")
            widths = segments.evaluate_all(
                "nodes => nodes.map(n => parseFloat(n.style.flexBasis))"
            )
            expected = [
                100 * group[key] / data[key] for group in data["groups"] if group[key]
            ]
            assert widths == pytest.approx(expected, abs=1e-4)
            assert sum(widths) == pytest.approx(100)
        table = page.locator("article table")
        expect(table).to_have_attribute("data-sortable-ready", "true")

        def ids():
            return table.locator("tbody tr").evaluate_all("rows => rows.map(r => r.id)")

        assert ids() == [f"size-{group['id']}" for group in data["groups"]]
        # Small nonzero sizes display as <0.1, yet still sort by exact bytes.
        table.get_by_role("columnheader", name="Wheel (MB)", exact=False).click()
        expected = sorted(data["groups"], key=lambda group: group["wheel_bytes"])
        assert ids() == [f"size-{group['id']}" for group in expected]
        table.get_by_role("columnheader", name="Wheel (MB)", exact=False).click()
        assert ids() == [f"size-{group['id']}" for group in reversed(expected)]
        segment = panels.nth(1).locator('a[href="#size-tests"]')
        segment.focus()
        segment.press("Enter")
        expect(page).to_have_url(re.compile(r"#size-tests$"))
        expect(page.locator("tr:target")).to_have_attribute("id", "size-tests")
        expect(page.locator('a[href="wheel-size.json"]')).to_be_visible()
    finally:
        page.close()


@pytest.fixture(scope="module")
def parallelism_report(tmp_path_factory):
    from build_anatomy.parallelism import analyze_parallelism
    from tests.test_parallelism import log, manifest

    root = tmp_path_factory.mktemp("parallelism")
    build = manifest(
        root,
        "build gen: generate\nbuild slow: cc gen\nbuild fast: cc gen\nbuild link: link slow fast\nbuild independent: cc\n",
    )
    frame = log(
        ("gen", 0, 10),
        ("slow", 10, 50),
        ("fast", 10, 30),
        ("link", 50, 60),
        ("independent", 0, 50),
    )
    return BuildReport(parallelism=analyze_parallelism(frame, build, jobs=4))


@pytest.fixture(scope="module")
def parallelism_site(parallelism_report, tmp_path_factory):
    return generate_site(
        parallelism_report, tmp_path_factory.mktemp("parallelism-site")
    )


def test_parallelism_survives_instant_navigation(browser, parallelism_report, tmp_path):
    from dataclasses import replace

    root = tmp_path / "report"
    server = ThreadingHTTPServer(
        ("127.0.0.1", 0), partial(SimpleHTTPRequestHandler, directory=root / "site")
    )
    url = f"http://127.0.0.1:{server.server_port}"
    generate_site(replace(parallelism_report, site_url=url + "/"), root)
    thread = Thread(target=server.serve_forever, daemon=True)
    thread.start()
    page = browser.new_page()
    errors = []
    page.on("pageerror", lambda error: errors.append(str(error)))
    try:
        page.goto(url + "/index.html")
        page.evaluate("window.navigationTestToken = 123")
        sidebar = page.locator(".md-sidebar--primary")
        for _ in range(2):
            sidebar.get_by_role(
                "link", name="Critical path & parallelism", exact=True
            ).click()
            expect(page.locator(".parallelism-explorer")).to_be_visible()
            slider = page.get_by_role("slider", name="Inspect build time")
            slider.focus()
            slider.press("End")
            expect(page.locator(".parallelism-readout")).to_contain_text(
                "0 active jobs"
            )
            link = page.locator('.parallelism-chart a[href$="#parallel-command-1"]')
            link.focus()
            link.press("Enter")
            expect(page.locator("tr:target")).to_have_attribute(
                "id", "parallel-command-1"
            )
            sidebar.get_by_role("link", name="Command timings", exact=True).click()
            expect(page.locator("article h1")).to_have_text("Command timings")
            assert page.evaluate("window.navigationTestToken") == 123
        assert not errors
    finally:
        page.close()
        server.shutdown()
        server.server_close()
        thread.join()


@pytest.fixture(scope="module")
def target_settings_site(tmp_path_factory):
    from tests.test_target_settings import settings_fixture

    root = tmp_path_factory.mktemp("target-settings")
    build = settings_fixture(root)
    report = BuildReport(
        build_dir=root,
        extension_modules=[
            {"name": "module", "path": "module.so", "cumulative_time": 1}
        ],
    )
    return generate_site(report, root / "report", ninja_build=build)


@pytest.mark.parametrize("width", [1440, 390], ids=["desktop", "mobile"])
def test_target_settings_details_and_logo(browser, target_settings_site, width):
    page = browser.new_page(viewport={"width": width, "height": 1000})
    page.route(
        "**/*",
        lambda route: (
            route.continue_()
            if route.request.url.startswith("file:")
            else route.abort()
        ),
    )
    try:
        page.goto((target_settings_site / "extensions/module.html").as_uri())
        logo = page.locator(".md-header img").first
        assert logo.evaluate("node => node.complete && node.naturalWidth > 0")
        expect(
            page.get_by_role("heading", name="Compiler and linker settings")
        ).to_be_visible()
        expect(page.locator("article")).to_contain_text("-O3")
        expect(page.locator("article")).to_contain_text("-O1")
        page.get_by_text("Include search paths (1)", exact=True).click()
        expect(page.locator("article details[open]")).to_contain_text("/include path")
        page.get_by_text("libmath.a", exact=True).last.click()
        expect(page.locator("article details[open]").last).to_contain_text(
            "-ffast-math"
        )
        expect(page.locator('a[href="module.settings.json"]')).to_be_visible()
        assert page.evaluate("document.documentElement.scrollWidth <= innerWidth")
    finally:
        page.close()


@pytest.fixture(scope="module")
def diagnostics_site(tmp_path_factory):
    from build_anatomy.diagnostics import analyze_diagnostics
    from tests.test_diagnostics import compdb, ordering_build, command
    from build_anatomy.wheel_size import analyze_wheel

    root = tmp_path_factory.mktemp("diagnostics")
    ninja = ordering_build(root)
    compdb(
        root,
        [
            ("shared.cpp", "a.o", ["-O3"]),
            ("shared.cpp", "b.o", ["-O3"]),
            ("small.cpp", "c.o", []),
            ("small.cpp", "d.o", []),
        ],
    )
    wheel = root / "test.whl"
    with zipfile.ZipFile(wheel, "w") as archive:
        archive.writestr("pkg/private.a", b"a" * 100)
        archive.writestr("pkg/larger.a", b"b" * 20_000)
    report = BuildReport(
        wheel_contents=analyze_wheel(wheel),
        wheel_path=wheel,
        diagnostics=analyze_diagnostics(
            root,
            ninja,
            [
                command(0, ["a.o"], 10),
                command(1, ["b.o"], 12),
                command(2, ["c.o"], 1),
                command(3, ["d.o"], 2),
            ],
            analyze_wheel(wheel),
            wheel,
        ),
    )
    return generate_site(report, root / "report")


@pytest.mark.parametrize("width", [1440, 390], ids=["desktop", "mobile"])
def test_diagnostics_navigation_sorting_and_evidence(browser, diagnostics_site, width):
    page = browser.new_page(viewport={"width": width, "height": 1000})
    page.route(
        "**/*",
        lambda route: (
            route.continue_()
            if route.request.url.startswith("file:")
            else route.abort()
        ),
    )
    try:
        page.goto((diagnostics_site / "diagnostics.html").as_uri())
        logo = page.locator(".md-header img").first
        expect(logo).to_have_attribute("src", re.compile(r"(?:\./)?assets/logo\.svg$"))
        assert logo.evaluate("node => node.complete && node.naturalWidth > 0")
        expect(
            page.get_by_role("heading", name="Build diagnostics", exact=True)
        ).to_be_visible()
        assert page.evaluate("document.documentElement.scrollWidth <= innerWidth")
        table = page.locator("article table").first
        expect(table).to_have_attribute("data-sortable-ready", "true")
        table.get_by_role("columnheader", name="Measured work", exact=False).click()
        assert table.locator("tbody tr td:first-child").all_text_contents() == [
            "small.cpp",
            "shared.cpp",
        ]
        table.locator('a[href="#repeated-0"]').click()
        expect(page).to_have_url(re.compile(r"#repeated-0$"))
        outer = page.locator("article details").first
        expect(outer).to_have_attribute("open", "")
        details = outer.locator("details").first
        details.locator("summary").click()
        expect(details).to_have_attribute("open", "")
        expect(details).to_contain_text("Compared arguments:")
        expect(page.locator("article .admonition.warning")).to_contain_text(
            "clean parallel build can race"
        )
        expect(page.locator('a[href="diagnostics.json"]')).to_be_visible()
        installed = page.locator("article table").last
        installed.get_by_role(
            "columnheader", name="Installed (MB)", exact=False
        ).click()
        # Both display as <0.1 MB; exact byte counts still determine sorting.
        assert installed.locator("tbody tr td:first-child").all_text_contents() == [
            "pkg/private.a",
            "pkg/larger.a",
        ]
        assert page.evaluate("document.documentElement.scrollWidth <= innerWidth")
        assert (diagnostics_site / "diagnostics.json").exists()
    finally:
        page.close()


@pytest.mark.parametrize("width", [1440, 390], ids=["desktop", "mobile"])
def test_parallelism_inspection_and_critical_path_links(
    browser, parallelism_site, width
):
    page = browser.new_page(viewport={"width": width, "height": 1000})
    page.route(
        "**/*",
        lambda route: (
            route.continue_()
            if route.request.url.startswith("file:")
            else route.abort()
        ),
    )
    try:
        page.goto((parallelism_site / "parallelism.html").as_uri())
        expect(page.locator(".parallelism-explorer")).to_have_attribute(
            "data-ready", "true"
        )
        assert page.evaluate("document.documentElement.scrollWidth <= innerWidth")
        expect(page.locator(".parallelism-chart svg")).to_contain_text(
            "Configured: 4 jobs"
        )
        slider = page.get_by_role("slider", name="Inspect build time")
        slider.evaluate(
            "node => { node.value = 15; node.dispatchEvent(new Event('input')); }"
        )
        expect(page.locator(".parallelism-readout")).to_contain_text("3 active jobs")
        expect(page.locator(".parallelism-readout")).to_contain_text(
            "Selected path: slow"
        )
        slider.focus()
        slider.press("End")
        expect(page.locator(".parallelism-readout")).to_contain_text("0 active jobs")
        link = page.locator('.parallelism-chart a[href="#parallel-command-1"]')
        link.hover()
        expect(page.locator(".parallelism-readout")).to_contain_text(
            "Selected path: slow"
        )
        link.focus()
        link.press("Enter")
        expect(page.locator("tr:target")).to_have_attribute("id", "parallel-command-1")
        table = page.locator(".parallelism-table table")
        table.get_by_role("columnheader", name="Model slack (s)", exact=False).click()
        slack = table.locator("tbody tr td:nth-child(3)").all_text_contents()
        assert [float(value) for value in slack] == sorted(
            float(value) for value in slack
        )
        assert (parallelism_site / "parallelism.json").exists()
    finally:
        page.close()


@pytest.fixture(scope="module")
def header_site(tmp_path_factory):
    from build_anatomy.header_exposure import analyze_headers
    from build_anatomy.ninja_parser import parse_ninja_file

    root = tmp_path_factory.mktemp("header-report")
    source = "rule cc\n  deps = gcc\nbuild generated.h: gen\n"
    source += "".join(f"build unit{i}.o: cc source{i}.cpp\n" for i in range(65))
    source += "build one.so: link unit0.o\nbuild two.so: link unit64.o\n"
    (root / "build.ninja").write_text(source)
    build = parse_ninja_file(root / "build.ninja")
    records = {
        f"unit{i}.o": [f"include/header{i:02}.h", "shared.h", "/usr/include/stdlib.h"]
        for i in range(65)
    }
    records["unit0.o"].append("generated.h")
    records["unit0.o"] += [f"/env/include/python3.14/api{i}.h" for i in range(6)]
    records["unit1.o"].append("</script><img src=x onerror=alert(1)>.h")
    build.compiler_deps = {
        "inputs": records,
        "statuses": dict.fromkeys(records, "VALID"),
    }
    data = analyze_headers(
        root,
        build,
        [
            {
                "name": f"unit{i}.o",
                "outputs": [f"unit{i}.o"],
                "duration": 65 - i,
                "cpu_s": 65 - i,
            }
            for i in range(65)
        ],
        [{"name": "one", "path": "one.so"}, {"name": "two", "path": "two.so"}],
    )
    from build_anatomy.header_components import group_components

    group_components(data, {"groups": [{"name": "Core", "patterns": ["build:*"]}]})
    return generate_site(BuildReport(header_exposure=data), root / "report")


def test_header_search_sort_pagination_and_details(browser, header_site):
    page = browser.new_page()
    errors = []
    page.on("pageerror", lambda error: errors.append(str(error)))
    try:
        page.goto((header_site / "headers.html").as_uri())
        # The overview contains component summaries, no giant header table.
        assert page.locator("#header-table").count() == 0
        page.get_by_role("link", name="Core", exact=True).click()
        rows = page.locator("#header-table tbody tr")
        expect(rows).to_have_count(50)
        expect(page.locator("#header-count")).to_contain_text("68 of 68")
        page.locator("#header-next").click()
        expect(rows).to_have_count(18)
        # Sort the entire dataset, not just the current page. The cheapest
        # header lived on page two before this ascending CPU sort.
        page.locator('#header-table th[data-key="cpu_s"]').click()
        expect(rows.first).to_contain_text("header64.h")
        expect(page.locator("#header-page")).to_have_text("Page 1 of 2")
        page.locator("#header-search").fill("header64")
        expect(rows).to_have_count(1)
        page.locator(".header-path").click()
        expect(page.locator("#header-detail")).to_contain_text("source64.cpp")
        expect(page.locator("#header-detail")).to_contain_text(
            "Affected extensions: two"
        )
        page.locator("#header-search").fill("")
        page.locator("#header-filter").select_option("generated")
        expect(rows).to_have_count(1)
        expect(rows).to_contain_text("generated.h")
        page.locator(".header-path").click()
        expect(page.locator("#header-detail")).to_contain_text(
            "Generated by: generated.h"
        )
        page.locator("#header-filter").select_option("universal")
        expect(rows).to_have_count(1)
        page.locator("#header-filter").select_option("all")
        page.locator("#header-search").fill("onerror")
        expect(rows).to_have_count(1)
        assert page.locator("#header-exposure img").count() == 0
        page.locator(".header-path").click()
        assert page.locator("#header-detail img").count() == 0
        page.get_by_role("link", name="← All header components").click()
        page.get_by_role("link", name="CPython C API", exact=True).click()
        expect(page.locator("#header-table")).not_to_be_visible()
        page.get_by_text("Inspect individual headers", exact=True).click()
        expect(page.locator("#header-table tbody tr")).to_have_count(6)
        expect(page.locator("#header-table")).to_be_visible()
        assert not errors
    finally:
        page.close()


def test_pr_impact_focus_change_sorting_and_evidence(browser, tmp_path):
    from build_anatomy.ci.compare import write_comparison
    from tests.test_ci import manifest
    from tests.test_impact import fixture_index, changes

    index = fixture_index(tmp_path / "build-inputs")

    def result(a_cpu, b_cpu, a_duration, noise):
        return {
            "status": "success",
            "sha": "a" * 40,
            "metrics": {
                "impact_index": index,
                "targets": [
                    {
                        "name": "a.o",
                        "outputs": ["a.o"],
                        "duration": a_duration,
                        "cpu_s": a_cpu,
                    },
                    {
                        "name": "b.o",
                        "outputs": ["b.o"],
                        "duration": b_cpu / 10,
                        "cpu_s": b_cpu,
                    },
                    {
                        "name": "unrelated.o",
                        "outputs": ["unrelated.o"],
                        "duration": noise,
                        "cpu_s": noise,
                    },
                ],
                "extensions": [],
            },
        }

    write_comparison(
        tmp_path / "site",
        {**manifest(), "changed_files": changes("lib/common.h")},
        {
            "base": result(100, 50, 100, 500),
            "head": result(103, 20, 150, 1000),
        },
    )
    page = browser.new_page()
    try:
        page.goto((tmp_path / "site/index.html").as_uri())
        table = page.locator("#pr-targets")
        rows = table.locator("tbody tr:visible")
        expect(rows).to_have_count(2)
        expect(rows.first).to_contain_text("b.o")
        change = table.get_by_role("columnheader", name="CPU change (s)")
        change.click()
        expect(rows.first).to_contain_text("a.o")
        change.click()
        expect(rows.first).to_contain_text("b.o")
        rows.first.locator(".target-details > summary").click()
        rows.first.get_by_text(
            "Output paths and dependency evidence", exact=True
        ).click()
        expect(rows.first).to_contain_text("lib/common.h")
        expect(rows.first).to_contain_text("-30.0 s (-60.0%)")
        page.get_by_label("View", exact=True).select_option("all")
        expect(rows).to_have_count(3)
        expect(rows.first).to_contain_text("unrelated.o")
    finally:
        page.close()


@pytest.mark.parametrize("width", [1200, 1440, 390], ids=["desktop", "wide", "mobile"])
def test_native_target_search_sort_and_details(browser, tmp_path, width):
    from tests.test_native_reports import report_fixture

    # Output sizes exercise the fourth bar column, including numeric sorting.
    for name, size in [("lib.a", 100), ("app", 1000), ("plugin.so", 500)]:
        (tmp_path / name).write_bytes(b"x" * size)
    report = report_fixture(tmp_path)
    site = generate_site(report, tmp_path / "report")
    page = browser.new_page(viewport={"width": width, "height": 1000})
    page.goto((site / "build_targets.html").as_uri())
    table = page.locator("#native-targets")
    inclusive = page.locator("#native-targets-inclusive")
    expect(table.locator("tbody tr")).to_have_count(3)
    expect(inclusive).not_to_be_visible()
    assert table.locator("th").count() == 5
    assert page.evaluate("document.documentElement.scrollWidth <= innerWidth")
    if width >= 1200:
        assert table.evaluate(
            't => t.getBoundingClientRect().right <= t.closest("article").getBoundingClientRect().right + 1'
        )
        assert table.locator("th").last.evaluate(
            "t => t.getBoundingClientRect().right <= innerWidth"
        )
        assert page.locator(".native-target-scroll").first.evaluate(
            "t => t.scrollWidth <= t.clientWidth + 1"
        )
    for column in range(2, 6):
        cells = table.locator(f"tbody td:nth-child({column})")
        assert cells.locator(".report-cell-bar").count() >= 1
        assert all(
            "report-metric" in cells.nth(i).get_attribute("class") for i in range(3)
        )
    search = page.get_by_role("searchbox", name="Search targets")
    search.fill("plugin.so")  # Full output path is searchable without a second column.
    expect(table.locator("tbody tr:visible")).to_have_count(1)
    own = table.locator("tbody tr:visible")
    assert own.locator("td").nth(2).get_attribute("data-sort") == "3"
    assert own.locator("td").nth(3).get_attribute("data-sort") == ""
    assert own.locator("td").nth(4).get_attribute("data-sort") == "500"
    page.get_by_label("Work scope").select_option("inclusive")
    expect(table).not_to_be_visible()
    expect(inclusive.locator("tbody tr:visible")).to_have_count(1)
    combined = inclusive.locator("tbody tr:visible")
    assert combined.locator("td").nth(2).get_attribute("data-sort") == "4.8"
    assert combined.locator("td").nth(3).get_attribute("data-sort") == "100"
    assert combined.locator("td").nth(4).get_attribute("data-sort") == "500"
    search.fill("")
    inclusive.get_by_role("columnheader", name="Work (s)").click()
    values = inclusive.locator("tbody tr td:nth-child(2)").all_text_contents()
    assert values in [["3.0", "7.0", "8.0"], ["8.0", "7.0", "3.0"]]
    page.get_by_label("Work scope").select_option("direct")
    values = table.locator("tbody tr td:nth-child(2)").all_text_contents()
    assert values == ["5.0", "4.0", "3.0"]
    table.locator("tbody a").first.click()
    expect(page.get_by_role("heading", name="Measured work")).to_be_visible()
    expect(page.get_by_role("heading", name="Outputs", exact=True)).to_be_visible()
    page.close()


@pytest.mark.parametrize(
    "width,columns",
    [(390, 1), (800, 2), (1440, 3)],
)
def test_four_group_showcase_layout(browser, tmp_path, width, columns):
    from build_anatomy.ci.landing import write_landing
    from tests.test_native_catalog import catalog_entries

    reports = catalog_entries()
    comparisons = {}
    for r in reports:
        path = tmp_path / r["path"]
        path.mkdir(parents=True)
        (path / "index.html").write_text("<h1>Snapshot report</h1>")
        key = f"native/{r['project']}" if r["kind"] == "native" else r["package"]
        comparisons[key] = {
            "path": key + "/compare",
            "flagged_targets": 2,
            "flags_enabled": True,
        }
        comparison = tmp_path / key / "compare"
        comparison.mkdir(exist_ok=True)
        (comparison / "index.html").write_text("<h1>Comparison</h1>")
    write_landing(tmp_path, reports, "me/reports", comparisons=comparisons)
    page = browser.new_page(viewport={"width": width, "height": 1000})
    try:
        page.route(
            "**/*",
            lambda route: (
                route.continue_()
                if route.request.url.startswith("file:")
                else route.abort()
            ),
        )
        page.goto((tmp_path / "index.html").as_uri())
        expect(page.locator(".section-count")).to_have_text("24 reports available")
        expect(page.locator("a.version-link")).to_have_count(24)
        expect(page.locator(".compare-link")).to_have_count(12)
        assert page.evaluate("document.documentElement.scrollWidth <= innerWidth")
        for selector in (
            "#native-projects",
            "#python-projects",
            "#cmake-projects",
            "#scikit-build-projects",
        ):
            grid = page.locator(selector)
            assert (
                grid.evaluate(
                    "e => getComputedStyle(e).gridTemplateColumns.split(' ').length"
                )
                == columns
            )
            cards = grid.locator(".project-card")
            expect(cards).to_have_count(3)
            for i in range(3):
                assert cards.nth(i).evaluate("e => e.scrollWidth <= e.clientWidth")
            # Equal link baselines within each visual row, even when dates wrap.
            for start in range(0, 3, columns):
                tops = [
                    cards.nth(i).locator(".compare-link").bounding_box()["y"]
                    for i in range(start, min(start + columns, 3))
                ]
                assert max(tops) - min(tops) < 1
        assert (
            page.locator("#native-projects").bounding_box()["y"]
            < page.locator("#cmake-projects").bounding_box()["y"]
            < page.locator("#python-projects").bounding_box()["y"]
            < page.locator("#scikit-build-projects").bounding_box()["y"]
        )
        for href in page.locator("#reports a").evaluate_all(
            '(links) => links.map(a => a.getAttribute("href"))'
        ):
            assert (tmp_path / href).is_file()
        page.locator("#native-projects a.version-link").first.focus()
        assert (
            page.locator("#native-projects a.version-link").first.evaluate(
                "e => getComputedStyle(e).outlineStyle"
            )
            != "none"
        )
        page.locator("#native-projects a.version-link").first.click()
        expect(page.get_by_role("heading", level=1)).to_have_text("Snapshot report")
    finally:
        page.close()


@pytest.mark.parametrize("width", [390, 1400])
def test_svg_timeline_resizes_and_exposes_hover_titles(browser, report_url, width):
    page = browser.new_page(viewport={"width": width, "height": 900})
    try:
        page.goto(report_url + "/index.html")
        chart = page.locator('object[data="timeline.svg"]')
        expect(chart).to_be_visible()
        page.wait_for_function(
            "document.querySelector('object[data=\"timeline.svg\"]').contentDocument?.querySelector('svg')"
        )
        assert (
            chart.evaluate(
                "e => e.contentDocument.querySelectorAll('g > title').length"
            )
            == 2
        )
        assert chart.bounding_box()["width"] <= width
        expect(
            page.get_by_role("link", name="Download timeline SVG")
        ).to_have_js_property("href", f"{report_url}/timeline.svg")
    finally:
        page.close()


def test_elf_page_survives_instant_navigation(browser, tmp_path):
    from build_anatomy.model.artifacts import Artifact
    from build_anatomy.analyzers.presentation import build_view
    from tests.test_bloaty_evidence import extension
    from types import SimpleNamespace

    hostile = "pkg/<img src=x onerror=alert(1)>.so"
    evidence = extension(8192)
    from copy import deepcopy
    from build_anatomy.analyzers.bloaty import SECTION_KEY, COMPILEUNIT_KEY

    units = deepcopy(evidence[SECTION_KEY])
    units["data"]["options"].update(source="compileunits", limit=20, sort="vm")
    units["data"]["rows"] = [
        dict(
            label="source/<img src=x onerror=alert(3)>.cc",
            kind="compileunit",
            file_bytes=8192,
            vm_bytes=8192,
        )
    ]
    evidence[COMPILEUNIT_KEY] = units
    evidence[SECTION_KEY]["data"]["rows"][0]["label"] = (
        "</script><img src=x onerror=alert(2)>"
    )
    model = build_view(
        SimpleNamespace(
            artifacts=[
                Artifact(
                    "one",
                    hostile,
                    targets=["module"],
                    file_bytes=8192,
                    extensions=evidence,
                )
            ]
        )
    )
    root = tmp_path / "report"
    handler = partial(SimpleHTTPRequestHandler, directory=root / "site")
    server = ThreadingHTTPServer(("127.0.0.1", 0), handler)
    url = f"http://127.0.0.1:{server.server_port}"
    generate_site(BuildReport(binary_sizes=model, site_url=url + "/"), root)
    thread = Thread(target=server.serve_forever, daemon=True)
    thread.start()
    page = browser.new_page()
    errors, dialogs = [], []
    page.on("pageerror", lambda e: errors.append(str(e)))
    page.on("dialog", lambda d: (dialogs.append(d.message), d.dismiss()))
    try:
        page.goto(url + "/index.html")
        for _ in range(2):
            page.get_by_role(
                "link", name="ELF section analysis", exact=True
            ).first.click()
            expect(page.locator('[data-elf="sections"]')).to_contain_text(
                "</script><img"
            )
            expect(page.locator('[data-elf="sources"]')).to_contain_text("source/<img")
            expect(page.locator('[data-elf="composition"]')).to_contain_text(
                "Writable data"
            )
            page.get_by_text("All ELF sections", exact=True).click()
            page.locator('[data-elf="sections"]').get_by_role(
                "button", name="VM size (kB)", exact=True
            ).click()
            expect(page.locator('[data-elf="sections"]')).to_contain_text(".bss")
            page.get_by_role("link", name="Summary", exact=True).first.click()
        page.goto(url + "/binary_sizes.html#binary-0")
        expect(page.locator('[data-elf="path"]')).to_have_text(hostile)
        assert page.locator("#bloaty-analysis img").count() == 0
        page.set_viewport_size({"width": 390, "height": 950})
        assert page.evaluate("document.documentElement.scrollWidth <= innerWidth")
        assert errors == [] and dialogs == []
    finally:
        page.close()
        server.shutdown()
        server.server_close()
        thread.join()


def test_version_aggregate_signed_sorting_and_rss(browser, tmp_path):
    from build_anatomy.ci.version_compare import write_version_comparison
    from tests.test_version_compare import documents

    base, dev = documents()
    for document, durations, peaks in (
        (base, (10, 100), (100, 400)),
        (dev, (12, 10), (150, 100)),
    ):
        metrics = document["metrics"]
        metrics["extensions"] = [
            dict(name=name, path=name + ".so", cumulative_time=duration, file_size_mb=1)
            for name, duration in zip(("increase", "decrease"), durations)
        ]
        metrics["native_targets"] = [
            dict(
                name=name,
                outputs=[name + ".so"],
                inclusive=dict(
                    peak_process_rss_bytes=peak * 1024**2, rss_measured=1, commands=1
                ),
            )
            for name, peak in zip(("increase", "decrease"), peaks)
        ]
    write_version_comparison(tmp_path, base, dev)
    page = browser.new_page()
    try:
        page.goto((tmp_path / "index.html").as_uri())
        table = page.locator("#version-aggregates")
        expect(table).to_have_attribute("data-sortable-ready", "true")
        names = table.locator("tbody summary")
        assert names.all_text_contents() == ["increase", "decrease"]
        rss = table.locator("tbody tr").first.locator("td").nth(2)
        expect(rss.locator(".delta-text")).to_have_text("150 MiB (+50.0%)")
        expect(rss).not_to_contain_text("+50 MiB")
        header = table.get_by_role("columnheader", name="Peak RSS", exact=False)
        header.click()
        assert names.all_text_contents() == ["decrease", "increase"]
        header.click()
        assert names.all_text_contents() == ["increase", "decrease"]
    finally:
        page.close()
