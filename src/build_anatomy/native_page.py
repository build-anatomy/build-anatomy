"""Native target overview and details, sharing compiler-settings presentation."""

from __future__ import annotations

from html import escape

from .report import target_label
from .target_settings import render_target_settings


def _cell(value, scale=1, digits=1):
    return (
        '<td data-sort="">—</td>'
        if value is None
        else f'<td data-sort="{value}">{value / scale:.{digits}f}</td>'
    )


def _target_table(targets, scope):
    """One aggregation scope at a time keeps every metric visible on desktop.

    Render both views for offline use. Each keeps its own sort order and column
    scales; switching scope must not mix direct CPU with inclusive duration.
    """
    table_id = "native-targets" if scope == "direct" else "native-targets-inclusive"
    lines = [
        f'<div class="native-target-panel" data-work-scope="{scope}"'
        + (" hidden" if scope != "direct" else "")
        + ">",
        (
            "<p>Work and resource measurements cover <strong>this target’s own commands</strong>.</p>"
            if scope == "direct"
            else "<p>Work and resource measurements <strong>include prerequisite commands</strong>. "
            "Shared prerequisites appear in several rows; do not add these totals.</p>"
        ),
        '<div class="native-target-scroll">',
        f'<table id="{table_id}" data-native-targets="true"><thead><tr>',
        "<th>Target</th><th>Work (s)</th><th>CPU (s)</th><th>Peak RSS (MiB)</th><th>Output size (MiB)</th>",
        "</tr></thead><tbody>",
    ]
    for t in sorted(
        targets, key=lambda t: (-t[scope]["duration_s"], t["outputs"], t["id"])
    ):
        work = t[scope]
        # Full paths remain searchable even when not repeated underneath a long
        # name. Show the owning directory so same-name targets remain distinct.
        directories = sorted({o.rsplit("/", 1)[0] for o in t["outputs"] if "/" in o})
        context = t["kind"] + (" · " + t["subproject"] if t["subproject"] else "")
        search = escape(" ".join(t["outputs"]), quote=True)
        cpu = _cell(work["cpu_s"])
        if work["cpu_s"] is not None and work["cpu_measured"] < work["commands"]:
            cpu = cpu.replace(
                "</td>",
                f"<small>{work['cpu_measured']}/{work['commands']} measured</small></td>",
            )
        memory = _cell(work["peak_process_rss_bytes"], 2**20, 0).replace(
            "<td ",
            f'<td title="Peak of {work["rss_measured"]}/{work["commands"]} measured commands" ',
        )
        lines.append(
            f'<tr data-search="{search}"><td><a href="{t["filename"]}.html">'
            f"{target_label(t['name'], full_path=', '.join(t['outputs']))}</a>"
            f"<small>{escape(context)}</small>"
            + (
                f'<small class="native-target-directory">{escape(", ".join(directories))}</small>'
                if directories
                else ""
            )
            + "</td>"
            + _cell(work["duration_s"])
            + cpu
            + memory
            + _cell(t["size_bytes"], 2**20)
            + "</tr>"
        )
    return lines + ["</tbody></table></div></div>", ""]


