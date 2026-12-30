"""Focus PR comparisons on dependency evidence, not the noisiest measurements."""

from __future__ import annotations

from html import escape

from .impact import comparison_impact
from .report import target_label


def selected_records(records: list[dict], outputs: dict, key="name") -> list[dict]:
    return [r for r in records if any(o in outputs for o in r.get("outputs", [r[key]]))]


def render_impact(
    metadata: dict, base: dict, head: dict, labels: tuple[str, str], reused: bool
) -> tuple[str, dict]:
    from .ci.compare import metric_table, target_table

    impact = comparison_impact(metadata, base, head)
    body = "<h2>Affected by this PR</h2>"
    if impact["status"] == "unavailable":
        return (
            body
            + '<p class="note">Diff-based filtering is unavailable for this comparison. Both builds need an impact index and the exact PR file diff. Showing all targets below; regenerate older reports to enable the focused view.</p>',
            impact,
        )
    selected, selected_extensions = {}, {}
    reasons = {}
    for side, metrics in (("base", base), ("head", head)):
        outputs = impact["sides"][side]["outputs"]
        selected[side] = selected_records(metrics.get("targets", []), outputs)
        selected_extensions[side] = selected_records(
            metrics.get("extensions", []), outputs, "path"
        )
        for row in selected[side] + selected_extensions[side]:
            name = row["path"] if "path" in row else row["name"]
            found = reasons.setdefault(
                name,
                {
                    "inputs": set(),
                    "configuration": set(),
                    "observed": set(),
                    "direct_inputs": set(),
                },
            )
            for output in row.get("outputs", [name]):
                for kind, paths in outputs.get(output, {}).items():
                    found[kind].update(paths)
    body += "<p>Targets reachable from changed inputs in either revision, plus observed build input or argument changes. Configuration-only candidates are kept separately. This is recorded native-build influence, not proof of performance causality or test coverage. Files without a recorded consumer are listed below.</p>"
    body += f"<p><strong>{len(selected['base'])} base commands · {len(selected['head'])} head commands</strong> selected. A command with multiple outputs counts once. Removed generators and targets are retained.</p>"
    if impact["notes"]:
        body += '<details class="note warning"><summary>Coverage and configuration limits</summary><ul>'
        body += "".join(f"<li>{escape(note)}</li>" for note in impact["notes"])
        body += "</ul></details>"
    possible = {
        side: {
            key: value
            for key, value in result.get("candidates", {}).items()
            if key not in result["outputs"]
        }
        for side, result in impact["sides"].items()
    }
    if any(possible.values()):
        body += "<details><summary>Possible configuration effects only</summary><p>These candidates have no recorded input or observed build change connecting them to the PR.</p>"
        for side, outputs in possible.items():
            body += f"<details><summary>{escape(labels[0 if side == 'base' else 1])}: {len(outputs)} output candidates</summary><ul>"
            body += (
                "".join(f"<li>{target_label(path)}</li>" for path in sorted(outputs))
                + "</ul></details>"
            )
        body += "</details>"
    if not any(selected.values()):
        body += '<p class="note">No measured commands were connected to this diff by the available index. This does not establish that the PR has no runtime or test impact.</p>'
    summary = {}
    for side, rows in selected.items():
        measured = [r for r in rows if r.get("cpu_s") is not None]
        summary[side] = dict(
            cpu_s=sum(r["cpu_s"] for r in measured) if measured else None,
            measured_targets=len(measured),
            peak_process_rss_bytes=max(
                (
                    r["peak_process_rss_bytes"]
                    for r in rows
                    if r.get("peak_process_rss_bytes") is not None
                ),
                default=None,
            ),
        )
    body += metric_table(
        summary["base"],
        summary["head"],
        [
            ("cpu_s", "Selected commands: measured CPU (s)", 1),
            ("measured_targets", "Selected commands with CPU measurements", 1),
            (
                "peak_process_rss_bytes",
                "Selected commands: largest process RSS (MiB)",
                1024**2,
            ),
        ],
        labels=labels,
    )
    body += '<section id="affected-extensions"><h3>Affected extension modules</h3>'
    body += target_table(
        selected_extensions["base"],
        selected_extensions["head"],
        [
            ("file_size_mb", "File size (MiB)", 1),
            ("cumulative_time", "Cumulative duration (s)", 1),
        ],
        "path",
        labels=labels,
        order_by="file_size_mb",
        change_order=True,
        match_python_versions=reused,
        absolute_changes=True,
        evidence=reasons,
    )
    body += '</section><section id="affected-commands"><h3>Affected build commands</h3><p class="fine-print">Ordered by largest absolute CPU-time change (duration is the fallback where CPU is missing). Change columns show absolute and percentage differences; sorting a Change column uses its magnitude, so both improvements and regressions rise to the top. Added/removed rows use their recorded cost for initial ordering; their percentage change is unknown. All selected commands are included, even below one second.</p>'
    body += target_table(
        selected["base"],
        selected["head"],
        [
            ("cpu_s", "CPU (s)", 1),
            ("duration", "Duration (s)", 1),
            ("peak_process_rss_bytes", "RSS (MiB)", 1024**2),
        ],
        "name",
        labels=labels,
        order_by="cpu_s",
        change_order=True,
        match_python_versions=reused,
        absolute_changes=True,
        evidence=reasons,
    )
    body += "</section><details><summary>Changed files and selection evidence</summary><p>Unmapped files have no recorded native-build consumer. Python modules, tests and runtime data need additional dependency models before using this for test selection.</p><ul>"
    files = {}
    for side, result in impact["sides"].items():
        for row in result["files"]:
            files.setdefault(row["path"], {})[side] = row
    for path, sides in sorted(files.items()):
        detail = "; ".join(
            f"{side}: {row['commands']} commands" for side, row in sides.items()
        )
        body += f"<li>{target_label(path)} — {detail}</li>"
    body += "</ul></details>"
    return body, impact
