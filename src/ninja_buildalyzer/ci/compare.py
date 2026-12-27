"""Static, sortable comparison pages; no server or CDN is needed to view them."""

from __future__ import annotations

from html import escape
import json
from pathlib import Path
import shutil

from ninja_buildalyzer.report import target_label

STYLE = """
:root { color-scheme: light; font-family: system-ui, sans-serif; color: #233346; background: #f3f6fa; }
body { max-width: 1500px; margin: 2rem auto; padding: 0 1.5rem; }
a { color: #145da0; } h1 { margin-bottom: .4rem; } h2 { margin-top: 2rem; }
article { background: white; border: 1px solid #dce4ec; border-radius: 12px; padding: 1.5rem; }
.scroll { overflow-x: auto; } table { border-collapse: collapse; width: 100%; font-size: .9rem; }
th, td { padding: .6rem; border-bottom: 1px solid #e3eaf0; text-align: right; }
th:first-child, td:first-child { text-align: left; min-width: 18rem; }
th { background: #eaf1f8; cursor: pointer; white-space: nowrap; }
code { overflow-wrap: anywhere; white-space: normal; }
.note { border-left: 4px solid #2687b5; background: #edf7fc; padding: .8rem 1rem; }
.warning { border-color: #b66e00; background: #fff6e5; }
.report-sort-indicator { margin-left: .4rem; }
"""


def page(title: str, body: str, *, extra_css: str = "") -> str:
    return (
        f'<!doctype html><html lang="en"><head><meta charset="utf-8">'
        f'<meta name="viewport" content="width=device-width, initial-scale=1">'
        f"<title>{escape(title)}</title><style>{STYLE}{extra_css}</style></head>"
        f"<body><article><h1>{escape(title)}</h1>{body}</article>"
        '<script src="assets/tablesort.js"></script>'
        '<script src="assets/report-tables.js"></script></body></html>'
    )


def number(value: float | None, metric: str = "") -> str:
    # Round only the display; comparisons and JSON retain the raw measurements.
    precision = 0 if metric in {"peak_process_rss_bytes", "measured_targets"} else 1
    return "—" if value is None else f"{value:.{precision}f}"


def cells(base, head, scale=1, *, metric="") -> str:
    delta = (
        (head / base - 1) * 100 if base not in (0, None) and head is not None else None
    )
    return "".join(
        f"<td>{value}</td>"
        for value in (
            number(base / scale if base is not None else None, metric),
            number(head / scale if head is not None else None, metric),
            "—" if delta is None else f"{delta:+.1f}%",
        )
    )


def table(headers: list[str], rows: list[str]) -> str:
    header = "<th>Target / metric</th>" + "".join(
        f'<th data-sort-method="report-number">{escape(h)}</th>' for h in headers
    )
    return f'<div class="scroll"><table><thead><tr>{header}</tr></thead><tbody>{"".join(rows)}</tbody></table></div>'


def metric_table(
    base: dict,
    head: dict,
    fields: list[tuple],
    *,
    labels: tuple[str, str] = ("Base", "Head"),
) -> str:
    rows = [
        f"<tr><td>{escape(label)}</td>{cells(base.get(key), head.get(key), scale, metric=key)}</tr>"
        for key, label, scale in fields
    ]
    return table([*labels, "Change"], rows)


def target_table(
    base: list[dict],
    head: list[dict],
    fields: list[tuple],
    key: str,
    *,
    labels: tuple[str, str] = ("Base", "Head"),
) -> str:
    # Match exact build-relative paths. A renamed or newly split target is shown
    # as removed/added, never matched by a potentially ambiguous basename.
    left, right = ({r[key]: r for r in records} for records in (base, head))
    rows = []
    for name in sorted(left.keys() | right.keys()):
        status = (
            " (added)"
            if name not in left
            else " (removed)"
            if name not in right
            else ""
        )
        values = "".join(
            cells(
                left.get(name, {}).get(field),
                right.get(name, {}).get(field),
                scale,
                metric=field,
            )
            for field, _, scale in fields
        )
        rows.append(f"<tr><td>{target_label(name)}{status}</td>{values}</tr>")
    return table(
        [
            f"{label}: {revision}"
            for _, label, _ in fields
            for revision in (*labels, "Change")
        ],
        rows,
    )


