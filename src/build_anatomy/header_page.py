"""Component overview and focused header rebuild-exposure detail pages."""

from __future__ import annotations

from html import escape
import json

from .header_components import CATEGORIES, component_payload, group_components
from .header_exposure import compare_headers
from .report import target_label


def _metric(row, field, count):
    value = row[field]
    if value is None:
        return '<td data-sort="">—</td>'
    coverage = (
        f" <small>({row[count]}/{row['compilation_units']} measured)</small>"
        if row[count] < row["compilation_units"]
        else ""
    )
    return f'<td data-sort="{value}">{value:.1f}{coverage}</td>'


def _explanation():
    return [
        '!!! info "Rebuild exposure, not header compilation cost"',
        "    These measurements sum the **whole compilation commands** that a changed header can invalidate. "
        "They do not measure time spent processing that header. Component totals use the union of affected commands, "
        "but overlap with other components and must not be added together.",
        "",
    ]


def _consumer_view(data):
    """Keep Python exports stable; select native consumer fields for native UI."""
    if not data or data.get("extensions") or not data.get("native_targets"):
        return data

    def row(value):
        return {
            **value,
            "extensions": value.get("native_targets", []),
            "extension_count": value.get("native_target_count", 0),
        }

    return {
        **data,
        "extensions": data["native_targets"],
        "consumer_label": "build targets",
        **{
            key: [row(v) for v in data.get(key, [])]
            for key in ("headers", "groups", "components", "units")
        },
        "summary": row(data.get("summary", {})),
    }


def render_headers(data: dict | None) -> str:
    data = _consumer_view(data)
    lines = ["# Header dependencies", "", *_explanation()]
    if data is None:
        return "\n".join(
            lines
            + [
                "Generate a report from a Ninja build directory to inspect header dependencies."
            ]
        )
    lines.extend(target_label(note) + "\n" for note in data["notes"])
    if data["status"] == "unavailable":
        return "\n".join(lines)
    if "components" not in data:
        group_components(data)
    summary = data["summary"]
    lines += [
        f"**{len(data['components']):,} components** · **{len(data['headers']):,} headers and included files** · "
        f"**{len(data['units']):,} compilation commands** · CPU measured for "
        f"{summary['cpu_measured_units']:,}/{summary['compilation_units']:,} commands.",
        "",
        "Select a component to inspect its headers, generated inputs and affected compilation units. "
        "CPython and system headers are summarized here; individual includes are available on their detail pages.",
        "",
    ]
    for category, title in CATEGORIES.items():
        components = [c for c in data["components"] if c["category"] == category]
        if not components:
            continue
        lines += [f"## {title}", ""]
        if category == "project":
            lines += [
                "Directory-based groups are a starting point, not inferred semantic ownership. A grouping configuration can refine them.",
                "",
            ]
        if category == "other":
            lines += [
                f"Unrecognized headers and automatic groups with fewer than {data['component_grouping']['min_headers']} headers. Nothing is discarded.",
                "",
            ]
        lines += [
            '<div class="size-table-scroll header-groups"><table><thead><tr>',
            f"<th>Component</th><th>Headers</th><th>Compilation units</th><th>Associated CPU (s)</th><th>Associated duration (s)</th><th>{data.get('consumer_label', 'extensions').capitalize()}</th>",
            "</tr></thead><tbody>",
        ]
        for c in components:
            lines.append(
                f'<tr><td><a href="{c["filename"]}.html">{target_label(c["name"])}</a></td><td>{c["headers"]}</td><td>{c["compilation_units"]}</td>'
                + _metric(c, "cpu_s", "cpu_measured_units")
                + _metric(c, "duration_s", "timed_units")
                + f"<td>{c['extension_count']}</td></tr>"
            )
        lines.extend(["</tbody></table></div>", ""])
    lines += [
        '??? info "Grouping and measurement details"',
        "",
        "    External dependencies and vendored subprojects are recognized from paths. "
        "Project groups use shallow source directories. These are path-based labels, not package-manager provenance.",
        "",
        f"    Automatic groups need at least {data['component_grouping']['min_headers']} headers; smaller and unrecognized groups go into Other. "
        "Explicit groups in the `[headers]` section of `build_anatomy.toml` are retained regardless of size. "
        "The first matching configuration rule wins; use patterns such as `source:scipy/spatial/ckdtree/*` and `build:scipy/spatial/ckdtree/*`.",
        "",
        "    Multi-output commands count once; separate compilations of the same source, including SIMD specializations, count separately. "
        "Partial measurements are subtotals. Associated duration sums command durations, not elapsed rebuild time. "
        "Linking and code generation are not included in these costs.",
        "",
        "    The invalidation model follows explicit, implicit and discovered inputs, including generated files. "
        "Order-only dependencies and validations do not trigger recompilation. "
        "An unchanged generated output with Ninja’s `restat` may stop downstream rebuilding. "
        "Ninja’s include lists are transitive; they do not reveal which header directly included another.",
        "",
        "For repeated sources and compiler variants, see [Build diagnostics](diagnostics.html#repeated-compilation).",
        "",
        "[Download complete header exposure data](header-exposure.json).",
        "",
    ]
    return "\n".join(lines)


