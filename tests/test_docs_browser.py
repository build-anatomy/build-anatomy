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
    for entry in entries:
        path = site / entry["path"]
        path.mkdir(parents=True, exist_ok=True)
        home = posixpath.relpath("index.html", entry["path"])
        (path / "index.html").write_text(
            f'<h1>Example report</h1><a href="{home}">All projects</a>'
        )
    write_landing(site, entries, "build-anatomy/build-anatomy")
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


@pytest.mark.parametrize("width", [390, 768, 1440])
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
        page.get_by_role("navigation", name="Main navigation").get_by_role(
            "link", name="Documentation", exact=True
        ).click()
        expect(page.get_by_role("heading", level=1)).to_have_text(
            "Understand your build"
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
        page.get_by_role("link", name="Build Anatomy documentation home").click()
        expect(page.locator("body")).to_have_attribute("data-md-color-scheme", "slate")
        page.reload()
        expect(page.locator("body")).to_have_attribute("data-md-color-scheme", "slate")
        page.get_by_title("Switch to light mode", exact=True).click()
        page.goto(documentation_url + "docs/guides/portable-archives/")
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


@pytest.mark.parametrize("width", [390, 768, 1440])
def test_manual_controls(browser, documentation_url, width):
    page = browser.new_page(viewport={"width": width, "height": 1000})
    remote_requests = []
    errors = []

    def local_only(route):
        if route.request.url.startswith(documentation_url):
            route.continue_()
        else:
            remote_requests.append(route.request.url)
            route.abort()

    try:
        page.route("**/*", local_only)
        page.on("pageerror", lambda error: errors.append(str(error)))
        page.goto(documentation_url + "docs/getting-started/installation/")
        for label in ("pip", "Pixi", "uvx"):
            # Zensical's content tabs are native radio labels, not ARIA tabs.
            page.locator(".tabbed-labels label").filter(
                has_text=re.compile(f"^{label}$")
            ).click()
            expect(page.locator(".tabbed-block:visible")).to_contain_text(
                {
                    "pip": "python -m pip",
                    "Pixi": "pixi add",
                    "uvx": "uvx build-anatomy",
                }[label]
            )
        page.context.grant_permissions(["clipboard-read", "clipboard-write"])
        page.get_by_role("button", name="Copy to clipboard", exact=True).first.click()
        assert "uvx build-anatomy --help" in page.evaluate(
            "navigator.clipboard.readText()"
        )
        if width < 960:
            # Zensical replaces the template's drawer label with a button.
            page.get_by_role("button", name="Navigation", exact=True).click()
            navigation = page.get_by_role("navigation", name="Navigation", exact=True)
            navigation.get_by_role("link", name="Quickstart", exact=True).click()
            expect(page.get_by_role("heading", level=1)).to_have_text(
                "Generate your first report"
            )

        # A direct deep link and reload must work independently of the drawer.
        page.goto(documentation_url + "docs/operations/showcase/#release-selection")
        page.reload()
        expect(page.locator("#release-selection")).to_be_visible()
        page.goto(documentation_url + "docs/operations/project-recipes/")
        details = page.locator("article details").first
        summary = details.locator("summary")
        summary.focus()
        expect(summary).to_be_focused()
        page.keyboard.press("Enter")
        expect(details).to_have_attribute("open", "")
        for scheme in ("slate", "default"):
            page.get_by_title(
                "Switch to dark mode" if scheme == "slate" else "Switch to light mode",
                exact=True,
            ).click()
            expect(page.locator("body")).to_have_attribute(
                "data-md-color-scheme", scheme
            )
            assert page.evaluate("document.documentElement.scrollWidth <= innerWidth")
        assert not remote_requests
        assert not errors
    finally:
        page.close()
