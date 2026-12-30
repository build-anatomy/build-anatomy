"""Interactive, self-contained view of observed jobs and modeled dependencies."""

from __future__ import annotations

from html import escape
import json
import math

from .report import target_label


def activity_chart(data: dict) -> str:
    width, left, right, top, bottom = 920, 52, 900, 24, 178
    elapsed = data["elapsed_s"] or 1
    maximum = max(1, data["peak_jobs"], data["configured_jobs"] or 0)

    def x(t):
        return left + (right - left) * t / elapsed

    def y(n):
        return bottom - (bottom - top) * n / maximum

    parts = [
        '<div class="parallelism-chart"><div class="parallelism-canvas">',
        f'<svg viewBox="0 0 {width} 270" role="img" '
        'aria-label="Concurrent Ninja jobs plotted against elapsed build time in '
        "seconds. The highlighted series and bars below the chart mark a selected "
        "dependency-model critical path at its observed execution times. "
        "Use the Inspect time slider to read concurrency and active path commands "
        'without relying on color or a pointer.">',
    ]
    tail = x(data["tail_start_s"])
    parts.append(
        f'<rect x="{tail:.3f}" y="{top}" width="{max(0, right - tail):.3f}" height="{bottom - top}" fill="#fff2dc"/>'
    )
    for jobs in range(0, maximum + 1, max(1, math.ceil(maximum / 5))):
        parts.append(
            f'<path d="M {left} {y(jobs):.3f} H {right}" stroke="#dde4ee"/><text x="44" y="{y(jobs) + 4:.3f}" text-anchor="end">{jobs}</text>'
        )
    parts.append('<text x="52" y="15">Active jobs</text>')
    for i in range(6):
        time = elapsed * i / 5
        parts.append(
            f'<text x="{x(time):.3f}" y="197" text-anchor="middle">{time:.1f}s</text>'
        )
    for key, color in (("jobs", "#6b9fdf"), ("path_jobs", "#d08a2e")):
        path = [f"M {left} {bottom}"]
        for segment in data["segments"]:
            path.extend(
                [
                    f"L {x(segment['start_s']):.3f} {y(segment[key]):.3f}",
                    f"L {x(segment['end_s']):.3f} {y(segment[key]):.3f}",
                ]
            )
        path.append(f"L {right} {bottom} Z")
        parts.append(f'<path d="{" ".join(path)}" fill="{color}" fill-opacity=".7"/>')
    if data["configured_jobs"]:
        level = y(data["configured_jobs"])
        parts.append(
            f'<path d="M {left} {level:.3f} H {right}" stroke="#344663" stroke-width="2" stroke-dasharray="6 4"/>'
        )
        parts.append(
            f'<text x="{right}" y="{level - 6:.3f}" text-anchor="end">Configured: {data["configured_jobs"]} jobs</text>'
        )
    parts.append(
        '<text x="52" y="222">Selected model path · observed execution times</text>'
    )
    # Use ordinary HTML links over the chart, not SVG <a> elements. Zensical's
    # instant navigation rewrites href properties while loading a page, but
    # SVGAnimatedString href properties are read-only and abort that navigation.
    # Percentages use the SVG viewBox so the links scale with the chart.
    links = []
    for command in data["commands"]:
        if not command["selected_path"]:
            continue
        start = x(command["start_ms"] / 1000)
        size = x(command["end_ms"] / 1000) - start
        label = f"{command['name']}: {command['duration_ms'] / 1000:.1f}s"
        links.append(
            f'<a class="parallelism-path-link" href="#parallel-command-{command["id"]}" '
            f'aria-label="{escape(label, quote=True)}" title="{escape(label, quote=True)}" '
            f'style="left: {100 * start / width:.5f}%; width: {100 * size / width:.5f}%; '
            f'top: {100 * 231 / 270:.5f}%; height: {100 * 15 / 270:.5f}%"></a>'
        )
    parts.extend(
        [
            '<line class="parallelism-cursor" x1="52" x2="52" y1="24" y2="246" stroke="#344663" stroke-width="1"/>',
            "</svg>",
            *links,
            "</div></div>",
        ]
    )
    # Embed data rather than fetching it: downloaded file:// reports must work.
    # Escape '<' so a target containing '</script>' cannot terminate this block.
    payload = json.dumps(
        {
            "elapsed_s": data["elapsed_s"],
            "segments": data["segments"],
            "path": [c for c in data["commands"] if c["selected_path"]],
        }
    ).replace("<", "\\u003c")
    parts.extend(
        [
            f'<label class="parallelism-slider">Inspect time <input type="range" min="0" max="{data["elapsed_s"]}" step="0.001" value="0" aria-label="Inspect build time"></label>',
            '<p class="parallelism-readout" aria-live="polite">Move over the chart or use the slider to inspect concurrency.</p>',
            f'<script type="application/json" class="parallelism-data">{payload}</script>',
        ]
    )
    return "\n".join(parts)


