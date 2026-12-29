"""Exercise wheel reports directly from file:// with all networking blocked."""

import zipfile

import pytest

pytest.importorskip("playwright.sync_api")
from playwright.sync_api import expect  # noqa: E402

from build_anatomy.wheel_report import render_wheel_report  # noqa: E402
from build_anatomy.wheel_snapshot import load_wheel  # noqa: E402
from tests.test_wheel_standalone import make_wheel  # noqa: E402


@pytest.mark.parametrize("width", [390, 1440])
def test_offline_wheel_views(browser, tmp_path, width):
    hostile = "pkg/<img src=x onerror=alert(1)>.py"
    members = {f"pkg/sub/file{i:04}.py": b"x" * (i + 1) for i in range(1200)}
    members.update({hostile: b"xx", "pkg/empty": b"", "pkg.libs/libdemo.so": b"native"})
    members["pkg-1.dist-info/METADATA"] = b"metadata"
    old = load_wheel(make_wheel(tmp_path / "pkg-1-py3-none-any.whl", members))
    new = load_wheel(
        make_wheel(
            tmp_path / "pkg-2-py3-none-any.whl",
            {**members, "pkg.libs/libdemo.so": b"native" * 100, "pkg/new.py": b"new"},
        )
    )
    page = browser.new_page(viewport={"width": width, "height": 1000})
    requests = []
    errors = []
    dialogs = []

    def offline_only(route):
        # Permit the report itself while rejecting any accidental remote assets.
        if route.request.url.startswith(("http://", "https://")):
            requests.append(route.request.url)
            route.abort()
        else:
            route.continue_()

    page.route("**/*", offline_only)
    page.on("pageerror", lambda error: errors.append(str(error)))
    page.on("dialog", lambda dialog: (dialogs.append(dialog.message), dialog.dismiss()))
    try:
        for mode, other in [("inspect", None), ("compare", new)]:
            report = tmp_path / (mode + ".html")
            report.write_text(render_wheel_report(old, other))
            page.goto(report.as_uri())
            if mode == "inspect":
                expect(page.get_by_label("View", exact=True)).to_have_count(0)
                expect(page.locator("#table-body tr")).to_have_count(100)
                expect(page.locator("#category-total td").nth(1)).to_have_text(
                    f"{len(members):,}"
                )
                expect(page.locator("#categories")).to_contain_text("ZIP overhead")
                category_names = page.locator(
                    "#categories td:first-child"
                ).all_text_contents()[:-1]
                compressed_total = page.locator("#total-size").inner_text()
                page.get_by_label("Native files only").check()
                expect(page.locator("#table-body tr")).to_have_count(1)
                page.get_by_label("Native files only").uncheck()
            else:
                expect(page.get_by_label("View", exact=True)).to_have_value("overview")
                expect(page.locator("#table-body tr").first).to_contain_text(
                    "Total download"
                )
                expect(page.locator("#table-body")).to_contain_text(
                    "Distribution metadata"
                )
                expect(page.get_by_label("Native files only")).to_be_hidden()
            page.get_by_label("Metric", exact=True).select_option("uncompressed_bytes")
            if mode == "inspect":
                expect(page.locator("#total-size")).not_to_have_text(compressed_total)
                assert (
                    page.locator("#categories td:first-child").all_text_contents()
                    == category_names
                )
                expect(page.locator("#categories")).not_to_contain_text("ZIP overhead")
            else:
                expect(page.locator("#table-body tr").first).to_contain_text(
                    "Total unpacked payload"
                )
                page.get_by_label("View", exact=True).select_option("packages")
            # Both the inspection bars and comparison directory table support
            # navigation into the directories responsible for the size change.
            page.get_by_role(
                "button", name="Open directory pkg", exact=True
            ).first.click()
            expect(
                page.get_by_role("navigation", name="Directory breadcrumbs")
            ).to_contain_text("pkg")
            if mode == "inspect":
                page.get_by_role(
                    "button", name="Open directory pkg/sub", exact=True
                ).click()
                expect(page.locator("#chart")).to_contain_text("Other 1190 entries")
                expect(page.locator("#chart .bar-row")).to_have_count(11)
                page.get_by_role(
                    "button", name="Show file pkg/sub/file1199.py", exact=True
                ).click()
                expect(page.locator("#table-body tr")).to_have_count(1)
                page.get_by_label("Filter", exact=True).clear()
            page.get_by_role("button", name="Wheel root", exact=True).click()
            if mode == "compare":
                page.get_by_label("View", exact=True).select_option("files")
            page.get_by_role("button", name="Name", exact=True).click()
            page.get_by_role("button", name="Next page", exact=True).click()
            expect(page.locator("#page-count")).to_have_text("Page 2 of 13")
            page.get_by_label("Filter", exact=True).fill("<img")
            expect(page.locator("#table-body tr")).to_have_count(1)
            expect(page.locator("#table-body")).to_contain_text(hostile)
            assert page.locator("#table-body img").count() == 0
            page.get_by_label("Filter", exact=True).fill("pkg/empty")
            expect(page.locator("#table-body")).to_contain_text("0")
            assert page.evaluate("document.documentElement.scrollWidth <= innerWidth")
        empty = tmp_path / "empty.whl"
        with zipfile.ZipFile(empty, "w"):
            pass
        report = tmp_path / "empty.html"
        report.write_text(render_wheel_report(load_wheel(empty)))
        page.goto(report.as_uri())
        expect(page.locator("#chart")).to_contain_text("No nonzero payload")
        assert not requests and not errors and not dialogs
    finally:
        page.close()