def copy_assets(destination: Path) -> None:
    package = Path(__file__).resolve().parents[1]
    assets = destination / "assets"
    assets.mkdir(parents=True, exist_ok=True)
    shutil.copy2(package / "assets/report-tables.js", assets)
    shutil.copy2(package / "_vendor/tablesort/tablesort.js", assets)


def write_comparison(destination: Path, metadata: dict, results: dict) -> None:
    destination.mkdir(parents=True, exist_ok=True)
    copy_assets(destination)
    title = f"{metadata['repository']} #{metadata['pr']} · {metadata['architecture']}"
    body = f'<p>{escape(metadata["title"])}</p><p><a href="{escape(metadata["pr_url"], quote=True)}">Pull request</a>'
    if metadata.get("run_url"):
        body += f' · <a href="{escape(metadata["run_url"], quote=True)}">Workflow and downloadable artifacts</a>'
    body += "</p><p>CPython 3.13 · manylinux_2_28 · release (-O3, no debug) · default Ninja parallelism</p>"
    body += "<ul>"
    for label, result in results.items():
        body += f"<li>{label}: <code>{escape(result['sha'])}</code> — {escape(result['status'])}"
        if result.get("report"):
            body += (
                f' · <a href="{label}/index.html">Full report and Perfetto trace</a>'
            )
        if result.get("error"):
            body += f" · {escape(result['error'])}"
        body += "</li>"
    body += '</ul><p class="note">Base is the merge-base with the PR target branch. Both builds run sequentially on the same runner. '
    body += "One measurement per revision: small differences may be noise. Positive changes mean an increase.</p>"
    complete = all(r["status"] == "success" for r in results.values())
    if not complete:
        body += '<p class="note warning">A build or report failed. Partial reports are linked above; performance comparisons are omitted.</p>'
    else:
        base = results.get("base", {}).get("metrics", {})
        head = results.get("head", {}).get("metrics", {})
        if "base" not in results:
            body += '<p class="note">Baseline disabled. Only head measurements are available.</p>'
        body += "<h2>Key metrics</h2>" + metric_table(
            base,
            head,
            [
                ("duration", "Ninja elapsed time (s)", 1),
                ("cpu_s", "Measured compiler CPU (s)", 1),
                ("measured_targets", "Commands with resource measurements", 1),
                (
                    "peak_process_rss_bytes",
                    "Largest per-command peak process RSS (MiB)",
                    1024**2,
                ),
                ("wheel_size_bytes", "Repaired wheel (MB)", 1_000_000),
            ],
        )
        body += "<p>CPU includes measured compiler/linker invocations only. RSS is the largest process peak within a command, "
        body += "not simultaneous memory use. Extension sizes are build-tree files; wheel size includes repair and compression.</p>"
        body += "<h2>Targets</h2>" + target_table(
            base.get("targets", []),
            head.get("targets", []),
            [
                ("duration", "Duration (s)", 1),
                ("cpu_s", "CPU (s)", 1),
                ("peak_process_rss_bytes", "RSS (MiB)", 1024**2),
            ],
            "name",
        )
        body += "<h2>Extension modules</h2><p>Cumulative time sums the module’s dependencies; shared dependencies appear in multiple modules. Do not sum this column across modules.</p>"
        body += target_table(
            base.get("extensions", []),
            head.get("extensions", []),
            [
                ("cumulative_time", "Cumulative time (s)", 1),
                ("file_size_mb", "File size (MiB)", 1),
            ],
            "path",
        )
    if "base" in results and results["base"].get("dependencies") != results["head"].get(
        "dependencies"
    ):
        body += '<p class="note warning">Resolved dependency versions differ. Inspect the dependency lists before attributing changes solely to the PR.</p>'
    body += '<h2>Build environment</h2><p><a href="comparison.json">Complete measurements and environment metadata (JSON)</a></p>'
    body += f"<p>Container: <code>{escape(metadata['image'])}</code></p>"
    (destination / "index.html").write_text(page(title, body))
    (destination / "report-manifest.json").write_text(
        json.dumps(metadata, indent=2) + "\n"
    )
    (destination / "comparison.json").write_text(
        json.dumps({"metadata": metadata, "results": results}, indent=2) + "\n"
    )