def observations(data: dict) -> list[str]:
    commands, model = data["commands"], data["model"]
    by_id = {c["id"]: c for c in commands}
    notes = []
    critical = [c for c in commands if c["critical"] and c["duration_ms"] > 0]
    if critical:
        longest = max(critical, key=lambda c: c["duration_ms"])
        notes.append(
            f"**Dependency bottleneck to inspect:** {target_label(longest['name'])} contributes {longest['duration_ms'] / 1000:.1f}s on a modeled critical path."
        )
    noncritical = [c for c in commands if c["slack_s"] and c["duration_ms"] >= 5000]
    if noncritical:
        command = max(noncritical, key=lambda c: c["duration_ms"])
        notes.append(
            f"**Long does not necessarily mean critical:** {target_label(command['name'])} takes {command['duration_ms'] / 1000:.1f}s but has {command['slack_s']:.1f}s of model slack. Inspect critical commands and the observed tail before prioritizing it."
        )
    if model.get("barriers"):
        barrier = model["barriers"][0]
        command = by_id[barrier["command_id"]]
        notes.append(
            f"**Dependency barrier:** {target_label(command['name'])} precedes {barrier['commands']} measured commands ({barrier['work_s']:.1f} command-seconds downstream). Inspect whether its consumers really need that ordering."
        )
    tail = sorted(commands, key=lambda c: -c["tail_overlap_s"])
    if tail and data["tail_s"] >= 1:
        command = tail[0]
        notes.append(
            f"**End-of-build tail:** {target_label(command['name'])} runs for {command['tail_overlap_s']:.1f}s of the final {data['tail_s']:.1f}s with at most {data['tail_threshold']} active jobs. "
            + (
                "Its manifest command enables LTO; inspect its compiler/linker time."
                if command["uses_lto"]
                else "Inspect this command and its prerequisites; it need not be model-critical."
            )
        )
    for command in critical:
        libraries = [
            p for p in command.get("order_only_deps", []) if p.endswith((".a", ".lib"))
        ]
        if libraries and any(p.endswith((".o", ".obj")) for p in command["outputs"]):
            notes.append(
                f"**Ordering to review:** {target_label(command['name'])} has an order-only dependency on {target_label(libraries[0])}. Check whether compiling this object actually requires the archive to finish."
            )
            break
    bounds = {b["jobs"]: b["lower_bound_s"] for b in data["bounds"]}
    if bounds and bounds[4] == bounds[8]:
        notes.append(
            f"**Scaling limit in the model:** four and eight job slots have the same {bounds[4]:.1f}s lower bound. More slots cannot lower this dependency floor; this is not a prediction of actual speedup."
        )
    elif bounds and bounds[8] > model["critical_path_s"]:
        notes.append(
            f"**Total work matters too:** at eight job slots, the {bounds[8]:.1f}s work-based floor exceeds the {model['critical_path_s']:.1f}s dependency floor. "
            "Reducing work outside the critical path can still help a worker-limited build. These are bounds, not runtime forecasts."
        )
    return notes


