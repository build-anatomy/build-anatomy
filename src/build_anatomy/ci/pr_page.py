"""Readable static PR comparisons, with optional local-only table interaction."""

from html import escape
import json
from pathlib import Path


def value(number, scale=1, unit="", signed=False, *, precision=None):
    if number is None:
        return "Unavailable"
    n = number / scale
    if precision is None:
        precision = 0 if unit == "MiB" and scale == 1024**2 and abs(n) >= 100 else 1
        if n and abs(n) < 0.1:
            precision = min(4, max(2, len(str(int(1 / abs(n)))) + 1))
    return (
        f"{n:+.{precision}f}" + (f" {unit}" if unit else "")
        if signed
        else f"{n:.{precision}f}" + (f" {unit}" if unit else "")
    )


def delta(metric, scale=1, unit="", *, precision=None):
    text = value(metric["delta"], scale, unit, True, precision=precision)
    if metric["percent"] is not None:
        text += f" ({metric['percent']:+.1f}%)"
    elif metric["delta"] is not None and metric["base"] == 0:
        text += " (new)" if metric["head"] else " (unchanged)"
    return text


def metric_bar(metric, maximum, scale, unit, *, precision=None):
    d = metric["delta"]
    width = 0 if d is None or not maximum else min(50, abs(d) / maximum * 50)
    start = 50 - width if d is not None and d < 0 else 50
    color = "decrease" if d is not None and d < 0 else "increase"
    return f'<span class="delta-text">{delta(metric, scale, unit, precision=precision)}</span><span class="delta-track" aria-hidden="true"><i class="{color}" style="left:{start:.3f}%;width:{width:.3f}%"></i></span>'


def row_html(row, maxima, labels, focused):
    outputs = row["outputs"]
    name = escape(row["name"])
    # Keep module names readable; full output identities remain in the details.
    if row["kind"] == "Command":
        name = escape(Path(row["name"]).name)
    detail = f'<details><summary><span class="target-name">{name}</span>'
    if row["status"] != "matched":
        detail += f' <span class="badge">({row["status"]})</span>'
    detail += f"</summary><p>{escape(row['timing'])}; extension totals overlap through shared dependencies and must not be summed.</p><dl>"
    for key, title, scale, unit in (
        ("duration", "Duration", 1, "s"),
        ("rss", "Measured peak RSS", 1024**2, "MiB"),
        ("size", "Build-tree size", 1024**2, "MiB"),
    ):
        for side, label in zip(("base", "head"), labels):
            detail += f"<dt>{escape(label)} · {title}</dt><dd>{value(row[key][side], scale, unit, precision=0 if key == 'rss' else None)}</dd>"
    detail += "</dl><p>RSS is the largest measured process peak, not the sum or simultaneous memory use.</p><ul>"
    for side, label in zip(("base", "head"), labels):
        coverage = row["rss_coverage"].get(side)
        if coverage is not None:
            measured, count = coverage["measured"], coverage["commands"]
            counts = (
                f"{measured} of {count} commands measured"
                if measured is not None and count is not None
                else "measurement coverage unavailable"
            )
            detail += (
                f"<li>{escape(label)}: {escape(coverage['scope'])}; {counts}.</li>"
            )
    detail += (
        "</ul><p>Output paths</p><ul>"
        + "".join(f"<li><code>{escape(p)}</code></li>" for p in outputs)
        + "</ul>"
    )
    for side, evidence in row["evidence"].items():
        if any(evidence.values()):
            detail += (
                f"<p>{escape(labels[0 if side == 'base' else 1])} evidence</p><ul>"
            )
            for output, reasons in evidence.items():
                for key, title in (
                    ("direct_inputs", "Recorded input"),
                    ("inputs", "Input dependency, including transitive consumers"),
                    ("observed", "Observed change"),
                ):
                    detail += "".join(
                        f"<li>{title}: <code>{escape(p)}</code></li>"
                        for p in reasons.get(key, [])
                    )
            detail += "</ul>"
    detail += "</details>"
    reasons = "; ".join(row["reasons"]) or "No recorded PR link"
    hidden = " hidden" if focused and not row["affected"] else ""
    cells = []
    for key, scale, unit, metric in (
        ("duration", 1, "s", "time"),
        ("rss", 1024**2, "MiB", "memory"),
        ("size", 1024**2, "MiB", "size"),
    ):
        sort = abs(row[key]["delta"]) if row[key]["delta"] is not None else ""
        content = metric_bar(
            row[key], maxima[key], scale, unit, precision=0 if key == "rss" else None
        )
        if key == "rss":
            current = value(row[key]["head"], scale, unit, precision=0)
            coverage = [c for c in row["rss_coverage"].values() if c is not None]
            partial = any(
                c["measured"] is None
                or c["commands"] is None
                or c["measured"] < c["commands"]
                for c in coverage
            )
            content = f'<strong class="metric-current">{current}</strong>' + content
            if partial and any(row[key][side] is not None for side in ("base", "head")):
                content += '<small class="coverage-note">Partial coverage</small>'
        cells.append(
            f'<td class="comparison-metric report-metric--{metric}" data-sort="{sort}">{content}</td>'
        )
    return (
        f'<tr data-affected="{str(row["affected"]).lower()}" data-search="{escape(" ".join(outputs + [row["name"]]), quote=True)}"{hidden}>'
        f'<td data-sort="{escape(row["name"], quote=True)}">{detail}<small>{escape(reasons)}</small></td>'
        + "".join(cells)
        + "</tr>"
    )