@pytest.mark.parametrize("width", [390, 1440])
def test_elf_inspection_comparison_and_safe_labels(browser, tmp_path, width):
    from build_anatomy.analyzers.bloaty import Config, SECTION_KEY
    from build_anatomy.analyzers.evidence import make_wheel_evidence
    from build_anatomy.analyzers.comparison import encode_delta, comparison_view
    from build_anatomy.analyzers.presentation import wheel_view
    from tests.test_bloaty_evidence import extension

    hostile = "pkg/<img src=x onerror=alert(1)>.so"
    observation = load_wheel(
        make_wheel(tmp_path / "sample.whl", {hostile: b"a" * 1000})
    )
    ext = extension(1000)
    ext[SECTION_KEY]["data"]["rows"][0]["label"] = (
        "</script><img src=x onerror=alert(2)>"
    )
    evidence = make_wheel_evidence(
        observation, [dict(path=hostile, file_bytes=1000, extensions=ext)], Config(), 0
    )
    page = browser.new_page(viewport={"width": width, "height": 950})
    errors, dialogs = [], []
    page.on("pageerror", lambda e: errors.append(str(e)))
    page.on("dialog", lambda d: (dialogs.append(d.message), d.dismiss()))
    try:
        for name, candidate, model in (
            ("inspect", None, wheel_view(evidence)),
            (
                "compare",
                observation,
                comparison_view(
                    encode_delta(observation, observation, evidence, evidence)
                ),
            ),
        ):
            path = tmp_path / (name + ".html")
            path.write_text(
                render_wheel_report(observation, candidate, binary_analysis=model)
            )
            page.goto(path.as_uri())
            section = page.locator('[data-elf="sections"]')
            expect(section).to_contain_text("</script><img")
            assert section.locator("img").count() == 0
            page.get_by_label("ELF metric").select_option("vm_bytes")
            expect(section).to_contain_text(".bss")
            page.get_by_label("Find binary").fill("<img")
            expect(page.locator('[data-elf="binaries"]')).to_contain_text(hostile)
            if candidate:
                # Self-comparison must display deltas, not the candidate's sizes.
                assert set(
                    section.locator("tbody td:nth-child(2)").all_text_contents()
                ) == {"0"}
                expect(page.locator('[data-elf="overview"]')).to_contain_text(
                    "1 comparable paired binaries"
                )
            else:
                page.get_by_role("link", name="ELF sections", exact=True).click()
                expect(page.locator('[data-elf="selected"]')).to_contain_text(hostile)
            assert page.evaluate("document.documentElement.scrollWidth <= innerWidth")
        assert errors == [] and dialogs == []
    finally:
        page.close()
