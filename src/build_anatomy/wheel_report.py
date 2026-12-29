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
        identity = wheel.identity
        details = (
            f"{identity.distribution} {identity.version} · build {identity.build_tag or 'none'} · "
            + ", ".join(identity.tags)
            if identity
            else "Unknown filename identity"
        )
        identities.append(
            f'<section class="identity"><h2>{label}</h2><p>{escape(wheel.filename)}</p><p>{escape(details)}</p><details><summary>Archive SHA-256</summary><code>{escape(wheel.sha256 or "Unavailable")}</code></details></section>'
        )
    if comparing:
        summary = data["summary"]
        cards = "".join(
            f'<section class="card"><h2>{label}</h2><strong>{summary[key]["delta"]:+,} bytes</strong><p>{summary[key]["baseline"]:,} → {summary[key]["candidate"]:,}</p><p>Gross growth +{summary[key]["growth"]:,} · shrinkage -{summary[key]["shrinkage"]:,}</p></section>'
            for key, label in [
                ("archive_bytes", "Download change"),
                ("uncompressed_bytes", "Unpacked payload change"),
            ]
        )
        cards += f'<section class="card"><h2>Files</h2><strong>+{data["counts"]["added"]} / −{data["counts"]["removed"]}</strong><p>Added / removed · {data["counts"]["paired"]} paired</p></section>'
    else:
        totals = data["totals"]
        cards = "".join(
            f'<section class="card"><h2>{label}</h2><strong>{totals[key]:,}{unit}</strong></section>'
            for key, label, unit in [
                ("archive_bytes", "Download", " bytes"),
                ("uncompressed_bytes", "Unpacked payload", " bytes"),
                ("file_count", "Files", ""),
            ]
        )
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
<div class="cards">{cards}</div>
<p class="muted">Declared ZIP sizes, without extracting or validating payloads. Unpacked payload excludes installer-created bytecode, scripts and filesystem overhead. Equal sizes do not establish equal contents.</p>
<div class="controls"><div class="field"><label for="metric">Metric</label><select id="metric"><option value="compressed_bytes">Compressed bytes</option><option value="uncompressed_bytes">Unpacked bytes</option></select></div>
<div class="field"><label for="view">View</label><select id="view"><option value="files">Files</option><option value="packages">Packages</option><option value="categories">Categories</option></select></div></div>
<section id="category-section"><h2>Categories</h2><p class="muted">Categories and directories are alternative breakdowns of the same files.</p><div id="categories"></div></section>
<section><h2 id="chart-title">Directory breakdown</h2><nav id="breadcrumbs" aria-label="Directory breadcrumbs"></nav><div id="chart"></div><p id="chart-note" class="muted"></p></section>
<p id="overhead" class="notice"></p>
<section><h2>Inventory and changes</h2><div class="controls"><label>Filter <input id="filter" type="search" placeholder="Path or category"></label><label id="native-label"><input id="native" type="checkbox"> Native files only</label></div>
<p id="table-count" role="status" aria-live="polite"></p><div class="table-scroll" tabindex="0" aria-label="Wheel data table"><table><thead id="table-head"></thead><tbody id="table-body"></tbody></table></div>
<div class="controls"><button id="previous">Previous page</button><span id="page-count"></span><button id="next">Next page</button></div></section>
<noscript><p>Enable JavaScript for the local interactive breakdown and file table. No network connection is needed.</p></noscript>
</main><script id="wheel-data" type="application/json">{payload}</script><script>{js}</script></body></html>"""