def command_table(commands: list[dict]) -> str:
    headers = ["Duration (s)", "Model slack (s)", "Start gap (s)", "Finish (s)"]
    parts = ['<div class="parallelism-table"><table><thead><tr><th>Command</th>']
    parts.extend(f'<th data-sort-method="report-number">{h}</th>' for h in headers)
    parts.append("</tr></thead><tbody>")
    for command in commands:
        membership = (
            "Selected critical path"
            if command["selected_path"]
            else "Other critical path"
            if command["critical"]
            else "Not model-critical"
            if command["critical"] is False
            else "Model unavailable"
        )
        detail = f"{membership} · {command['rule']}" + (
            f" · pool: {command['pool']}" if command["pool"] else ""
        )
        parts.append(
            f'<tr id="parallel-command-{command["id"]}"><td>{target_label(command["name"])}<small>{escape(detail)}</small></td>'
        )
        for value in (
            command["duration_ms"] / 1000,
            command["slack_s"],
            command["start_gap_s"],
            command["end_ms"] / 1000,
        ):
            parts.append(
                "<td>—</td>"
                if value is None
                else f'<td data-sort="{value}">{value:.1f}</td>'
            )
        parts.append("</tr>")
    parts.append("</tbody></table></div>")
    return "\n".join(parts)


