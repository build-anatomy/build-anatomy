"""Shared test fixtures; browser support is optional."""

import os

import pytest

pytest_plugins = ["tests.browser_fixtures"]


def pytest_addoption(parser):
    parser.addoption(
        "--run-pr-build",
        action="store_true",
        help="Build a complete PR comparison using Docker and the pinned manylinux image",
    )
    parser.addoption(
        "--run-accessibility",
        action="store_true",
        help="Require the generated-report accessibility scans",
    )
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


def pytest_collection_modifyitems(config, items):
    if not config.getoption("--run-accessibility"):
        skip = pytest.mark.skip(reason="Run the explicit test-accessibility task")
        for item in items:
            if item.path.name == "test_accessibility_browser.py":
                item.add_marker(skip)


def pytest_sessionfinish(session, exitstatus):
    if session.config.getoption("--run-accessibility"):
        from tests.accessibility import REQUIRED_STATES

        completed = getattr(session.config, "accessibility_scans", set())
        missing = REQUIRED_STATES - completed
        if missing:
            session.exitstatus = pytest.ExitCode.TESTS_FAILED
            session.config.accessibility_missing = sorted(missing)


def pytest_terminal_summary(terminalreporter, exitstatus, config):
    if config.getoption("--run-accessibility"):
        terminalreporter.write_sep("=", "Accessibility coverage")
        terminalreporter.write_line(
            "Completed: "
            + ", ".join(sorted(getattr(config, "accessibility_scans", set())))
        )
        if missing := getattr(config, "accessibility_missing", []):
            terminalreporter.write_line(
                "MISSING required scans: " + ", ".join(missing), red=True
            )
        for label, notes in getattr(config, "accessibility_reviews", []):
            terminalreporter.write_line(f"Manual review — {label}: {notes}")
