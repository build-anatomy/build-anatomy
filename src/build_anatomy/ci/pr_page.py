"""Readable static PR comparisons, with optional local-only table interaction."""

from html import escape
import json
from pathlib import Path


from .comparison_page import value, delta, metric_bar, metric_cards


def outside_capture(coverage):
    return (
        coverage and coverage.get("commands") == 0 and coverage.get("excluded", 0) > 0
    )


def measured_value(row, metric, side, scale=1, unit="", *, precision=None):
    if row[metric][side] is None and outside_capture(
        row.get(f"{metric}_coverage", {}).get(side)
    ):
        return "Not instrumented"
    return value(row[metric][side], scale, unit, precision=precision)


def uninstrumented(row, metric):
    coverage = [c for c in row.get(f"{metric}_coverage", {}).values() if c is not None]
    return bool(coverage) and all(outside_capture(c) for c in coverage)


def rss_value(metric, coverage=None):
    text = (
        "Not instrumented"
        if metric["head"] is None and outside_capture(coverage)
        else value(metric["head"], 1024**2, "MiB", precision=0)
    )
    if metric["percent"] is not None:
        text += f" ({metric['percent']:+.1f}%)"
    return text


def evidence_summary(row):
    """Condense overlapping graph observations without claiming causality."""
    reasons = set(row["reasons"])
    sentences = []
    inputs = {
        "Changed inputs feed this target",
        "Changed inputs feed a contributing command",
    }
    dependencies = {
        "Changed build producer feeds this target",
        "Compile/link inputs changed",
        "Recorded dependencies changed",
    }
    if reasons & inputs:
        sentences.append("This target uses files changed by the PR.")
    if reasons & dependencies:
        sentences.append(
            "Its build inputs or prerequisites also changed."
            if sentences
            else "Its build inputs or prerequisites changed."
        )
    descriptions = {
        "Effective compiler/linker arguments changed": "Compiler or linker options changed.",
        "Added build output": "The build now produces this output.",
        "Removed build output": "The build no longer produces this output.",
        "Command output membership changed": "The set of outputs produced by this command changed.",
    }
    sentences.extend(
        descriptions.get(r, r.rstrip(".") + ".")
        for r in sorted(reasons - inputs - dependencies)
    )
    return " ".join(sentences) or "No recorded link to the PR."


def finding_html(row, labels):
    metrics = []
    if abs(row["cpu"]["delta"] or 0) >= 1:
        metrics.append(("Measured CPU", delta(row["cpu"], 1, "s", precision=1), "time"))
    if abs(row["rss"]["delta"] or 0) >= 1024**2:
        metrics.append(("Peak RSS", rss_value(row["rss"]), "memory"))
    if row["size"]["delta"]:
        metrics.append(("Build-tree size", delta(row["size"], 1024**2, "MiB"), "size"))
    body = f'<li><h3>{escape(row["name"])}</h3><dl class="finding-metrics">'
    for label, text, metric in metrics:
        body += f'<div class="report-metric--{metric}"><dt>{label}</dt><dd>{escape(text)}</dd></div>'
    body += '</dl><details class="finding-evidence"><summary>Evidence &amp; coverage</summary>'
    body += f"<p>{escape(evidence_summary(row))}</p>"
    for metric, title in (("cpu", "CPU"), ("rss", "RSS")):
        if partial_coverage(row, metric):
            coverage = "; ".join(
                f"{escape(label)}: {coverage_text(row[f'{metric}_coverage'][side])}"
                for side, label in zip(("base", "head"), labels)
                if row[f"{metric}_coverage"].get(side) is not None
            )
            body += f"<p>Partial {title} coverage — {coverage}.</p>"
    return body + "</details></li>"


def partial_coverage(row, metric):
    return any(
        row[metric][side] is not None
        and coverage is not None
        and (
            coverage["measured"] is None
            or coverage["commands"] is None
            or coverage["measured"] < coverage["commands"]
        )
        for side, coverage in row[f"{metric}_coverage"].items()
    )


def coverage_text(coverage):
    measured, count = coverage["measured"], coverage["commands"]
    if measured is None or count is None:
        return "measurement coverage unavailable"
    unit = "commands" if coverage.get("unknown") else "compiler/linker commands"
    text = f"{measured} of {count} {unit} measured"
    if coverage.get("excluded"):
        text += f"; {coverage['excluded']} other commands outside capture"
    if coverage.get("unknown"):
        text += f"; capture scope unknown for {coverage['unknown']} commands"
    return text


