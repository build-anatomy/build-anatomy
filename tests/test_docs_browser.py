"""Browse the assembled manual/catalog at both supported URL mounts."""

from functools import partial
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
import posixpath
import re
from threading import Thread

import pytest

pytest.importorskip("playwright.sync_api")
from playwright.sync_api import expect  # noqa: E402
from tests.test_native_catalog import catalog_entries  # noqa: E402
from build_anatomy.ci.landing import write_landing  # noqa: E402
from tools.docs import build, install  # noqa: E402


@pytest.fixture(scope="module", params=["/build-anatomy/", "/"])
def documentation_url(request, tmp_path_factory):
    root = tmp_path_factory.mktemp("manual-http")
    mount = request.param
    site = root / mount.strip("/")

    class QuietHandler(SimpleHTTPRequestHandler):
        def log_message(self, format, *args):
            pass

    server = ThreadingHTTPServer(
        ("127.0.0.1", 0), partial(QuietHandler, directory=root)
    )
    base = f"http://127.0.0.1:{server.server_port}{mount}"
    entries = catalog_entries()
    entries.append(
        dict(
            kind="pr",
            path="prs/demo/1",
            repository="demo/project",
            pr=1,
            title="Example PR",
            architecture="aarch64",
            status="success",
            run_id=1,
            run_attempt=1,
        )
    )
    comparisons = {}
    for entry in entries:
        path = site / entry["path"]
        path.mkdir(parents=True, exist_ok=True)
        home = posixpath.relpath("index.html", entry["path"])
        (path / "index.html").write_text(
            f'<h1>Example report</h1><a href="{home}">All projects</a>'
        )
        if entry["kind"] != "pr":
            key = (
                f"native/{entry['project']}"
                if entry["kind"] == "native"
                else entry["package"]
            )
            comparisons[key] = dict(
                path=key + "/compare", flagged_targets=0, flags_enabled=True
            )
            comparison = site / key / "compare"
            comparison.mkdir(exist_ok=True)
            (comparison / "index.html").write_text("<h1>Comparison</h1>")
    write_landing(site, entries, "build-anatomy/build-anatomy", comparisons=comparisons)
    manual = build(root / "manual-output", base)
    install(site, manual, base)
    thread = Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        yield base
    finally:
        server.shutdown()
        server.server_close()
        thread.join()


@pytest.mark.parametrize("width", [390, 1440], ids=["mobile", "desktop"])
def test_documentation_journey(browser, documentation_url, width):
    page = browser.new_page(viewport={"width": width, "height": 1000})
    try:
        page.route(
            "**/*",
            lambda route: (
                route.continue_()
                if route.request.url.startswith(documentation_url)
                else route.abort()
            ),
        )
        page.goto(documentation_url)
        expect(page.locator(".project-grid")).to_have_count(4)
        expect(page.locator(".project-card")).to_have_count(12)
        assert page.evaluate("document.documentElement.scrollWidth <= innerWidth")
        if width == 1440:
            for grid in page.locator(".project-grid").all():
                assert (
                    grid.evaluate(
                        "e => getComputedStyle(e).gridTemplateColumns.split(' ').length"
                    )
                    == 3
                )
        page.locator(".pr-card").click()
        expect(page.get_by_role("heading", level=1)).to_have_text("Example report")
        page.get_by_role("link", name="All projects").click()
        page.get_by_role("navigation", name="Main navigation").get_by_role(
            "link", name="Documentation", exact=True
        ).click()
        expect(page.get_by_role("heading", level=1)).to_have_text(
            "Build Anatomy documentation"
        )
        assert page.url == documentation_url + "docs/"
        page.goto(documentation_url)
        page.get_by_role("link", name="Analyze your build", exact=True).click()
        expect(page.get_by_role("heading", level=1)).to_have_text(
            "Generate your first report"
        )
        assert page.url == documentation_url + "docs/getting-started/quickstart/"
        page.locator("article").get_by_role(
            "link", name="Understanding reports", exact=True
        ).click()
        page.locator("article").get_by_role(
            "link", name="timing and parallelism", exact=True
        ).click()
        page.locator("article").get_by_role(
            "link", name="native report", exact=True
        ).click()
        expect(page.get_by_role("heading", level=1)).to_have_text("Example report")
        page.get_by_role("link", name="All projects").click()
        page.goto(documentation_url + "docs/guides/portable-archives/")
        expect(page.get_by_role("heading", level=1)).to_have_text("Portable archives")
        page.get_by_title("Switch to dark mode", exact=True).click()
        expect(page.locator("body")).to_have_attribute("data-md-color-scheme", "slate")
        page.get_by_title("Switch to light mode", exact=True).click()
        expect(page.locator("body")).to_have_attribute(
            "data-md-color-scheme", "default"
        )
        assert page.evaluate("document.documentElement.scrollWidth <= innerWidth")
        # The desktop button's CSS shortcut hint contributes to its accessible
        # name ("Search Ctrl+K" or "Search ⌘K"); mobile has just "Search".
        page.get_by_role("button", name=re.compile(r"^Search\b")).click()
        page.get_by_role("combobox", name="Search", exact=True).fill("rebuild exposure")
        # Assert a search result, not a sidebar link that was already present.
        expect(
            page.get_by_role("listbox", name="Search results")
            .get_by_role("option")
            .filter(has_text="Header")
            .first
        ).to_be_visible(timeout=15000)
    finally:
        page.close()
