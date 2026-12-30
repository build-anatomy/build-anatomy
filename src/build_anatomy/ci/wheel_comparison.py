"""Capture final-wheel observations once, then render without binaries or tools."""

from html import escape
from pathlib import Path
import time

from ..wheel_observations import read_wheel
from ..wheel_snapshot import encode_snapshot, decode_snapshot
from ..wheel_compare import compare_wheels
from ..wheel_report import render_wheel_report
from ..analyzers.evidence import validate_wheel_evidence


def select_wheel(output: Path) -> Path | None:
    wheels = sorted((output / "wheels").glob("*.whl"))
    return wheels[0] if len(wheels) == 1 else None


def retain(path: Path | None, result: dict, *, bloaty=False) -> None:
    """Optional attribution cannot turn a successful build into a failed build."""
    started = time.monotonic()
    if path is None:
        result["wheel_note"] = (
            "Final wheel is missing or ambiguous; detailed wheel comparison is unavailable."
        )
        return
    try:
        wheel = read_wheel(path, fingerprint=True)
        if wheel.archive_bytes != result.get("metrics", {}).get("wheel_size_bytes"):
            raise ValueError("Wheel size does not match the reported wheel")
        result["wheel_observation"] = encode_snapshot(wheel)
    except (OSError, ValueError):
        result["wheel_note"] = (
            "Final wheel observation could not be verified against the reported wheel size."
        )
        return
    if bloaty:
        try:
            from ..analyzers.options import Request
            from ..analyzers.capture import capture_wheel

            # Sections only, with the established limits and identical options
            # for both sides. This runs after all measured compilation work.
            evidence = capture_wheel(path, wheel, Request().runner())
            validate_wheel_evidence(evidence, wheel)
            result["wheel_evidence"] = evidence
        except (OSError, ValueError):
            result["wheel_note"] = (
                "Optional ELF section analysis is unavailable; wheel inventory comparison remains usable."
            )
    result["wheel_analysis_seconds"] = time.monotonic() - started


def section_explanation(rows):
    from ..analyzers.composition import composition

    groups = sorted(composition(rows), key=lambda r: -abs(r["file_bytes"]))
    changed = [r for r in groups if r["file_bytes"]]
    shown = changed[:3]
    remainder = sum(r["file_bytes"] for r in changed[3:])
    parts = []
    growth = sum(max(r["file_bytes"], 0) for r in groups)
    code = next(r["file_bytes"] for r in groups if r["key"] == "code")
    if growth and code > growth / 2:
        parts.append("Most measured section growth is in code sections.")
    parts += [f"{r['label']}: {r['file_bytes'] / 1000:+.1f} kB." for r in shown]
    if remainder:
        parts.append(f"Remaining categories: {remainder / 1000:+.1f} kB.")
    return " ".join(parts) or "No unpacked ELF section size change was measured."