def command_table(row, labels):
    children = row.get("children", [])
    if row["kind"] == "Command":
        return ""
    if not children:
        return "<p>Command breakdown unavailable for this saved report.</p>"
    body = '<h3>Contributing commands</h3><p class="fine-print">These commands are included in the target total above, not additional work. Added and removed refer to membership in this target.</p>'
    incomplete = [
        labels[i]
        for i, side in enumerate(("base", "head"))
        if not row["breakdown_complete"][side]
    ]
    if incomplete:
        body += f'<p class="coverage-note">Partial command breakdown for {escape(" and ".join(incomplete))}; some contributing commands could not be recovered from this saved report.</p>'
    body += '<div class="scroll"><table class="command-breakdown"><thead><tr><th scope="col">Command output</th>'
    for label in labels:
        body += f'<th scope="col" data-sort-method="report-number">{escape(label)} CPU (s)</th>'
    body += '<th scope="col" data-sort-method="report-number">CPU change (s)</th></tr></thead><tbody>'
    for child in children:
        cpu = child["cpu"]
        paths = "\n".join(child["outputs"])
        name = escape(Path(child["name"]).name)
        badge = (
            f' <span class="badge">({child["status"]})</span>'
            if child["status"] != "matched"
            else ""
        )
        body += f'<tr><td title="{escape(paths, quote=True)}"><span class="target-name">{name}</span>{badge}</td>'
        for side in ("base", "head"):
            number = cpu[side]
            body += f'<td data-sort="{number if number is not None else ""}">{measured_value(child, "cpu", side, precision=1)}</td>'
        change = "—" if uninstrumented(child, "cpu") else delta(cpu, precision=1)
        body += f'<td data-sort="{abs(cpu["delta"]) if cpu["delta"] is not None else ""}">{change}</td></tr>'
    cpu = row["cpu"]
    body += '</tbody><tfoot><tr><th scope="row">Target total</th>'
    for side in ("base", "head"):
        body += f"<td>{measured_value(row, 'cpu', side, precision=1)}</td>"
    change = "—" if uninstrumented(row, "cpu") else delta(cpu, precision=1)
    return body + f"<td>{change}</td></tr></tfoot></table></div>"