def render_parallelism(data: dict | None) -> str:
    lines = ["# Critical Path and Parallelism Analysis", ""]
    if data is None:
        return "\n".join(
            lines
            + [
                "Supply a build directory containing `.ninja_log` for observed scheduling and `build.ninja` for the dependency model."
            ]
        )
    model = data["model"]
    cp = model["critical_path_s"]
    cards = [
        (
            "Observed elapsed",
            f"{data['elapsed_s']:.1f}s",
            "First command start to last finish",
        ),
        (
            "Model critical path",
            "—" if cp is None else f"{cp:.1f}s",
            "Dependency-only duration floor",
        ),
        ("Total work", f"{data['work_s']:.1f}s", "Command-seconds, not CPU-seconds"),
        (
            "Average concurrent jobs",
            f"{data['average_jobs']:.2f}",
            "Total work / observed elapsed",
        ),
        (
            "Peak concurrent jobs",
            str(data["peak_jobs"]),
            "Observed, not the configured limit",
        ),
        (
            "End-of-build tail",
            f"{data['tail_s']:.1f}s",
            f"Final stretch with ≤{data['tail_threshold']} jobs",
        ),
    ]
    lines.append('<div class="report-metrics parallelism-metrics">')
    for title, value, note in cards:
        lines.append(
            f'<div class="report-card report-card--time"><span class="report-card-label">{title}</span><strong class="report-card-value">{value}</strong><span class="report-card-context">{note}</span></div>'
        )
    lines.extend(
        [
            "</div>",
            "",
            '!!! info "A dependency model, not an observed critical chain"',
            "    The model uses manifest, dynamic and compiler-discovered dependencies. "
            "It holds measured command durations fixed and ignores worker limits, pools and resource contention. "
            "Slack is how much a command could grow without extending this dependency-only duration, not how long Ninja actually waited. "
            "Zero slack identifies critical-path membership; tied paths can mean speeding up one command alone does not shorten the build.",
            "",
        ]
    )
    for note in model["notes"]:
        lines.extend([f"> {escape(note)}", ""])
    lines.extend(
        [
            "## Parallelism over time",
            "",
            "Blue shows active Ninja commands; orange highlights one selected model path at its observed execution times. "
            "The pale background marks the end tail. Job counts are not CPU utilization: a command can use several threads or wait for I/O.",
            "",
        ]
    )
    jobs = data["configured_jobs"]
    if jobs is None:
        lines.extend(
            [
                "**Configured parallelism: unknown.** Supply `--ninja-jobs N` when you know the original job limit. CPU count and peak concurrency are not substitutes.",
                "",
            ]
        )
    elif jobs == 0:
        lines.extend(["**Configured parallelism: unlimited (`-j0`).**", ""])
    else:
        lines.extend(
            [
                f"**Configured parallelism: {jobs} job slots.** The dashed line marks this limit.",
                "",
            ]
        )
    lines.extend(
        [
            '<div class="parallelism-explorer">',
            activity_chart(data),
            "</div>",
            "",
            f"The tail begins at {data['tail_start_s']:.1f}s and never again exceeds {data['tail_threshold']} jobs "
            f"(half the {'configured limit' if jobs else 'observed peak'}, rounded down, with a minimum of one).",
            "",
            "## What to inspect",
            "",
        ]
    )
    notes = observations(data)
    lines.extend(
        [f"- {note}" for note in notes]
        or ["No specific bottleneck candidate is identifiable from these measurements."]
    )
    if data["bounds"]:
        lines.extend(
            [
                "",
                "## Worker-count lower bounds",
                "",
                "`max(critical path, total work / job slots)` is an optimistic lower bound with fixed measured durations. "
                "It is not a rescheduling simulation or a forecast for another CPU count; measured durations themselves can change with contention.",
                "",
                "| Job slots | Model lower bound (s) |",
                "| ---: | ---: |",
            ]
        )
        lines.extend(
            f"| {b['jobs']} | {b['lower_bound_s']:.1f} |" for b in data["bounds"]
        )
    commands = data["commands"]
    selected = {c["id"] for c in commands if c["selected_path"]}
    for key, count in (("duration_ms", 15), ("tail_overlap_s", 5), ("start_gap_s", 5)):
        selected.update(
            c["id"] for c in sorted(commands, key=lambda c: -(c[key] or 0))[:count]
        )
    shortlist = sorted(
        (c for c in commands if c["id"] in selected),
        key=lambda c: (
            c["slack_s"] if c["slack_s"] is not None else math.inf,
            -c["duration_ms"],
            c["id"],
        ),
    )
    lines.extend(
        [
            "",
            "## Commands to inspect",
            "",
            "Selected path plus the 15 longest commands, five largest tail overlaps, and five largest start gaps. "
            "**Start gap** is observed start minus the latest known prerequisite finish (or the first build start). "
            "It includes scheduler, pool, load and other delays; incomplete dependencies can inflate it. Do not sum overlapping gaps or interpret them as avoidable build time.",
            "",
            command_table(shortlist),
            "",
            '??? info "Model scope and limitations"',
            "    - Explicit, implicit and order-only prerequisites constrain the model. Phony aliases have zero cost; multi-output executions count once. Validations do not order their requesting command.",
            f"    - {model.get('loaded_dyndeps', 0)} available dyndep files were incorporated. "
            f"Valid compiler dependency records cover {model.get('compiler_dependencies', {}).get('valid', 0)} "
            f"of {model.get('compiler_dependencies', {}).get('expected', 0)} relevant commands, "
            f"adding {model.get('compiler_dependencies', {}).get('added_edges', 0)} generated-file edges beyond the manifest. "
            "Source and system headers have no producing command and add no model duration.",
            "    - Pool capacities, jobserver limits, load limits, compiler threading and memory contention affect the observed schedule but are not modeled as dependency edges.",
            "    - The latest invocation is inferred from Ninja's timestamps. Compacted or combined logs can mix runs. Use a fresh build log for reliable comparisons; inconsistent graphs/timestamps suppress model metrics.",
            "    - A partial or failed build describes only completed, logged commands, not the remaining work. Clean/unmeasured prerequisites have zero model duration.",
            "",
            "[Download all command metrics and activity intervals](parallelism.json). "
            "Dependency semantics follow the [Ninja manual](https://ninja-build.org/manual.html).",
        ]
    )
    pooled = {c["pool"] for c in commands if c["pool"]}
    if pooled:
        lines.extend(
            [
                "",
                "### Recorded pools",
                "",
                "Pool constraints are excluded from the dependency-only bound.",
                "",
                "| Pool | Depth | Commands |",
                "| --- | ---: | ---: |",
            ]
        )
        lines.extend(
            f"| {target_label(pool)} | {model.get('pools', {}).get(pool, 'Unknown')} | {sum(c['pool'] == pool for c in commands)} |"
            for pool in sorted(pooled)
        )
    return "\n".join(lines)
