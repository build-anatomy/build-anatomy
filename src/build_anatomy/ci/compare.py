"""Static, sortable comparison pages; no server or CDN is needed to view them."""

from __future__ import annotations

from collections import Counter
from html import escape
import json
from pathlib import Path
import re
import shutil

from build_anatomy.report import target_label

STYLE = """
:root { color-scheme: light; font-family: system-ui, sans-serif; color: #233346; background: #f3f6fa; }
body { max-width: 1500px; margin: 2rem auto; padding: 0 1.5rem; }
a { color: #145da0; } h1 { margin-bottom: .4rem; } h2 { margin-top: 2rem; }
article { background: white; border: 1px solid #dce4ec; border-radius: 12px; padding: 1.5rem; }
.scroll { overflow-x: auto; } table { border-collapse: collapse; width: 100%; font-size: .9rem; }
th, td { padding: .6rem; border-bottom: 1px solid #e3eaf0; text-align: right; }
th:first-child, td:first-child { text-align: left; min-width: 18rem; }
th { background: #eaf1f8; cursor: pointer; white-space: normal; }
code { overflow-wrap: anywhere; white-space: normal; }
.note { border-left: 4px solid #2687b5; background: #edf7fc; padding: .8rem 1rem; }
.warning { border-color: #b66e00; background: #fff6e5; }
.report-sort-indicator { margin-left: .4rem; }
.impact-evidence { text-align: left; font-size: .8rem; margin-top: .4rem; }
details > summary { cursor: pointer; }
.fine-print { color: #52647e; font-size: .85rem; }
"""


def page(
    title: str,
    body: str,
    *,
    extra_css: str = "",
    article_class: str = "",
    show_title: bool = True,
) -> str:
    return (
        f'<!doctype html><html lang="en"><head><meta charset="utf-8">'
        f'<meta name="viewport" content="width=device-width, initial-scale=1">'
        f"<title>{escape(title)}</title><style>{STYLE}{extra_css}</style></head>"
        f'<body><article class="{escape(article_class, quote=True)}">'
        + (f"<h1>{escape(title)}</h1>" if show_title else "")
        + f"{body}</article>"
        '<script src="assets/tablesort.js"></script>'
        '<script src="assets/report-tables.js"></script></body></html>'
    )


def number(value: float | None, metric: str = "") -> str:
    # Round only the display; comparisons and JSON retain the raw measurements.
    precision = 0 if metric in {"peak_process_rss_bytes", "measured_targets"} else 1
    return "—" if value is None else f"{value:.{precision}f}"