def render_wheels(destination: Path, results: dict, *, comparable: bool) -> str:
    notes = [r["wheel_note"] for r in results.values() if r.get("wheel_note")]

    def unavailable(reason):
        return (
            "<p>"
            + escape(reason)
            + "</p>"
            + "".join(
                f'<p class="fine-print">{escape(n)}</p>' for n in dict.fromkeys(notes)
            )
        )

    if not comparable:
        return unavailable(
            "Comparable final wheels are unavailable; missing or different repair stages suppress package deltas."
        )
    if any(
        not results.get(side, {}).get("wheel_observation") for side in ("base", "head")
    ):
        return unavailable(
            "Detailed wheel observations were not retained for both builds."
        )
    try:
        wheels = [
            decode_snapshot(results[side]["wheel_observation"])
            for side in ("base", "head")
        ]
        if any(
            w.archive_bytes != results[side].get("metrics", {}).get("wheel_size_bytes")
            for side, w in zip(("base", "head"), wheels)
        ):
            raise ValueError("Wheel size mismatch")
        old_identity, new_identity = wheels[0].identity, wheels[1].identity
        if (
            old_identity is None
            or new_identity is None
            or old_identity.distribution != new_identity.distribution
        ):
            raise ValueError("Different wheel distributions")
    except (ValueError, KeyError, TypeError):
        return unavailable("Saved wheel observations are incompatible or invalid.")
    comparison = compare_wheels(*wheels)
    (destination / "wheel-comparison.html").write_text(render_wheel_report(*wheels))
    html = '<p><a href="wheel-comparison.html">Explore the full offline wheel comparison</a></p>'
    html += f"<p>Archive download change: {(wheels[1].archive_bytes - wheels[0].archive_bytes) / 1e6:+.1f} MB. Unpacked member change: {(wheels[1].uncompressed_bytes - wheels[0].uncompressed_bytes) / 1e6:+.1f} MB.</p>"
    # The standalone page supplies category/directory drill-down and all files;
    # this page only calls out the largest member contributions.
    largest = sorted(
        comparison["files"], key=lambda r: -abs(r["delta"]["uncompressed_bytes"])
    )[:5]
    evidence = []
    for side, wheel in zip(("base", "head"), wheels):
        item = results[side].get("wheel_evidence")
        try:
            if item is not None:
                validate_wheel_evidence(item, wheel)
            evidence.append(item)
        except (ValueError, KeyError, TypeError):
            evidence.append(None)
            notes.append("Invalid optional ELF evidence was omitted.")
    from ..analyzers.comparison import compare_evidence

    sections = compare_evidence(wheels[0], wheels[1], evidence[0], evidence[1])
    pairs = {(r["baseline_path"], r["candidate_path"]): r for r in sections["pairs"]}
    html += "<ul>"
    for row in largest:
        delta = row["delta"]["uncompressed_bytes"]
        if not delta:
            continue
        label = row["candidate_path"] or row["baseline_path"]
        html += f"<li><code>{escape(label)}</code>: {delta / 1000:+.1f} kB unpacked"
        pair = pairs.get((row["baseline_path"], row["candidate_path"]))
        if pair and pair["rows"] is not None:
            html += (
                "<details><summary>What grew?</summary><p>"
                + escape(section_explanation(pair["rows"]))
                + '</p><a href="wheel-elf.html">Detailed ELF section changes</a></details>'
            )
        html += "</li>"
    html += '</ul><p class="fine-print">Unpacked wheel members differ from build-tree files. ELF section bytes explain unpacked binary content, not ZIP compression changes. Categories use conventional section names, not inferred permissions.</p>'
    if any(evidence):
        details = []
        for pair in sections["pairs"]:
            details.append(
                f"<h2>{escape(pair['candidate_path'] or pair['baseline_path'])}</h2><p>{escape(pair['status'])}</p>"
            )
            if pair["rows"] is not None:
                details.append(
                    "<table><thead><tr><th>ELF section</th><th>File change (kB)</th><th>VM change (kB)</th></tr></thead><tbody>"
                )
                for row in pair["rows"]:
                    details.append(
                        f"<tr><td>{escape(row['label'])}</td><td>{row['file_bytes'] / 1000:+.1f}</td><td>{row['vm_bytes'] / 1000:+.1f}</td></tr>"
                    )
                details.append("</tbody></table>")
        from .compare import page

        (destination / "wheel-elf.html").write_text(
            page(
                "Wheel ELF section changes",
                '<p><a href="index.html">Back to PR comparison</a></p><p>File and VM bytes are different views; do not add them. VM bytes are not runtime memory use.</p>'
                + "".join(details),
            )
        )
        html += f'<p class="fine-print">ELF coverage: {sections["comparable_pairs"]} comparable binary pairs. Added, removed, incomplete or incompatible binaries do not receive section deltas.</p>'
    else:
        notes.append(
            "Optional ELF section evidence is unavailable; inventory changes are still shown."
        )
    notes.extend(sections["warnings"])
    html += "".join(
        f'<p class="fine-print">{escape(note)}</p>' for note in dict.fromkeys(notes)
    )
    return html