def row_html(row, maxima, labels, focused):
    outputs = row["outputs"]
    name = escape(row["name"])
    # Keep module names readable; full output identities remain in the details.
    if row["kind"] == "Command":
        name = escape(Path(row["name"]).name)
    detail = f'<details class="target-details"><summary><span class="target-name">{name}</span>'
    if row["status"] != "matched":
        detail += f' <span class="badge">({row["status"]})</span>'
    detail += "</summary><p>Measured compiler/linker CPU time. Target totals include their prerequisites; shared commands may contribute to several targets.</p><dl>"
    for key, title, scale, unit in (
        ("cpu", "Measured CPU", 1, "s"),
        ("rss", "Measured peak RSS", 1024**2, "MiB"),
        ("size", "Build-tree size", 1024**2, "MiB"),
    ):
        for side, label in zip(("base", "head"), labels):
            detail += f"<dt>{escape(label)} · {title}</dt><dd>{measured_value(row, key, side, scale, unit, precision=0 if key == 'rss' else 1 if key == 'cpu' else None)}</dd>"
    detail += "</dl><p>RSS is the largest measured process peak, not the sum or simultaneous memory use.</p><ul>"
    for side, label in zip(("base", "head"), labels):
        coverage = row["cpu_coverage"].get(side)
        if coverage is not None:
            detail += f"<li>{escape(label)} CPU: {coverage_text(coverage)}.</li>"
    for side, label in zip(("base", "head"), labels):
        coverage = row["rss_coverage"].get(side)
        if coverage is not None:
            detail += f"<li>{escape(label)} RSS: {coverage_text(coverage)}.</li>"
    detail += "</ul>" + command_table(row, labels)
    detail += (
        '<details class="target-evidence"><summary>Output paths and dependency evidence</summary><p>Output paths</p><ul>'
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
    detail += "</details></details>"
    reasons = evidence_summary(row)
    hidden = " hidden" if focused and not row["affected"] else ""
    cells = []
    for key, scale, unit, metric in (
        ("cpu", 1, "s", "time"),
        ("rss", 1024**2, "MiB", "memory"),
        ("size", 1024**2, "MiB", "size"),
    ):
        # RSS displays a percentage change, so its sorting and bar scale use
        # that same quantity rather than an absolute change hidden from view.
        change = row[key]["percent" if key == "rss" else "delta"]
        sort = abs(change) if change is not None else ""
        content = metric_bar(
            row[key],
            maxima[key],
            scale,
            unit,
            precision=0 if key == "rss" else 1 if key == "cpu" else None,
            label=rss_value(row[key], row["rss_coverage"].get("head"))
            if key == "rss"
            else "Not instrumented"
            if key == "cpu" and uninstrumented(row, key)
            else None,
            percentage=key == "rss",
        )
        if key == "cpu" and partial_coverage(row, "cpu"):
            content += '<small class="coverage-note">Partial coverage</small>'
        if key == "rss":
            coverage = [c for c in row["rss_coverage"].values() if c is not None]
            partial = any(
                c["measured"] is None
                or c["commands"] is None
                or c["measured"] < c["commands"]
                for c in coverage
            )
            if partial and any(row[key][side] is not None for side in ("base", "head")):
                content += '<small class="coverage-note">Partial coverage</small>'
        cells.append(
            f'<td class="comparison-metric report-metric--{metric}" data-sort="{sort}">{content}</td>'
        )
    return (
        f'<tr data-affected="{str(row["affected"]).lower()}" data-search="{escape(" ".join(outputs + [row["name"]] + [o for c in row.get("children", []) for o in c["outputs"]]), quote=True)}"{hidden}>'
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
    body += metric_cards(model["cards"], labels[0])
    body += '</div><p class="fine-print">One measurement per revision: small timing differences may be noise. Positive changes mean an increase. CPU and RSS capture covers compiler/linker invocations; code generation and archive tools are outside that scope. RSS is the largest per-command process peak, not simultaneous memory use.</p></section>'
    body += '<section aria-labelledby="findings"><h2 id="findings">Key findings</h2>'
    if model["findings"]:
        body += '<div class="findings-panel admonition info"><ul class="findings">'
        body += "".join(finding_html(row, labels) for row in model["findings"])
        body += "</ul></div>"
    else:
        body += "<p>No evidence-backed size, timing or memory finding is available for this pair. Whole-build changes may still exist; inspect coverage below.</p>"
    body += '</section><section aria-labelledby="affected-targets" data-comparison-panel><h2 id="affected-targets">Affected targets</h2>'
    focused = model["impact"]["status"] != "unavailable"
    body += '<p class="fine-print">Measured CPU time is used throughout this table and the findings. Expand a target to see the commands included in its total. Shared prerequisites can appear under multiple targets; do not sum target totals. Sort by absolute change to see increases and decreases together.</p>'
    body += '<div class="comparison-controls"><label>Search targets <input id="target-search" data-comparison-search type="search"></label><div><label for="target-view">View</label><select id="target-view" data-comparison-view>'
    if focused:
        body += '<option value="affected">Evidence-backed targets</option>'
    body += '<option value="all">All targets</option></select></div></div><p id="target-count" data-comparison-count role="status" aria-live="polite"></p>'
    maxima = {
        key: max(
            (
                abs(r[key]["percent" if key == "rss" else "delta"] or 0)
                for r in model["rows"]
            ),
            default=0,
        )
        for key in ("cpu", "rss", "size")
    }
    body += '<div class="scroll" tabindex="0" role="region" aria-label="Target changes"><table id="pr-targets" class="comparison-targets" data-cell-bars="false"><thead><tr><th scope="col">Target and evidence</th><th scope="col" class="report-metric--time" data-sort-method="report-number">CPU change (s)</th><th scope="col" class="report-metric--memory" data-sort-method="report-number">Peak RSS (MiB)</th><th scope="col" class="report-metric--size" data-sort-method="report-number">Build-tree size change (MiB)</th></tr></thead><tbody>'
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
    body += "<section><h2>Coverage and methodology</h2>"
    for card in model["cards"]:
        if card.get("coverage"):
            body += (
                "<p>CPU measurement coverage: "
                + "; ".join(
                    f"{escape(label)}: {coverage_text(card['coverage'][side])}"
                    for side, label in zip(("base", "head"), labels)
                )
                + ". Missing measurements are unavailable; partial totals include only recorded measurements.</p>"
            )
    body += "<p>Findings omit CPU changes below 1 second, size changes below 1 KiB and RSS changes below 1 MiB. Each table metric has its own bar scale and common zero.</p><details><summary>Dependency evidence and possible configuration effects</summary>"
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
    body += '<p>Dependency evidence identifies recorded build influence, not runtime impact or proof of causality. Measured CPU totals sum each recorded compiler/linker invocation once within a target. Shared prerequisites overlap across targets. Missing CPU measurements are never replaced with command elapsed times; the whole-build elapsed-time card separately measures how long the build took.</p><a href="impact.json">Changed-file impact evidence (JSON)</a></details>'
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
