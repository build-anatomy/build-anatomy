"""A data-only view model and shared offline component for optional ELF evidence."""

from __future__ import annotations

from html import escape
from importlib.resources import files
import json

from .bloaty import SECTION_KEY, SYMBOL_KEY


def wheel_view(evidence: dict) -> dict:
    records = []
    for i, member in enumerate(evidence["members"]):
        records.append(
            dict(
                id=str(i),
                path=member["path"],
                stage="Wheel contents",
                sections=member["extensions"][SECTION_KEY]["data"],
                symbols=member["extensions"].get(SYMBOL_KEY, {}).get("data"),
            )
        )
    return dict(
        mode="inspect",
        groups=[dict(name="Wheel contents", coverage=evidence["coverage"])],
        records=records,
        links={record["path"]: record["id"] for record in records},
    )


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
        json.dumps(portable(model), ensure_ascii=True)
        .replace("<", "\\u003c")
        .replace(">", "\\u003e")
        .replace("&", "\\u0026")
    )
    assets = files("build_anatomy").joinpath("assets")
    notes = []
    for group in model["groups"]:
        c = group["coverage"]
        notes.append(
            f"<p>{escape(group['name'])}: {c['analyzed_files']}/{c['candidate_files']} binaries analyzed · {c['analyzed_bytes'] / 1e6:.1f}/{c['candidate_bytes'] / 1e6:.1f} MB of candidate inputs · {c['failed_files']} failed · {c['skipped_files']} skipped · {c['unavailable_files']} unavailable.</p>"
        )
    return f"""<section id="bloaty-analysis" class="bloaty-panel">
<style>{assets.joinpath("bloaty-report.css").read_text()}</style>
<h2>ELF binary size analysis</h2>{"".join(notes)}
<p>File bytes describe unpacked ELF content. VM bytes describe address-space contributions, not runtime memory use. These are alternative views; neither should be added to ZIP sizes.</p>
<div class="bloaty-controls"><label>ELF metric <select data-elf="metric"><option value="file_bytes">File size (kB)</option><option value="vm_bytes">VM size (kB)</option></select></label><label>Find binary <input type="search" data-elf="filter"></label></div>
<div data-elf="overview"></div><div data-elf="binaries"></div>
<h3 data-elf="selected">Section breakdown</h3><p data-elf="note"></p><div data-elf="sections"></div>
<div data-elf="symbols"></div>
<script type="application/json" id="bloaty-data">{payload}</script>
<script>{assets.joinpath("bloaty-report.js").read_text()}</script>
</section>"""