def cells(
    base, head, scale=1, *, metric="", show_change=True, absolute_change=False
) -> str:
    delta = (
        (head / base - 1) * 100
        if show_change and base not in (0, None) and head is not None
        else None
    )
    if absolute_change:
        change = (
            (head - base) / scale
            if show_change and head is not None and base is not None
            else None
        )
        display = (
            "—"
            if change is None
            else f"{change:+.{0 if metric == 'peak_process_rss_bytes' else 1}f}"
        )
        if delta is not None:
            display += f" ({delta:+.1f}%)"
        magnitude = "" if change is None else str(abs(change))
        return (
            f"<td>{number(base / scale if base is not None else None, metric)}</td>"
            f"<td>{number(head / scale if head is not None else None, metric)}</td>"
            f'<td data-sort="{magnitude}">{display}</td>'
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
    omit_changes: tuple[str, ...] = (),
) -> str:
    rows = [
        f"<tr><td>{escape(label)}</td>{cells(base.get(key), head.get(key), scale, metric=key, show_change=key not in omit_changes)}</tr>"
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
    order_by: str | None = None,
    minimum: float = 0,
    match_python_versions: bool = False,
    change_order: bool = False,
    absolute_changes: bool = False,
    evidence: dict | None = None,
) -> str:
    def identity(name):
        # Cached dev reports can use a different CPython version. Ignore only
        # that version tag, retaining the module, source, platform and ABI flags.
        # Genuine source moves/splits are still separate added/removed targets.
        return (
            re.sub(r"\.cpython-\d+(?=-)", ".cpython", name)
            if match_python_versions
            else name
        )

    # Never collapse two targets within a build onto the same normalized name.
    ambiguous = {
        name
        for records in (base, head)
        for name, count in Counter(identity(r[key]) for r in records).items()
        if count > 1
    }
    left, right = (
        {
            identity(r[key]) if identity(r[key]) not in ambiguous else r[key]: r
            for r in records
        }
        for records in (base, head)
    )

    def largest(name):
        return max(
            left.get(name, {}).get(order_by) or 0,
            right.get(name, {}).get(order_by) or 0,
        )

    names = left.keys() | right.keys()
    if order_by:
        # Include a target that is slow on either side, including removals and
        # improvements that bring its duration below the display threshold.
        names = sorted(
            (n for n in names if largest(n) >= minimum), key=lambda n: (-largest(n), n)
        )
    else:
        names = sorted(names)
    if change_order:

        def magnitude(name):
            a, b = left.get(name, {}), right.get(name, {})
            field = order_by
            if field == "cpu_s" and (
                (a and a.get(field) is None) or (b and b.get(field) is None)
            ):
                field = "duration"
            av, bv = a.get(field), b.get(field)
            if av is None or bv is None:
                return max(av or 0, bv or 0)
            return abs(bv - av)

        names = sorted(names, key=lambda n: (-magnitude(n), n))
    rows = []
    for name in names:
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
                absolute_change=absolute_changes,
            )
            for field, _, scale in fields
        )
        a, b = left.get(name, {}).get(key), right.get(name, {}).get(key)
        tooltip = f"{labels[0]}: {a}\n{labels[1]}: {b}" if a and b and a != b else None
        why = ""
        if evidence is not None:
            grouped = {
                kind: sorted(
                    set(evidence.get(a, {}).get(kind, []))
                    | set(evidence.get(b, {}).get(kind, []))
                )
                for kind in ("inputs", "configuration", "observed", "direct_inputs")
            }
            why = '<details class="impact-evidence"><summary>Why selected</summary>'
            for kind, description in (
                (
                    "inputs",
                    "Changed input dependencies (including transitive consumers)",
                ),
                ("direct_inputs", "Inputs recorded on this command"),
                ("observed", "Observed build changes"),
                ("configuration", "Possible build-configuration effects"),
            ):
                if grouped[kind]:
                    why += (
                        f"<p>{description}</p><ul>"
                        + "".join(
                            f"<li>{target_label(path)}</li>" for path in grouped[kind]
                        )
                        + "</ul>"
                    )
            why += "</details>"
        name = b if b is not None else a
        assert name is not None  # The row comes from at least one side.
        rows.append(
            f"<tr><td>{target_label(name, full_path=tooltip)}{status}{why}</td>{values}</tr>"
        )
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
    from importlib.resources import files
    from .comparison_model import make_model
    from .pr_page import render
    from .wheel_comparison import render_wheels

    destination.mkdir(parents=True, exist_ok=True)
    copy_assets(destination)
    model = make_model(metadata, results)
    assets = files("build_anatomy").joinpath("assets")
    title = f"{metadata['repository']} #{metadata['pr']} · {metadata['architecture']}"
    # The shared page/table helpers still serve release/dev comparisons. The
    # PR renderer owns its header and styles without changing those callers.
    html = page(
        title,
        render(
            metadata,
            results,
            model,
            render_wheels(destination, results, comparable=model["wheel_comparable"]),
        ),
        extra_css=assets.joinpath("report.css").read_text()
        + assets.joinpath("pr-comparison.css").read_text(),
        article_class="md-typeset pr-comparison",
        show_title=False,
    )
    html = html.replace(
        "</body>", '<script src="assets/pr-comparison.js"></script></body>'
    )
    (destination / "assets/logo.svg").write_bytes(
        assets.joinpath("logo.svg").read_bytes()
    )
    (destination / "assets/pr-comparison.js").write_text(
        assets.joinpath("pr-comparison.js").read_text()
    )
    (destination / "index.html").write_text(html)
    (destination / "impact.json").write_text(
        json.dumps(model["impact"], indent=2) + "\n"
    )
    (destination / "report-manifest.json").write_text(
        json.dumps(metadata, indent=2) + "\n"
    )
    (destination / "comparison.json").write_text(
        json.dumps({"metadata": metadata, "results": results}, indent=2) + "\n"
    )
