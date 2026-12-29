"""One-file offline wheel reports, without invoking the build-site renderer."""

from __future__ import annotations

from html import escape
from importlib.resources import files
import json
from typing import Any

from .wheel_analysis import CATEGORIES, inspect_wheel
from .wheel_compare import compare_wheels
from .wheel_observations import WheelObservation


def _kilobytes(value: int) -> str:
    """Round only for display; observations and comparisons retain exact bytes."""
    return f"{(abs(value) + 500) // 1000:,}"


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
        cards = ""
        counts = data["counts"]
        inventory_note = f'<p class="muted">Files: {counts["added"]:,} added · {counts["removed"]:,} removed · {counts["paired"]:,} paired.</p><details><summary>Gross changes before cancellation</summary><p id="gross-changes"></p></details>'
        views = '<option value="overview">Overview</option><option value="files">Files</option><option value="packages">Directories</option>'
    else:
        totals = data["totals"]
        cards = (
            '<div class="cards">'
            + "".join(
                f'<section class="card"><h2>{label}</h2><strong>{_kilobytes(totals[key]) if unit else f"{totals[key]:,}"}{unit}</strong></section>'
                for key, label, unit in [
                    ("archive_bytes", "Download", " kB"),
                    ("uncompressed_bytes", "Unpacked payload", " kB"),
                    ("file_count", "Files", ""),
                ]
            )
            + "</div>"
        )
        inventory_note = ""
        views = '<option value="files">Files</option><option value="packages">Directories</option><option value="categories">Categories</option>'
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
{cards}
<div class="controls"><div class="field"><label for="metric">Metric</label><select id="metric"><option value="compressed_bytes">Wheel (compressed)</option><option value="uncompressed_bytes">On disk (unpacked)</option></select></div>
<div class="field"><label for="view">View</label><select id="view">{views}</select></div></div>
<section id="category-section"><h2>Categories (kB)</h2><p class="muted">Categories and directories are alternative breakdowns of the same files.</p><div id="categories"></div></section>
<section><h2 id="chart-title">Directory breakdown</h2><nav id="breadcrumbs" aria-label="Directory breadcrumbs"></nav><div id="chart"></div><p id="chart-note" class="muted"></p></section>
<p id="overhead" class="notice"></p>
<section><h2>Inventory and changes</h2>{inventory_note}<div class="controls"><label>Filter <input id="filter" type="search" placeholder="Path or category"></label><label id="native-label"><input id="native" type="checkbox"> Native files only</label></div>
<p id="table-count" role="status" aria-live="polite"></p><div class="table-scroll" tabindex="0" aria-label="Wheel data table"><table><thead id="table-head"></thead><tbody id="table-body"></tbody></table></div>
<div class="controls"><button id="previous">Previous page</button><span id="page-count"></span><button id="next">Next page</button></div></section>
<noscript><p>Enable JavaScript for the local interactive breakdown and file table. No network connection is needed.</p></noscript>
<footer class="muted"><p>Sizes rounded to whole kB (1,000 bytes); sorting and JSON retain exact byte counts. Small changes may round to zero.</p><p>Creation dates use the latest recorded ZIP file dates, not verified build dates; reproducible builds may normalize them.</p><p>Declared ZIP sizes, without extracting or validating payloads. Unpacked payload excludes installer-created bytecode, scripts and filesystem overhead. Equal sizes do not establish equal contents.</p></footer>
</main><script id="wheel-data" type="application/json">{payload}</script><script>{js}</script></body></html>"""
