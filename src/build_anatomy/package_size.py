"""Present a compact wheel-size breakdown instead of a per-file inventory."""

from __future__ import annotations

from html import escape
import re

from .report import target_label


KINDS = {
    "binary": "Largest binaries",
    "tests": "Test suite",
    "python": "Python code",
    "data": "Data files",
    "remainder": "Remainder",
}


def megabytes(value: int) -> str:
    return "<0.1" if 0 < value < 100_000 else f"{value / 1_000_000:.1f}"


def share(value: int, total: int) -> str:
    percent = 100 * value / total if total else 0
    return "<0.1%" if 0 < percent < 0.1 else f"{percent:.1f}%"


def distribution(data: dict, key: str, title: str, description: str) -> str:
    total = data[key]
    parts = [
        f'<section class="size-panel" aria-label="{title}">',
        f'<h2>{title}</h2><strong class="size-total">{escape(megabytes(total))} MB</strong>',
        f"<p>{description}</p>",
        '<div class="size-distribution">',
    ]
    # Keep one group order across both bars. Areas represent each view's share,
    # not absolute bytes across the two bars; totals are shown above each one.
    for group in data["groups"]:
        if not total or not group[key]:
            continue
        label = (
            f"{group['label']}: {megabytes(group[key])} MB · {share(group[key], total)}"
        )
        parts.append(
            f'<a class="size-segment size-kind-{group["kind"]}" '
            f'href="#size-{group["id"]}" style="flex-basis:{100 * group[key] / total:.8f}%" '
            f'title="{escape(label, quote=True)}" aria-label="{escape(label, quote=True)}"></a>'
        )
    parts.extend(["</div>", "</section>"])
    return "\n".join(parts)


def render_package_size(data: dict | None, *, build_type: str | None = None) -> str:
    lines = ["# Package Size", ""]
    if data is None:
        return "\n".join(
            lines
            + [
                '!!! info "No wheel supplied"',
                "    Generate the report with `--wheel path/to/package.whl` to see download and installed-size breakdowns.",
                "    CI wheel reports include this page automatically. No installation or additional build is needed.",
            ]
        )
    if build_type:
        lines.extend([f"Build configuration: {target_label(build_type)}.", ""])
    lines.extend(
        [
            f"Contents of {target_label(data['wheel'])} · **{data['file_count']:,} files**.",
            "",
            '<div class="package-size-overview">',
            distribution(
                data,
                "wheel_bytes",
                "Wheel archive",
                "Download size, including ZIP bookkeeping.",
            ),
            distribution(
                data,
                "installed_bytes",
                "Installed contents",
                "Unpacked file bytes, before installer additions.",
            ),
            "</div>",
            '<div class="size-legend" aria-label="Content categories">',
        ]
    )
    for kind, label in KINDS.items():
        if any(group["kind"] == kind for group in data["groups"]):
            lines.append(
                f'<span><i class="size-swatch size-kind-{kind}" aria-hidden="true"></i>{label}</span>'
            )
    lines.extend(
        [
            "</div>",
            "",
            "Each bar represents 100% of its total. Hover over a segment for its size; select it to find the corresponding row.",
            "",
            "## Largest contributors",
            "",
            f"Up to {data['top_binaries']} largest binaries by unpacked size are listed separately, including bundled libraries. "
            "Tests and Python code are grouped across the entire wheel. Rows start in descending installed-size order; click a heading to sort.",
            "",
            '<div class="size-table-scroll"><table>',
            '<thead><tr><th>Component</th><th data-sort-method="report-number">Files</th>'
            '<th data-sort-method="report-number">Wheel (MB)</th>'
            '<th data-sort-method="report-number">Installed (MB)</th>'
            '<th data-sort-method="report-number">Installed share</th></tr></thead><tbody>',
        ]
    )
    for group in data["groups"]:
        # ABI tags repeat across almost every extension. Keep the module path
        # readable here, with the exact installed filename available on hover.
        display = re.sub(
            r"\.(?:cpython-[^.]+|cp\d+[^.]*)\.(so|pyd)$", r".\1", group["label"]
        )
        label = (
            target_label(display, full_path=group["label"])
            if group["kind"] == "binary"
            else escape(group["label"])
        )
        proportion = (
            group["installed_bytes"] / data["installed_bytes"]
            if data["installed_bytes"]
            else 0
        )
        lines.append(
            f'<tr id="size-{group["id"]}"><td><span class="size-component"><i class="size-swatch size-kind-{group["kind"]}" aria-hidden="true"></i>{label}</span></td>'
            f'<td data-sort="{group["file_count"]}">{group["file_count"]:,}</td>'
            f'<td data-sort="{group["wheel_bytes"]}">{escape(megabytes(group["wheel_bytes"]))}</td>'
            f'<td data-sort="{group["installed_bytes"]}">{escape(megabytes(group["installed_bytes"]))}</td>'
            f'<td class="size-share" data-sort="{proportion}">'
            f'<span class="size-share-bar size-kind-{group["kind"]}" style="width:{100 * proportion:.8f}%" aria-hidden="true"></span>'
            f"<span>{escape(share(group['installed_bytes'], data['installed_bytes']))}</span></td></tr>"
        )
    lines.extend(
        [
            "</tbody></table></div>",
            "",
            '!!! info "How to read these sizes"',
            "    Installed contents are the sum of uncompressed wheel members, not filesystem block allocation or the size of dependencies. "
            "Installers may add bytecode, entry-point scripts and metadata. Wheel sizes use the existing ZIP entries; nothing is extracted or recompressed.",
            "",
            '??? info "What belongs in each group?"',
            "    - **Test suite:** test/testing directories, test modules and native test helpers, including their fixtures and data.",
            "    - **Python code:** `.py`, `.pyi`, and any packaged bytecode outside the test suite.",
            "    - **Data files:** recognized data/resource formats and data directories outside tests.",
            "    - **Remainder:** smaller binaries, headers, other sources, package metadata, scripts and unclassified files. "
            "ZIP bookkeeping is included here for the wheel total only.",
            "",
            "[Download the complete size accounting](wheel-size.json), including every file's group and exact byte counts.",
        ]
    )
    return "\n".join(lines)
