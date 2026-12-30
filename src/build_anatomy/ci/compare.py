"""Static, sortable comparison pages; no server or CDN is needed to view them."""

from __future__ import annotations

from collections import Counter
from datetime import datetime, timezone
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
    destination.mkdir(parents=True, exist_ok=True)
    copy_assets(destination)
    title = f"{metadata['repository']} #{metadata['pr']} · {metadata['architecture']}"
    origin = results.get("base", {}).get("origin", {})
    reused = origin.get("kind") == "published-dev"
    target = metadata.get("target_ref", "main")
    merged = bool(metadata.get("tested_merge_sha"))
    labels = (
        (f"{origin['branch']} (cached)", f"{target} + PR" if merged else "Head")
        if reused
        else (target, f"{target} + PR")
        if merged
        else ("Merge-base", "Head")
    )
    body = f'<p>{escape(metadata["title"])}</p><p><a href="{escape(metadata["pr_url"], quote=True)}">Pull request</a>'
    if metadata.get("run_url"):
        body += f' · <a href="{escape(metadata["run_url"], quote=True)}">Workflow and downloadable artifacts</a>'
    body += "</p><p>PR build: CPython 3.13 · manylinux_2_28 · release (-O3, no debug) · default Ninja parallelism</p>"
    body += "<ul>"
    for label, result in results.items():
        display_label = labels[0] if label == "base" else labels[1]
        revision = escape(result["sha"], quote=True)
        body += f'<li>{escape(display_label)}: <a href="https://github.com/{escape(metadata["repository"], quote=True)}/commit/{revision}"><code>{revision[:12]}</code></a> — {escape(result["status"])}'
        if label == "base" and reused:
            body += f' · <a href="{escape(origin["report_url"], quote=True)}">Latest development report</a>'
        elif result.get("report"):
            body += (
                f' · <a href="{label}/index.html">Full report and Perfetto trace</a>'
            )
        if result.get("error"):
            body += f" · {escape(result['error'])}"
        body += "</li>"
    body += "</ul>"
    if reused:
        resolved_at = (
            datetime.fromisoformat(origin["resolved_at"])
            .astimezone(timezone.utc)
            .strftime("%Y-%m-%d %H:%M UTC")
        )
        body += f'<p class="note warning">Baseline reuses the published <strong>{escape(origin["branch"])}</strong> build resolved at {resolved_at}; it was not rebuilt at the PR target tip. '
        body += "No baseline was rebuilt. This is an approximate comparison: separate runs can differ in Python/compiler versions, dependencies, runner hardware, and intervening branch changes (recorded environments below). The baseline snapshot is preserved in the JSON.</p>"
    elif "base" in results and merged:
        body += '<p class="note">Comparison of the target branch tip with the verified PR merge. Both builds run sequentially on the same runner.</p>'
    elif "base" in results:
        body += '<p class="note">Legacy comparison: base is the merge-base with the PR target branch; candidate is the raw PR head. Both builds run sequentially on the same runner.</p>'
    else:
        message = metadata.get(
            "baseline_note",
            "No baseline measurements are available. Only head measurements are shown.",
        )
        body += f'<p class="note">{escape(message)}</p>'
    body += '<p class="fine-print">'
    body += "One measurement per revision: small differences may be noise. Positive changes mean an increase.</p>"
    complete = all(r["status"] == "success" for r in results.values())
    if not complete:
        body += '<p class="note warning">A build or report failed. Partial reports are linked above; performance comparisons are omitted.</p>'
    else:
        base = results.get("base", {}).get("metrics", {})
        head = results.get("head", {}).get("metrics", {})
        # Published package wheels have not passed through auditwheel, unlike
        # the PR wheel. Keep both sizes visible but do not imply a size change.
        different_wheels = reused and (
            results["base"]["metadata"].get("wheel_repaired", False)
            != results["head"].get("wheel_repaired", True)
        )
        from ..impact_page import render_impact

        impact_metadata = dict(metadata)
        if reused and not (
            metadata.get("diff_base_sha") == results["base"]["sha"]
            and metadata.get("diff_head_sha") == results.get("head", {}).get("sha")
        ):
            impact_metadata.pop("changed_files", None)
            body += '<p class="note warning">PR attribution is unavailable: the captured diff does not describe the cached baseline and candidate pair.</p>'
        focused, impact = render_impact(impact_metadata, base, head, labels, reused)
        body += focused
        (destination / "impact.json").write_text(json.dumps(impact, indent=2) + "\n")
        body += '<p><a href="impact.json">Changed-file impact evidence (JSON)</a></p>'
        body += "<h2>Whole-build metrics</h2>" + metric_table(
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
                ("wheel_size_bytes", "Wheel size (MB)", 1_000_000),
            ],
            labels=labels,
            omit_changes=("wheel_size_bytes",) if different_wheels else (),
        )
        body += "<p>CPU includes measured compiler/linker invocations only. RSS is the largest process peak within a command, "
        body += "not simultaneous memory use. Extension sizes are build-tree files.</p>"
        if different_wheels:
            body += '<p class="fine-print">The cached wheel size is before repair; the PR wheel size includes auditwheel repair and bundled libraries. Their percentage change is omitted.</p>'
        has_focus = impact["status"] != "unavailable"
        if has_focus:
            body += '<details id="all-targets"><summary>All targets and extensions (including those without a recorded link to this PR)</summary>'
        body += '<h2>Targets</h2><p class="fine-print">Showing targets taking at least 1 second in either build, ordered by largest duration across the two builds. All targets remain in the full reports and JSON.</p>'
        if reused:
            body += '<p class="fine-print">Targets and extension modules are matched by build-relative path, ignoring only the CPython version tag. Hover over a matched name to see both original paths.</p>'
        body += target_table(
            base.get("targets", []),
            head.get("targets", []),
            [
                ("duration", "Duration (s)", 1),
                ("cpu_s", "CPU (s)", 1),
                ("peak_process_rss_bytes", "RSS (MiB)", 1024**2),
            ],
            "name",
            labels=labels,
            order_by="duration",
            minimum=1,
            match_python_versions=reused,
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
            labels=labels,
            order_by="cumulative_time",
            match_python_versions=reused,
        )
        if has_focus:
            body += "</details>"
        from ..header_page import render_header_comparison

        body += render_header_comparison(
            base.get("header_exposure"),
            head.get("header_exposure"),
            match_python_versions=reused,
        )
    if "base" in results and results["base"].get("dependencies") != results["head"].get(
        "dependencies"
    ):
        body += '<p class="note warning">Resolved dependency versions differ. Inspect the dependency lists before attributing changes solely to the PR.</p>'
    body += '<h2>Build environment</h2><p><a href="comparison.json">Complete measurements and environment metadata (JSON)</a></p>'
    body += f"<p>Container: <code>{escape(metadata['image'])}</code></p>"
    if reused:
        base_env = results["base"]["metadata"]["environment"]
        head_env = results.get("head", {})
        rows = []
        for key, label in (
            ("python", "Python"),
            ("compilers", "Compilers"),
            ("cpu_count", "CPU count"),
            ("setup_args", "Meson options"),
        ):
            values = [
                json.dumps(env.get(key, "Unknown"), ensure_ascii=False)
                for env in (base_env, head_env)
            ]
            rows.append(
                f"<tr><td>{label}</td>"
                + "".join(f"<td>{escape(v)}</td>" for v in values)
                + "</tr>"
            )
        body += table(list(labels), rows)
    (destination / "index.html").write_text(page(title, body))
    (destination / "report-manifest.json").write_text(
        json.dumps(metadata, indent=2) + "\n"
    )
    (destination / "comparison.json").write_text(
        json.dumps({"metadata": metadata, "results": results}, indent=2) + "\n"
    )