def render_targets(analysis):
    lines = [
        "# Build targets",
        "",
        "Compare the work and output size of **libraries, executables, modules and generated targets**. "
        "For individual compilation and linking steps, use [Command timings](timing.html). "
        "Select a target for its sources, compiler settings and dependencies.",
        "",
        '<div class="header-controls native-target-controls">'
        '<label>Search targets <input type="search" data-filter-tables="native-targets native-targets-inclusive" '
        'placeholder="Name, kind, subproject or path"></label>'
        '<label>Work scope <select data-target-scope="true">'
        '<option value="direct">Own work</option>'
        '<option value="inclusive">Including prerequisites</option>'
        "</select></label></div>",
        "",
    ]
    targets = (analysis or {}).get("targets", [])
    for scope in ("direct", "inclusive"):
        lines += _target_table(targets, scope)
    lines += [
        '??? info "How to interpret these metrics"',
        "",
        "    **Work** sums command durations; it is not elapsed build time or compiler CPU. "
        "**Own work** excludes other targets’ prerequisites; ambiguous ownership is left unassigned. "
        "**Including prerequisites** includes shared libraries, generators and ordering dependencies. "
        "Only commands in the selected build contribute measurements.",
        "",
        "    **CPU** sums matched compiler measurements. **Peak RSS** is the largest measured process peak, "
        "not a sum or simultaneous memory use. Missing measurements are unknown; partial CPU coverage is shown in the cell "
        "and RSS coverage in its tooltip.",
        "",
        "    **Output size** always describes this target’s build-tree outputs, regardless of work scope. "
        "It does not include prerequisite artifacts or estimate installed package size. Cleaned files have unknown sizes.",
        "",
    ]
    if analysis:
        lines += [
            f"**{analysis['unassigned']['commands']} measured commands** have no unique logical owner. "
            "Their work remains in build-wide totals and applicable inclusive totals.",
            "",
        ]
        lines.extend(target_label(n) + "\n" for n in analysis["notes"])
        if analysis["ambiguous_commands"]:
            lines += [
                '??? warning "Shared commands with ambiguous direct ownership"',
                "",
            ]
            lines += [
                "    " + target_label(", ".join(a["outputs"])) + "\n"
                for a in analysis["ambiguous_commands"]
            ]
    lines += ["[Download native-target data](native-targets.json).", ""]
    return "\n".join(lines)


def render_target(target, analysis, settings):
    # Zensical derives its HTML title from the first heading. Keep that heading
    # literal: theme title extraction can decode escaped markup in names.
    lines = [
        "# Build target",
        "",
        target_label(target["name"]),
        "",
        "[← All build targets](../build_targets.html)",
        "",
        f"Kind: {target_label(target['kind'])} · Subproject: {target_label(target['subproject'] or 'Main project')}",
        "",
        "## Measured work",
        "",
        "| Scope | Command duration | Compiler CPU | CPU coverage | Peak process RSS |",
        "|---|---:|---:|---:|---:|",
    ]
    for scope in ("direct", "inclusive"):
        t = target[scope]
        cpu = "—" if t["cpu_s"] is None else f"{t['cpu_s']:.1f}s"
        rss = (
            "—"
            if t["peak_process_rss_bytes"] is None
            else f"{t['peak_process_rss_bytes'] / 2**20:.0f} MiB"
        )
        lines.append(
            f"| {scope.title()} | {t['duration_s']:.1f}s | {cpu} | {t['cpu_measured']}/{t['commands']} | {rss} |"
        )
    lines += [
        "",
        "Inclusive totals overlap between targets. CPU covers only matched compiler measurements; RSS is a maximum, never a sum.",
        "",
        "## Outputs",
        "",
        "| Build output | Size (MiB) |",
        "|---|---:|",
    ]
    for output in target["outputs"]:
        size = target["output_sizes"].get(output)
        size = "—" if size is None else f"{size / 2**20:.1f}"
        lines.append(f"| {target_label(output)} | {size} |")
    lines += [
        "",
        "Build-tree sizes are not installed package sizes. Missing files may have been cleaned.",
        "",
    ]
    if target["install_paths"]:
        lines += [
            "Configured installation destinations: "
            + ", ".join(target_label(p) for p in target["install_paths"]),
            "",
        ]
    by_id = {t["id"]: t for t in analysis["targets"]}
    for key, title in [
        ("prerequisites", "Prerequisite targets"),
        ("consumers", "Consumers"),
    ]:
        lines += ["## " + title, ""]
        for identity in target[key]:
            other = by_id[identity]
            lines.append(
                f"- [{target_label(other['name'])}]({other['filename'].split('/')[-1]}.html)"
            )
        if not target[key]:
            lines.append("None identified in the Ninja graph.")
        lines.append("")
    lines += [
        render_target_settings(
            settings, target["filename"].split("/")[-1] + ".settings.json"
        )
    ]
    if target["sources"] and not target["compile_groups"]:
        lines += [
            "",
            "## Sources",
            "",
            *["- " + target_label(s) for s in target["sources"]],
        ]
    return "\n".join(lines)
