"""Present build diagnostics with inspectable evidence and bounded claims."""

from __future__ import annotations

from html import escape
import json

from .package_size import megabytes
from .report import target_label


def _time(value) -> str:
    return "—" if value is None else f"{value:.1f}s"


def _notes(check: dict) -> list[str]:
    # Render external filenames/errors as literal text, including Markdown
    # metacharacters. A PR can control its compilation database and filenames.
    return [f"{target_label(note)}\n" for note in check["notes"]]


def render_diagnostics(data: dict | None, *, include_installation=True) -> str:
    lines = ["# Build diagnostics", ""]
    if data is None:
        return "\n".join(
            lines
            + [
                "No diagnostic inputs were supplied. Generate a report from a build directory, optionally with `--wheel`."
            ]
        )
    native = {t["id"]: t for t in data.get("native_targets", [])}
    compilation, ordering, installation = (
        data[key] for key in ("compilation", "ordering", "installation")
    )
    lines.extend(
        [
            "Review likely correctness problems and opportunities to reduce build work or package size. "
            "Findings do not fail the build: compiler variants, separate module state and development libraries may be intentional.",
            "",
            '<div class="report-metrics diagnostic-metrics">',
        ]
    )
    for check, label, count, note, anchor in (
        (
            compilation,
            "Repeated sources",
            len(compilation["findings"]),
            "Inspect settings before sharing objects",
            "repeated-compilation",
        ),
        (
            ordering,
            "Missing ordering",
            len(ordering["findings"]),
            "Potential clean parallel-build failures",
            "generated-file-ordering",
        ),
        (
            installation,
            "Files to review",
            installation["flagged_files"],
            "Installed wheel contents",
            "unexpected-installed-files",
        ),
    ):
        if check is installation and not include_installation:
            continue
        value = "—" if check["status"] == "unavailable" else str(count)
        lines.append(
            f'<a class="report-card report-card--time" href="#{anchor}"><span class="report-card-label">{label}</span>'
            f'<strong class="report-card-value">{value}</strong><span class="report-card-context">{note} · {check["status"]}</span></a>'
        )
    lines.extend(["</div>", "", "## Repeated compilation", ""])
    lines += _notes(compilation)
    if compilation["status"] != "unavailable":
        lines.extend(
            [
                "Sources with more than one output command in the compilation database, ordered by measured work. "
                "**Work** sums command durations in the selected build; it is neither CPU time nor elapsed-build savings. "
                "Unmeasured targets remain visible.",
                "",
            ]
        )
        if not compilation["findings"]:
            lines.extend(
                [
                    "No repeated source compilations found in the usable database entries.",
                    "",
                ]
            )
        else:
            lines.extend(
                [
                    "| Source | Outputs | Settings | Measured work |",
                    "|--------|--------:|----------|--------------:|",
                ]
            )
            for i, finding in enumerate(compilation["findings"]):
                settings = f"{finding['configurations']} variants"
                if finding["unknown_configurations"]:
                    settings += f", {finding['unknown_configurations']} unknown"
                if finding["matching_groups"]:
                    settings += "; some match"
                lines.append(
                    f'| <a href="#repeated-{i}">{target_label(finding["source"])}</a> | {len(finding["outputs"])} | {settings} | {_time(finding["work_s"])} |'
                )
            lines.extend(
                [
                    "",
                    '!!! info "Matching settings are a sharing candidate"',
                    "    Comparison ignores output and dependency-file destinations, but preserves compiler/launcher, working directory, flag order, include paths, defines and ABI options. "
                    "Response files and unsupported command syntax are marked unknown. Matching settings do not prove objects can safely share runtime state.",
                    "",
                ]
            )
            for i, finding in enumerate(compilation["findings"]):
                detail_start = len(lines)
                summary = f"{finding['measured_commands']} measured commands · **{_time(finding['work_s'])}** total work. "
                if finding["matching_groups"]:
                    summary += (
                        f"Repeated measured work within matching settings: **{_time(finding['repeated_work_s'])}** "
                        "(retaining the slowest copy in each group; investigate before treating this as removable work)."
                    )
                else:
                    summary += "Settings differ or could not be compared. Inspect the arguments before deciding whether compilation can be shared."
                lines.extend(
                    [
                        f'<h3 id="repeated-{i}">{target_label(finding["source"])}</h3>',
                        "",
                        summary,
                        "",
                        "| Output | Settings | Duration | Direct consumers |"
                        + (" Native targets |" if native else ""),
                        "|--------|----------|---------:|------------------|"
                        + ("---|" if native else ""),
                    ]
                )
                for item in finding["outputs"]:
                    variant = (
                        "Unknown" if item["variant"] is None else f"{item['variant']}"
                    )
                    consumers = (
                        "<br>".join(target_label(name) for name in item["consumers"])
                        or "—"
                    )
                    logical = (
                        "<br>".join(
                            f"[{target_label(native[t]['name'])}]({native[t]['filename']}.html)"
                            for t in item.get("native_targets", [])
                            if t in native
                        )
                        or "—"
                    )
                    lines.append(
                        f"| {target_label(item['output'])} | {variant} | {_time(item['duration_s'])} | {consumers} |"
                        + (f" {logical} |" if native else "")
                    )
                lines.extend(["", '??? info "Compiler settings and full commands"', ""])
                for item in finding["outputs"]:
                    settings = item["configuration"]
                    lines.append(
                        f"    **{target_label(item['output'])}** · directory {target_label(item['directory'])}"
                    )
                    lines.append("")
                    if settings is not None:
                        # JSON keeps argument boundaries evident, unlike joining
                        # tokens with spaces and inventing ambiguous shell text.
                        lines.append(
                            f"    Compared arguments: {target_label(json.dumps(settings, ensure_ascii=False))}"
                        )
                    else:
                        lines.append("    Settings could not be compared reliably.")
                    lines.extend(
                        [
                            "",
                            f"    Original command: {target_label(json.dumps(item['command'], ensure_ascii=False))}",
                            "",
                        ]
                    )
                # Large libraries can repeat hundreds of sources. Keep each
                # evidence block collapsed; its table link targets the heading
                # inside, which browsers reveal when following the fragment.
                title = escape(finding["source"]).translate(
                    {ord(char): f"&#{ord(char)};" for char in "|`*_[]!\\\n\r"}
                )
                block = lines[detail_start:]
                lines[detail_start:] = (
                    [f'??? info "{title}"', ""]
                    + ["    " + line if line else "" for line in block]
                    + [""]
                )
    lines.extend(["## Generated-file ordering", ""])
    lines += _notes(ordering)
    if ordering["status"] != "unavailable":
        lines.extend(
            [
                f"Checked {ordering['coverage']['valid']} commands with valid compiler dependency records, including cached commands outside the selected invocation. "
                "The declared graph includes explicit, implicit, order-only and available dyndep edges. "
                "Compiler-discovered edges are excluded from the ordering check; validations do not establish ordering.",
                "",
            ]
        )
        if ordering["findings"]:
            lines.extend(
                [
                    '!!! warning "Generated inputs lack a declared ordering path"',
                    "    These commands consumed a generated file without a declared dependency path to its producer. "
                    "An existing file or cached dependency record may hide the issue; a clean parallel build can race. "
                    "Declare the generated input or a dependency on its producer in the build system, then verify a clean parallel build.",
                    "",
                    "| Consumer | Generated input | Producer |",
                    "|----------|-----------------|----------|",
                ]
            )
            for finding in ordering["findings"]:
                lines.append(
                    f"| {target_label(finding['consumer'])} | {target_label(finding['input'])} | {target_label(finding['producer'])} |"
                )
        else:
            lines.extend(
                [
                    "No missing ordering paths found in the available valid dependency records.",
                    "",
                ]
            )
    if not include_installation:
        return "\n".join(
            lines + ["", "[Download all diagnostic evidence](diagnostics.json).", ""]
        )
    lines.extend(["", "## Unexpected installed files", ""])
    lines += _notes(installation)
    if installation["status"] != "unavailable":
        lines.extend(
            [
                "Review build intermediates, caches, bytecode, static/import libraries and separate debug symbols. "
                "Headers, ordinary source files, tests and data are not flagged just for being present. "
                "Development libraries and test fixtures can be intentional; check downstream consumers before removing files.",
                "",
                "Sizes describe wheel members and unpacked payload, before installer additions. "
                "Findings can overlap with identical-binary groups, so their sizes should not be added together. "
                "See [Package Size](package_size.html) for the complete distribution.",
                "",
            ]
        )
        if not installation["findings"] and not installation["duplicates"]:
            lines.extend(["No suspicious installed files found by these checks.", ""])
        for finding in installation["findings"]:
            lines.extend(
                [
                    f"### {finding['reason']}",
                    "",
                    f"{len(finding['files'])} files · {escape(megabytes(finding['installed_bytes']))} MB installed · {escape(megabytes(finding['wheel_bytes']))} MB in the wheel.",
                    "",
                    '<div class="size-table-scroll"><table><thead><tr><th>File</th><th>Installed (MB)</th><th>Wheel (MB)</th></tr></thead><tbody>',
                ]
            )
            for file in finding["files"]:
                lines.append(
                    f'<tr><td>{target_label(file["path"])}</td><td data-sort="{file["installed_bytes"]}">{escape(megabytes(file["installed_bytes"]))}</td>'
                    f'<td data-sort="{file["wheel_bytes"]}">{escape(megabytes(file["wheel_bytes"]))}</td></tr>'
                )
            lines.extend(["</tbody></table></div>", ""])
        if installation["duplicates"]:
            lines.extend(
                [
                    "### Identical binaries",
                    "",
                    "Contents were verified by SHA-256 after filtering by ZIP size and CRC. "
                    "Different names or installation locations may serve different loader requirements; identical bytes alone do not prove a copy is removable.",
                    "",
                    '<div class="size-table-scroll"><table><thead><tr><th>Copies</th><th>Files</th><th>Repeated installed (MB)</th></tr></thead><tbody>',
                ]
            )
            for finding in installation["duplicates"]:
                files = "<br>".join(target_label(name) for name in finding["files"])
                lines.append(
                    f'<tr><td>{len(finding["files"])}</td><td>{files}</td><td data-sort="{finding["repeated_bytes"]}">{escape(megabytes(finding["repeated_bytes"]))}</td></tr>'
                )
            lines.extend(["</tbody></table></div>", ""])
    lines.extend(["", "[Download all diagnostic evidence](diagnostics.json).", ""])
    return "\n".join(lines)