def _header_table(payload, show_dependency=False):
    columns = [("path", "Header")]
    if show_dependency:
        columns.append(("dependency", "Dependency"))
    columns += [
        ("compilation_units", "Compilation units"),
        ("cpu_s", "Associated CPU (s)"),
        ("duration_s", "Associated duration (s)"),
        ("extension_count", payload.get("consumer_label", "extensions").capitalize()),
    ]
    return [
        f'<div id="header-exposure" data-show-dependency="{str(show_dependency).lower()}">',
        '<div class="header-controls"><label>Search <input id="header-search" type="search" placeholder="Path or dependency"></label>',
        f'<label>Show <select id="header-filter"><option value="all">All component headers</option><option value="generated">Generated headers</option><option value="universal">At least 90% of {payload.get("consumer_label", "extensions")}</option></select></label></div>',
        '<p id="header-count" aria-live="polite"></p>',
        '<div class="size-table-scroll"><table id="header-table" data-sortable-ready="true" data-report-table="true"><thead><tr>',
        *[
            f'<th scope="col" tabindex="0" data-key="{key}">{label} <span aria-hidden="true">↕</span></th>'
            for key, label in columns
        ],
        "</tr></thead><tbody></tbody></table></div>",
        '<div class="header-controls"><button id="header-prev" type="button">Previous</button><span id="header-page"></span><button id="header-next" type="button">Next</button></div>',
        '<section id="header-detail" tabindex="-1" aria-label="Selected header"></section>',
        "</div>",
        "<noscript>Enable JavaScript for the searchable header table, or download the complete JSON.</noscript>",
        '<script type="application/json" id="header-data">'
        + json.dumps(payload, separators=(",", ":")).replace("<", "\\u003c")
        + "</script>",
    ]


def render_component(data: dict, component: dict) -> str:
    data = _consumer_view(data)
    component = next(
        c for c in data["components"] if c["filename"] == component["filename"]
    )
    lines = [
        f"# {target_label(component['name'])}",
        "",
        "[← All header components](../headers.html)",
        "",
        *_explanation(),
    ]
    lines.extend(target_label(note) + "\n" for note in data["notes"])
    lines += ['<div class="report-metrics">']
    for label, value, context in (
        (
            "Headers",
            component["headers"],
            f"{component['generated_headers']} generated",
        ),
        (
            "Compilation units",
            component["compilation_units"],
            "Each command counted once",
        ),
        (
            "Associated CPU",
            "—" if component["cpu_s"] is None else f"{component['cpu_s']:.1f}s",
            f"{component['cpu_measured_units']}/{component['compilation_units']} measured",
        ),
        (
            data.get("consumer_label", "extensions").capitalize(),
            component["extension_count"],
            "Affected by these compilations",
        ),
    ):
        lines.append(
            f'<div class="report-card report-card--time"><span class="report-card-label">{label}</span><strong class="report-card-value">{value}</strong><span class="report-card-context">{context}</span></div>'
        )
    lines += [
        "</div>",
        "",
        "Search full paths, sort by affected work or fan-out, and select a header to inspect its compilation units. "
        f"The near-universal filter uses all {data.get('consumer_label', 'extensions')} in the build. Missing measurements are unknown, not zero.",
        "",
    ]
    if component["category"] == "other" and data["component_grouping"]["folded"]:
        lines += [
            "Smaller groups included here: "
            + ", ".join(target_label(n) for n in data["component_grouping"]["folded"])
            + ".",
            "",
        ]
    # Most readers only need CPython/toolchain totals. Keep their per-header
    # lists available without making them the default focus of those pages.
    collapsed = (
        component["category"] == "system" or component["name"] == "CPython C API"
    )
    if collapsed:
        lines += ['<details class="info"><summary>Inspect individual headers</summary>']
    lines += _header_table(
        component_payload(data, component), component["category"] == "other"
    )
    if collapsed:
        lines += ["</details>"]
    lines += [
        "",
        "[Download complete header exposure data](../header-exposure.json).",
        "",
    ]
    return "\n".join(lines)


def render_header_comparison(
    base: dict | None, head: dict | None, *, match_python_versions: bool = False
) -> str:
    data = compare_headers(base, head, match_python_versions=match_python_versions)
    text = "<h2>Header dependency changes</h2>"
    if data is None:
        return (
            text
            + "<p>Header dependency snapshots are not available for both builds. Older published reports must be regenerated to enable this comparison.</p>"
        )
    text += "<p>Newly observed and no-longer-observed header-to-compilation dependencies, matched by header and output paths. Counts include separate compilations of the same source. Changes in source layout, generated output names or build dependencies can also change these counts; they are not evidence of header parsing cost.</p>"
    if match_python_versions:
        text += '<p class="fine-print">Path matching ignores the CPython version tag where unambiguous, as in the target comparison. Platform and ABI flags remain significant.</p>'
    if data["partial"]:
        text += '<p class="note warning">Dependency coverage is partial in at least one build. Apparent additions or removals may reflect missing records.</p>'
    changes = data["changes"]
    if not changes:
        return (
            text
            + "<p>No changes in the available header-to-compilation dependencies.</p>"
        )
    text += f'<p class="fine-print">{len(changes)} changed headers, ordered by largest number of affected compilation units. Showing up to 100; complete snapshots are in comparison.json.</p>'
    text += '<div class="table-scroll"><table><thead><tr><th>Header</th><th>Dependency</th><th>Before</th><th>After</th><th>Added units</th><th>Removed units</th></tr></thead><tbody>'
    for row in changes[:100]:
        text += (
            "<tr>"
            + "".join(
                f"<td>{escape(str(row[k]))}</td>"
                for k in ("path", "dependency", "before", "after", "added", "removed")
            )
            + "</tr>"
        )
    return text + "</tbody></table></div>"
