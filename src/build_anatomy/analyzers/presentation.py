"""Data-only ELF evidence presentation for native and Python build reports."""

from __future__ import annotations

from html import escape
from importlib.resources import files
import json

from .bloaty import SECTION_KEY, SYMBOL_KEY, COMPILEUNIT_KEY
from .composition import composition


def terminal_summary(evidence: dict) -> str:
    c = evidence["coverage"]
    return (
        f"Bloaty: {c['analyzed_files']}/{c['candidate_files']} binaries, "
        f"{c['analyzed_bytes']:,}/{c['candidate_bytes']:,} candidate bytes analyzed; "
        f"{c['failed_files']} failed, {c['skipped_files']} skipped, {c['unavailable_files']} unavailable."
    )


def render_panel(model: dict | None) -> str:
    if model is None:
        return ""

    # Encode bytes as strings for exact BigInt accounting in JavaScript, and
    # escape script delimiters even though this is an application/json element.
    def portable(value):
        if isinstance(value, int) and not isinstance(value, bool):
            return str(value)
        if isinstance(value, dict):
            return {k: portable(v) for k, v in value.items()}
        if isinstance(value, (tuple, list)):
            return [portable(v) for v in value]
        return value

    payload = (
        json.dumps(
            portable(
                {
                    k: v
                    for k, v in model.items()
                    if k not in {"output_links", "target_links"}
                }
            ),
            ensure_ascii=True,
        )
        .replace("<", "\\u003c")
        .replace(">", "\\u003e")
        .replace("&", "\\u0026")
    )
    assets = files("build_anatomy").joinpath("assets")
    cards = []
    for group in model["groups"]:
        c = group["coverage"]
        problems = " · ".join(
            f"{c[key + '_files']} {key}"
            for key in ("failed", "skipped", "unavailable")
            if c[key + "_files"]
        )
        cards.append(
            f'<div class="report-card report-card--size">'
            f'<span class="report-card-label">{escape(group["name"])}</span>'
            f'<strong class="report-card-value">{c["analyzed_files"]} / {c["candidate_files"]} binaries analyzed</strong>'
            f'<span class="report-card-context">{c["analyzed_bytes"] / 1e6:.1f} / {c["candidate_bytes"] / 1e6:.1f} MB of candidate inputs</span>'
            + (
                f'<span class="report-card-context">{problems}</span>'
                if problems
                else ""
            )
            + "</div>"
        )
    return f"""<section id="bloaty-analysis" class="bloaty-panel">
<style>{assets.joinpath("bloaty-report.css").read_text()}</style>
<h2>Coverage</h2><div class="bloaty-coverage">{"".join(cards)}</div>
<p>Bloaty attributes binary content to ELF sections such as code, constants and debug information. File bytes describe ELF content on disk. VM bytes describe address-space contributions, not runtime memory use. These are alternative views and should not be added together.</p>
<h2>Binary contents</h2>
<p>File-size composition groups conventional ELF section names. Other includes symbol tables, unwind information, headers, gaps and unrecognized sections. The table starts with the largest VM sizes, so debug-only bytes do not dominate the ranking.</p>
<div data-elf="overview"></div>
<div class="bloaty-controls"><label>Find binary <input type="search" data-elf="filter"></label></div>
<div data-elf="binaries"></div>
<h3 data-elf="selected">Section breakdown</h3><p class="bloaty-path"><code data-elf="path"></code></p><p class="bloaty-note" data-elf="note"></p><div data-elf="composition"></div>
<div data-elf="symbols"></div>
<div data-elf="sources"></div>
<details class="bloaty-sections"><summary>All ELF sections</summary><div data-elf="sections"></div></details>
<script type="application/json" id="bloaty-data">{payload}</script>
</section>"""


def build_view(run) -> dict | None:
    """Project only saved evidence, counting physical build outputs once per stage."""
    from pathlib import PurePosixPath
    from .evidence import coverage

    records, members, target_links, output_links = [], {}, {}, {}
    seen = {}
    for artifact in run.artifacts:
        if SECTION_KEY not in artifact.extensions:
            continue
        physical = (artifact.stage, artifact.alias_of or artifact.id)
        identity = seen.get(physical)
        if identity is None:
            identity = str(len(records))
            seen[physical] = identity
            stage = (
                "Wheel contents"
                if artifact.stage == "wheel-member"
                else "Build outputs"
            )
            # External paths can only be skipped. Do not publish private roots.
            label = (
                artifact.path
                if not PurePosixPath(artifact.path).is_absolute()
                else PurePosixPath(artifact.path).name
            )
            records.append(
                dict(
                    id=identity,
                    path=label,
                    stage=stage,
                    sections=artifact.extensions[SECTION_KEY]["data"],
                    symbols=artifact.extensions.get(SYMBOL_KEY, {}).get("data"),
                    compileunits=artifact.extensions.get(COMPILEUNIT_KEY, {}).get(
                        "data"
                    ),
                    composition=composition(
                        artifact.extensions[SECTION_KEY]["data"]["rows"]
                    ),
                )
            )
            members.setdefault(stage, []).append(
                dict(
                    file_bytes=artifact.file_bytes or 0, extensions=artifact.extensions
                )
            )
        for target in artifact.targets:
            target_links.setdefault(target, identity)
        if artifact.root == "build":
            output_links[artifact.path] = identity
    if not records:
        return None
    return dict(
        records=records,
        groups=[
            dict(
                name=stage,
                coverage=coverage(items),
                composition=composition(
                    [
                        row
                        for record in records
                        if record["stage"] == stage
                        for row in record["sections"]["rows"]
                    ]
                ),
            )
            for stage, items in sorted(members.items())
        ],
        target_links=target_links,
        output_links=output_links,
    )


def check_capture(run) -> None:
    """Call after outputs are written so failed optional analysis stays reviewable."""
    model = build_view(run)
    if model is not None:
        counts = [g["coverage"] for g in model["groups"]]
        if sum(c["failed_files"] for c in counts) and not sum(
            c["analyzed_files"] for c in counts
        ):
            raise ValueError(
                "Bloaty failed for every attempted eligible binary; requested outputs were preserved"
            )


def target_link(model: dict | None, *, target=None, output=None, prefix="../") -> str:
    if model is None:
        return ""
    identity = (
        model["target_links"].get(target)
        if target is not None
        else model["output_links"].get(output)
    )
    if identity is None:
        return ""
    return f"\n\n[View ELF sections]({prefix}binary_sizes.html#binary-{identity})\n"