def render(metadata, results, model, wheel_html=None):
    labels = model["labels"]
    title = metadata["title"]
    body = '<header class="comparison-header"><p class="eyebrow"><img src="assets/logo.svg" alt="" width="30" height="30">Build Anatomy · PR comparison</p>'
    body += f'<h1><a href="{escape(metadata["pr_url"], quote=True)}">{escape(metadata["repository"])} #{metadata["pr"]}</a> · {escape(title)}</h1>'
    body += f'<p>{escape(metadata["architecture"])} · {"Complete" if model["paired"] else "Partial / single build"}</p><nav aria-label="Compared revisions">'
    for side, label in zip(("base", "head"), labels):
        result = results.get(side, {})
        revision = result.get("sha")
        body += f"<span><strong>{escape(label)}</strong> "
        if revision:
            if side == "head" and metadata.get("merge_source") == "local":
                body += f"<code>{escape(revision[:12])}</code> (local merge)"
            else:
                body += f'<a href="https://github.com/{escape(metadata["repository"], quote=True)}/commit/{escape(revision, quote=True)}"><code>{escape(revision[:12])}</code></a>'
        link = result.get("origin", {}).get("report_url") or (
            f"{side}/index.html" if result.get("report") else None
        )
        if link:
            body += f' · <a href="{escape(link, quote=True)}">Full report and trace</a>'
        body += "</span>"
    body += "</nav></header>"
    if metadata.get("illustrative"):
        body += '<p class="note">Illustrative offline fixture based on historical measurements; this is not a fresh merge comparison.</p>'
    for warning in model["warnings"]:
        body += f'<p class="note warning">{escape(warning)}</p>'
    if metadata.get("baseline_note"):
        body += f'<p class="note">{escape(metadata["baseline_note"])}</p>'
    if not model["merged"]:
        body += '<p class="fine-print">Legacy revision model: merge-base versus raw PR head.</p>'
    body += '<section aria-labelledby="whole-build"><h2 id="whole-build">Whole-build summary</h2><div class="metric-cards">'
    for card in model["cards"]:
        metric = (
            "memory"
            if card["key"] == "peak_process_rss_bytes"
            else "size"
            if card["key"] == "wheel_size_bytes"
            else "time"
        )
        digits = 0 if metric == "memory" else None
        body += f'<div class="report-card report-card--{metric} metric-card"><h3>{card["title"]}</h3><strong>{value(card["head"], card["scale"], card["unit"], precision=digits)}</strong><p>{delta(card, card["scale"], card["unit"], precision=digits)}</p><small>{escape(labels[0])}: {value(card["base"], card["scale"], card["unit"], precision=digits)}</small></div>'
    body += '</div><p class="fine-print">One measurement per revision: small timing differences may be noise. Positive changes mean an increase. CPU covers measured compiler/linker invocations; RSS is the largest per-command process peak, not simultaneous memory use.</p></section>'
    body += '<section aria-labelledby="findings"><h2 id="findings">Key findings</h2>'
    if model["findings"]:
        body += '<div class="findings-panel admonition info"><ul class="findings">'
        for row in model["findings"]:
            body += f"<li><strong>{escape(row['name'])}</strong>"
            if row["size"]["delta"]:
                body += f" · Build-tree size: <strong>{delta(row['size'], 1024**2, 'MiB')}</strong>."
            if abs(row["duration"]["delta"] or 0) >= 1:
                body += f" Observed {row['timing'].lower()}: <strong>{delta(row['duration'], 1, 's')}</strong>."
            if abs(row["rss"]["delta"] or 0) >= 1024**2:
                body += f" Observed peak RSS: <strong>{delta(row['rss'], 1024**2, 'MiB', precision=0)}</strong>."
            body += " " + escape("; ".join(row["reasons"])) + ".</li>"
        body += "</ul></div>"
    else:
        body += "<p>No evidence-backed size, timing or memory finding is available for this pair. Whole-build changes may still exist; inspect coverage below.</p>"
    body += '</section><section aria-labelledby="affected-targets"><h2 id="affected-targets">Affected targets</h2>'
    focused = model["impact"]["status"] != "unavailable"
    body += '<p class="fine-print">Sort by absolute change to see increases and decreases together. Each metric has its own bar scale and common zero. RSS shows the candidate value and the change in measured peak; coverage can differ between revisions. Findings omit timing changes below 1 second; all rows remain available here and in the JSON.</p>'
    body += '<div class="comparison-controls"><label>Search targets <input id="target-search" type="search"></label><div><label for="target-view">View</label><select id="target-view">'
    if focused:
        body += '<option value="affected">Evidence-backed targets</option>'
    body += '<option value="all">All targets</option></select></div></div><p id="target-count" role="status" aria-live="polite"></p>'
    maxima = {
        key: max((abs(r[key]["delta"] or 0) for r in model["rows"]), default=0)
        for key in ("duration", "rss", "size")
    }
    body += '<div class="scroll" tabindex="0" role="region" aria-label="Target changes"><table id="pr-targets"><thead><tr><th scope="col">Target and evidence</th><th scope="col" class="report-metric--time" data-sort-method="report-number">Duration change (s)</th><th scope="col" class="report-metric--memory" data-sort-method="report-number">Peak RSS / change (MiB)</th><th scope="col" class="report-metric--size" data-sort-method="report-number">Build-tree size change (MiB)</th></tr></thead><tbody>'
    body += "".join(row_html(row, maxima, labels, focused) for row in model["rows"])
    body += "</tbody></table></div></section>"
    body += (
        '<section><h2>Wheel changes</h2><div id="wheel-changes">'
        + (
            wheel_html
            or "<p>Detailed wheel observations are unavailable for this report.</p>"
        )
        + "</div></section>"
    )
    body += "<section><h2>Coverage and methodology</h2><details><summary>Dependency evidence and possible configuration effects</summary>"
    for note in model["impact"]["notes"]:
        body += f"<p>{escape(note)}</p>"
    for side, data in model["impact"].get("sides", {}).items():
        possible = {
            k: v
            for k, v in data.get("candidates", {}).items()
            if k not in data["outputs"]
        }
        body += f"<details><summary>{escape(labels[0 if side == 'base' else 1])}: {len(possible)} configuration-only output candidates</summary><ul>"
        # Group common causes, avoiding a repeated warning for every command.
        causes = {}
        for output, evidence in possible.items():
            for cause in evidence["configuration"]:
                causes.setdefault(cause, []).append(output)
        for cause, outputs in sorted(causes.items()):
            body += (
                f"<li><details><summary>{escape(cause)}: {len(outputs)} outputs</summary><ul>"
                + "".join(f"<li><code>{escape(o)}</code></li>" for o in outputs)
                + "</ul></details></li>"
            )
        body += "</ul></details><p>Changed files without recorded consumers</p><ul>"
        body += (
            "".join(
                f"<li><code>{escape(r['path'])}</code></li>"
                for r in data["files"]
                if not r["commands"]
            )
            + "</ul>"
        )
    if model["ambiguous"]:
        body += (
            "<p>Ambiguous output identities are not paired:</p><ul>"
            + "".join(f"<li>{escape(', '.join(o))}</li>" for o in model["ambiguous"])
            + "</ul>"
        )
    body += '<p>Dependency evidence identifies recorded build influence, not runtime impact or proof of causality. Cumulative durations sum command work and can overlap across targets; they are not elapsed build time.</p><a href="impact.json">Changed-file impact evidence (JSON)</a></details>'
    from ..header_page import render_header_comparison

    body += (
        "<details><summary>Header dependency changes</summary>"
        + render_header_comparison(
            results.get("base", {}).get("metrics", {}).get("header_exposure"),
            results.get("head", {}).get("metrics", {}).get("header_exposure"),
            match_python_versions=model["reused"],
        )
        + "</details>"
    )
    body += "<details><summary>Revisions, build environment and provenance</summary>"
    if metadata.get("run_url"):
        body += f'<p><a href="{escape(metadata["run_url"], quote=True)}">Workflow and downloadable artifacts</a></p>'
    for side, label in zip(("base", "head"), labels):
        result = results.get(side, {})
        body += f"<h3>{escape(label)}</h3><p>Status: {escape(result.get('status', 'unavailable'))} · <code>{escape(result.get('sha', 'Unavailable'))}</code></p>"
        if result.get("error"):
            body += f"<p>{escape(result['error'])}</p>"
        if result.get("origin", {}).get("resolved_at"):
            body += f"<p>Cached build resolved: {escape(result['origin']['resolved_at'])}</p>"
        env = result.get("metadata", {}).get("environment", result)
        detail = {
            k: env[k]
            for k in ("python", "compilers", "setup_args", "cpu_count")
            if k in env
        }
        detail["dependencies"] = result.get("dependencies")
        body += f"<pre>{escape(json.dumps(detail, indent=2))}</pre>"
    body += (
        f"<p>Container: <code>{escape(metadata.get('image', 'Unavailable'))}</code></p>"
    )
    for key in (
        "head_sha",
        "base_tip_sha",
        "tested_merge_sha",
        "merge_source",
        "generated_at",
    ):
        if metadata.get(key):
            body += f"<p>{key}: <code>{escape(metadata[key])}</code></p>"
    body += '</details><p><a href="comparison.json">Complete measurements and environment metadata (JSON)</a></p></section>'
    return body
