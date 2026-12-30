"""Release/development presentation using the shared comparison components."""

from html import escape
import json
from pathlib import Path

from ..comparisons import match_records
from .comparison_model import change, records
from .comparison_page import delta, value, metric_cards, metric_cell
from .landing import report_date

# Keep CPU for individual commands; aggregate rows instead show output size.
COMMAND_FIELDS = (
    ("duration", "Duration change (s)", 1, "s", "time", 1),
    ("cpu_s", "CPU change (s)", 1, "s", "time", 1),
    ("peak_process_rss_bytes", "Peak RSS / change (MiB)", 1024**2, "MiB", "memory", 0),
)
AGGREGATE_FIELDS = (
    ("duration", "Cumulative duration change (s)", 1, "s", "time", 1),
    ("rss", "Peak RSS / change (MiB)", 1024**2, "MiB", "memory", 0),
    ("size", "Build-tree size change (MiB)", 1024**2, "MiB", "size", 1),
)


def command_rows(rows):
    # target_changes has already applied the duration cutoff and eligibility
    # policy. Do not reinterpret absent records as zero-cost commands here.
    from .version_compare import value as measured

    return [
        dict(
            name=r["name"],
            outputs=[r["name"]],
            status=r.get("status", "Matched"),
            flags=r["flags"],
            metrics={
                key: change(measured(r["release"], key), measured(r["dev"], key))
                for key, *_ in COMMAND_FIELDS
            },
        )
        for r in rows
    ]


def aggregate_rows(base, dev, native):
    """Use exact output identities and inclusive peaks, as in PR comparisons."""
    sides = [
        [
            r
            for r in records(m)
            if r["kind"] == ("Native target" if native else "Extension")
        ]
        for m in (base, dev)
    ]
    pairs = match_records(sides[0], sides[1], lambda r: tuple(sorted(r["outputs"])))
    rows = []
    joined = [(a, b, "Matched") for a, b in pairs.matched]
    joined += [
        (
            r["before"][0] if r["before"] else None,
            r["after"][0] if r["after"] else None,
            "Removed" if r["before"] else "Added",
        )
        for r in pairs.unmatched
    ]
    for a, b, status in joined:
        record = b or a
        rows.append(
            dict(
                name=record["name"],
                outputs=record["outputs"],
                status=status,
                flags=[],
                metrics={
                    key: change((a or {}).get(key), (b or {}).get(key))
                    for key, *_ in AGGREGATE_FIELDS
                },
                coverage={
                    "Release": (a or {}).get("rss_coverage"),
                    "Development": (b or {}).get("rss_coverage"),
                },
            )
        )
    rows.sort(
        key=lambda r: (
            -(r["metrics"]["duration"]["percent"])
            if r["metrics"]["duration"]["percent"] is not None
            else float("inf"),
            r["outputs"],
        )
    )
    return rows, pairs.ambiguous


def target_details(row, fields, aggregate):
    name = row["name"] if aggregate else Path(row["name"]).name
    status = (
        f' <span class="badge">({row["status"]})</span>'
        if row["status"] != "Matched"
        else ""
    )
    body = f'<details><summary><span class="target-name">{escape(name)}</span>{status}</summary><dl class="target-values">'
    for key, title, scale, unit, _, precision in fields:
        label = title.replace(" / change", "").replace(" change", "")
        for side, version in (("base", "Release"), ("head", "Development")):
            body += f"<dt>{version} · {escape(label)}</dt><dd>{value(row['metrics'][key][side], scale, unit, precision=precision)}</dd>"
    body += (
        "</dl><p>Output paths</p><ul>"
        + "".join(f"<li><code>{escape(p)}</code></li>" for p in row["outputs"])
        + "</ul>"
    )
    if aggregate:
        body += "<p>Cumulative duration includes prerequisites and overlaps with other targets. RSS is the largest measured process peak among these commands, never a sum.</p>"
        for version, coverage in row["coverage"].items():
            if coverage:
                measured, count = coverage["measured"], coverage["commands"]
                detail = (
                    f"{measured} of {count} commands measured"
                    if measured is not None and count is not None
                    else "measurement coverage unavailable"
                )
                body += f"<p>{version}: {escape(coverage['scope'])}; {detail}.</p>"
    body += "</details>"
    if row["flags"]:
        body += (
            "<small>Flagged: "
            + ", ".join(
                {
                    "duration": "duration",
                    "cpu_s": "CPU",
                    "peak_process_rss_bytes": "RSS",
                }[key]
                for key in row["flags"]
            )
            + "</small>"
        )
    return body


