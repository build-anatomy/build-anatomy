"""One-file offline wheel reports, without invoking the build-site renderer."""

from __future__ import annotations

from html import escape
from importlib.resources import files
import json
from typing import Any

from .wheel_analysis import CATEGORIES, inspect_wheel
from .wheel_compare import compare_wheels
from .wheel_observations import WheelObservation


def _html_data(value: Any) -> Any:
    # JavaScript numbers cannot represent every declared ZIP64 size exactly.
    # The UI uses BigInt for accounting and numbers only for chart coordinates.
    if isinstance(value, int) and not isinstance(value, bool):
        return str(value)
    if isinstance(value, dict):
        return {k: _html_data(v) for k, v in value.items()}
    if isinstance(value, (tuple, list)):
        return [_html_data(v) for v in value]
    return value


def render_wheel_report(
    baseline: WheelObservation,
    candidate: WheelObservation | None = None,
    *,
    top: int = 10,
    binary_analysis: dict | None = None,
) -> str:
    comparing = candidate is not None
    title = "Wheel comparison" if comparing else "Wheel contents"
    data = compare_wheels(baseline, candidate) if candidate else inspect_wheel(baseline)
    if candidate:
        # Retain logical package paths for directory drill-down. These are an
        # alternative view of the same observations, never additional payload.
        data["directories"] = {
            side: [
                dict(
                    path=row["package_path"],
                    compressed_bytes=row["compressed_bytes"],
                    uncompressed_bytes=row["uncompressed_bytes"],
                )
                for row in inspect_wheel(wheel)["files"]
            ]
            for side, wheel in (("baseline", baseline), ("candidate", candidate))
        }
    data.update(
        mode="compare" if comparing else "inspect", top=top, category_labels=CATEGORIES
    )
    from .analyzers.presentation import render_panel

    if binary_analysis is not None:
        data["binary_links"] = binary_analysis.get("links", {})
    binary_panel = render_panel(binary_analysis)
    identities = []
    for label, wheel in [
        ("Baseline" if comparing else "Wheel", baseline),
        ("Candidate", candidate),
    ]:
        if wheel is None:
            continue
        date = (
            f'<time datetime="{escape(wheel.latest_member_date)}">{escape(wheel.latest_member_date)}</time>'
            if wheel.latest_member_date
            else "unavailable"
        )
        identities.append(
            f'<section class="identity"><h2>{label}</h2><p>{escape(wheel.filename)}</p><p class="muted">Total size: {wheel.archive_bytes / 1_000_000:,.1f} MB</p><p class="muted">Creation date: {date}</p><p class="muted digest" tabindex="0">SHA-256: {escape(wheel.sha256 or "Unavailable")}</p></section>'
        )
    if comparing:
        counts = data["counts"]
        inventory_note = f'<p class="muted">Files: {counts["added"]:,} added · {counts["removed"]:,} removed · {counts["paired"]:,} paired.</p><details><summary>Gross changes before cancellation</summary><p id="gross-changes"></p></details>'
        view_control = '<div class="field"><label for="view">View</label><select id="view"><option value="overview">Overview</option><option value="files">Files</option><option value="packages">Directories</option></select></div>'
    else:
        inventory_note = ""
        view_control = ""
    warnings = "".join(f'<p class="notice">{escape(w)}</p>' for w in data["warnings"])
    payload = (
        json.dumps(_html_data(data), ensure_ascii=True)
        .replace("<", "\\u003c")
        .replace(">", "\\u003e")
        .replace("&", "\\u0026")
    )
    assets = files("build_anatomy").joinpath("assets")
    css = assets.joinpath("wheel-report.css").read_text()
    js = assets.joinpath("wheel-report.js").read_text()
    logo = assets.joinpath("logo.svg").read_text()
    return f"""<!doctype html>
<html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>{title} · Build Anatomy</title><style>{css}</style></head>
<body><header>{logo}<span>Build Anatomy</span><span class="muted">Offline wheel analysis</span></header>
<main><h1>{title}</h1><div class="identities">{"".join(identities)}</div>{warnings}
<div class="controls"><div class="field"><label for="metric">Metric</label><select id="metric"><option value="compressed_bytes">Wheel (compressed)</option><option value="uncompressed_bytes">On disk (unpacked)</option></select></div>
{view_control}</div>
<p id="total-size" class="size-summary" aria-live="polite"></p>
<section id="category-section"><h2>Categories</h2><div class="table-scroll" tabindex="0" aria-label="Category sizes and file counts"><table><thead><tr><th scope="col">Category</th><th scope="col">Files</th><th scope="col">Size (kB)</th></tr></thead><tbody id="categories"></tbody><tfoot id="category-total"></tfoot></table></div></section>
<section><h2 id="chart-title">Directory breakdown (kB)</h2><nav id="breadcrumbs" aria-label="Directory breadcrumbs"></nav><div id="chart"></div><p id="chart-note" class="muted"></p></section>
<p id="overhead" class="notice"></p>
<section><h2>Inventory and changes</h2>{inventory_note}<div class="controls"><label>Filter <input id="filter" type="search" placeholder="Path or category"></label><label id="native-label"><input id="native" type="checkbox"> Native files only</label></div>
<p id="table-count" role="status" aria-live="polite"></p><div class="table-scroll" tabindex="0" aria-label="Wheel data table"><table><thead id="table-head"></thead><tbody id="table-body"></tbody></table></div>
<div class="controls"><button id="previous">Previous page</button><span id="page-count"></span><button id="next">Next page</button></div></section>
{binary_panel}
<noscript><p>Enable JavaScript for the local interactive breakdown and file table. No network connection is needed.</p></noscript>
<footer class="muted"><p>Sizes rounded to whole kB (1,000 bytes); sorting and JSON retain exact byte counts. Small changes may round to zero.</p><p>Creation dates use the latest recorded ZIP file dates, not verified build dates; reproducible builds may normalize them.</p><p>Declared ZIP sizes, without extracting or validating payloads. Unpacked payload excludes installer-created bytecode, scripts and filesystem overhead. Equal sizes do not establish equal contents.</p></footer>
</main><script id="wheel-data" type="application/json">{payload}</script><script>{js}</script></body></html>"""
