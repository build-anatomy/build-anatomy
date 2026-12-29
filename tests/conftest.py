"""Shared test fixtures; browser support is optional."""

import os

import pytest


def pytest_addoption(parser):
    parser.addoption(
        "--run-bloaty",
        action="store_true",
        help="Run real ELF/Bloaty integration checks",
    )


@pytest.fixture(scope="module")
def browser():
    playwright = pytest.importorskip("playwright.sync_api")
    with playwright.sync_playwright() as driver:
        # Allow a preinstalled Chromium when the Playwright download host is
        # unavailable. CI uses Playwright's matching browser by default.
        browser = driver.chromium.launch(
            executable_path=os.environ.get("BUILD_ANATOMY_CHROMIUM"),
        )
        yield browser
        browser.close()