def target_panel(rows, fields, ident, *, aggregate=False, flags_enabled=False):
    body = f'<div data-comparison-panel><div class="comparison-controls"><label>Search {"build targets" if aggregate else "commands"}<input data-comparison-search type="search"></label><div><label for="{ident}-view">View</label><select id="{ident}-view" data-comparison-view><option value="all">All {"targets" if aggregate else "qualifying commands"}</option>'
    if flags_enabled:
        body += '<option value="flagged">Flagged for review</option>'
    body += '<option value="unmatched">Added or removed</option></select></div></div><p data-comparison-count role="status" aria-live="polite"></p>'
    body += f'<div class="scroll" tabindex="0" role="region" aria-label="{"Build target" if aggregate else "Command"} changes"><table id="{ident}" class="comparison-targets"><thead><tr><th scope="col">Target and details</th>'
    body += "".join(
        f'<th scope="col" class="report-metric--{color}" data-sort-method="report-number">{title}</th>'
        for _, title, _, _, color, _ in fields
    )
    body += "</tr></thead><tbody>"
    maxima = {
        key: max((abs(r["metrics"][key]["delta"] or 0) for r in rows), default=0)
        for key, *_ in fields
    }
    for row in rows:
        body += f'<tr data-search="{escape(" ".join([row["name"], *row["outputs"]]), quote=True)}" data-flagged="{str(bool(row["flags"])).lower()}" data-unmatched="{str(row["status"] != "Matched").lower()}"><td data-sort="{escape(row["name"], quote=True)}">{target_details(row, fields, aggregate)}</td>'
        for key, _, scale, unit, color, precision in fields:
            partial = (
                aggregate
                and color == "memory"
                and any(
                    c
                    and (
                        c["measured"] is None
                        or c["commands"] is None
                        or c["measured"] < c["commands"]
                    )
                    for c in row.get("coverage", {}).values()
                )
                and any(
                    row["metrics"][key][side] is not None for side in ("base", "head")
                )
            )
            body += metric_cell(
                row["metrics"][key],
                maxima[key],
                scale,
                unit,
                color,
                precision=precision,
                current=color == "memory",
                flagged=key in row["flags"],
                sort_relative=True,
                percent_only=color == "memory",
                note="Partial coverage" if partial else None,
            )
        body += "</tr>"
    return body + "</tbody></table></div></div>"


def render(release, dev, matched, unmatched, summary, notes):
    a, b = release["metadata"], dev["metadata"]
    am, bm = release["metrics"], dev["metrics"]
    native = a.get("kind") == "native"
    name = a["project" if native else "package"]
    home = "../../../index.html" if native else "../../index.html"
    body = '<header class="comparison-header"><p class="eyebrow"><img src="assets/logo.svg" alt="" width="30" height="30">Build Anatomy · Version comparison</p>'
    body += f'<h1>{escape(name)} · Release vs development</h1><p><a href="{home}">← All projects</a></p><div class="comparison-revisions">'
    for label, metadata in (("Release", a), ("Development", b)):
        origin = metadata["source"]
        revision = (
            origin.get("tag", metadata["version"])
            if label == "Release"
            else f"{origin['branch']} @ {origin['sha'][:10]}"
        )
        generated = report_date(metadata.get("generated_at"))
        date_label = "Report generated"
        if not generated:
            generated = report_date(metadata.get("artifact_created_at"))
            date_label = "Report artifact created"
        body += f"<div><h2>{label} · {escape(revision)}</h2><p>{'Source' if native else 'Wheel'} version: {escape(metadata['version'])}</p>"
        if label == "Release":
            released = report_date(origin.get("released_at"))
            body += f"<p>Release date: {released or 'Unavailable'}</p>"
        if generated:
            body += f"<p>{date_label}: {generated}</p>"
        body += f'<p><a href="../{metadata["channel"]}/index.html">Full report and trace ↗</a></p></div>'
    body += "</div></header>"
    for note in notes:
        body += f'<p class="note warning">{escape(note)}</p>'
    cards = []
    for key, title, scale, unit in (
        ("duration", "Ninja elapsed time", 1, "s"),
        ("cpu_s", "Measured compiler/linker CPU", 1, "s"),
        ("peak_process_rss_bytes", "Largest process RSS", 1024**2, "MiB"),
        *(
            []
            if native
            else [("wheel_size_bytes", "Wheel size before repair", 1_000_000, "MB")]
        ),
    ):
        cards.append(
            dict(
                key=key,
                title=title,
                scale=scale,
                unit=unit,
                **change(am.get(key), bm.get(key)),
            )
        )
    body += (
        f'<section><h2>Whole-build summary</h2><div class="metric-cards" style="--metric-columns:{len(cards)}">'
        + metric_cards(cards, "Release")
        + '</div><p class="fine-print">Development values and changes from release. One build per version: small timing differences may be noise. RSS is the largest per-command process peak, not simultaneous memory use.</p></section>'
    )
    commands = command_rows([*matched, *unmatched])
    body += "<section><h2>Targets to review</h2>"
    # Rank qualifying flags in physical units; keep the command table's existing
    # relative-change ordering. No PR diff or attribution is implied here.
    findings = []
    for key in ("duration", "peak_process_rss_bytes", "cpu_s"):
        choices = [r for r in commands if key in r["flags"] and r not in findings]
        if choices:
            findings.append(
                max(choices, key=lambda r: abs(r["metrics"][key]["delta"] or 0))
            )
    if findings:
        body += '<div class="findings-panel admonition info"><ul class="findings">'
        for row in findings:
            body += f"<li><strong>{escape(Path(row['name']).name)}</strong>: "
            body += "; ".join(
                f"{label} <strong>{delta(row['metrics'][key], scale, unit, precision=digits)}</strong>"
                for key, label, scale, unit, digits in (
                    ("duration", "duration", 1, "s", 1),
                    ("cpu_s", "CPU", 1, "s", 1),
                    ("peak_process_rss_bytes", "peak RSS", 1024**2, "MiB", 0),
                )
                if key in row["flags"]
            )
            body += f'<span class="target-path">{escape(row["name"])}</span></li>'
        body += "</ul></div>"
    else:
        body += (
            "<p>No eligible targets are flagged for review.</p>"
            if summary["flags_enabled"]
            else "<p>Attention flags are disabled because the recorded build contexts do not match. Measurements remain available below.</p>"
        )
    body += '<p class="fine-print">These are attention flags, not statistical significance tests. Repeat a measurement before drawing conclusions from small differences.</p></section>'
    minimum, threshold = (
        summary["minimum_duration_s"],
        summary["change_threshold_percent"],
    )
    body += f'<section><h2>Build commands</h2><p class="fine-print">Included when either build takes at least {minimum:g} s. Initially ordered by percentage increase in duration; metric headings sort signed percentage changes, keeping increases and decreases together. Bars show absolute changes on separate scales. Expand a command for both versions’ values and its full path. Missing measurements and zero baselines have no percentage or flag.</p>'
    body += f'<p class="fine-print">{len(matched)} matched · {summary["flagged_targets"]} flagged · {len(unmatched)} added or removed. Flags mark changes of at least {threshold:g}% when build contexts match.</p>'
    body += (
        target_panel(
            commands,
            COMMAND_FIELDS,
            "version-commands",
            flags_enabled=summary["flags_enabled"],
        )
        if commands
        else "<p>No commands meet the duration cutoff.</p>"
    )
    body += "</section>"
    aggregates, ambiguous = aggregate_rows(am, bm, native)
    if aggregates or ambiguous:
        body += f'<section><h2>{"Build targets" if native else "Extension modules"}</h2><p class="fine-print">All targets are included, initially ordered by percentage increase in cumulative duration. Metric headings sort signed percentage changes. Cumulative durations include prerequisites and overlap across targets; do not sum them. RSS is the largest measured process peak across those commands. Sizes are uncompressed build-tree files.</p>'
        if ambiguous:
            body += f'<p class="note warning">{len(ambiguous)} ambiguous output identities are omitted; full measurements remain in the JSON.</p>'
        if aggregates:
            body += target_panel(
                aggregates, AGGREGATE_FIELDS, "version-aggregates", aggregate=True
            )
        body += "</section>"
    body += "<section><h2>Coverage and methodology</h2><p>Exact build-relative paths are matched. Renamed or split targets remain added or removed; absent targets are not zero-cost builds. Compiler CPU covers measured compiler/linker invocations only.</p><details><summary>Revisions, build environment and provenance</summary>"
    for label, metadata in (("Release", a), ("Development", b)):
        body += f"<h3>{label}</h3><pre>{escape(json.dumps(metadata, indent=2))}</pre>"
    body += '</details><p><a href="comparison.json">Download comparison data and build context (JSON)</a></p></section>'
    return body
