"""Regenerate the manual's static SVG illustrations (standard library only).

Run ``pixi run python -m tools.docs_diagrams``. Timelines deliberately use
teaching values, never measurements from a particular machine. Wide and narrow
variants keep native SVG text readable without JavaScript or remote assets.
"""

from html import escape
from pathlib import Path

DESTINATION = Path(__file__).resolve().parents[1] / "docs/assets/diagrams"
INK = "#172a46"
MUTED = "#52647e"
COLORS = {
    "blue": ("#eaf1ff", "#2459ce"),
    "teal": ("#e2f5f2", "#14685f"),
    "purple": ("#f1ecff", "#694aa0"),
    "gray": ("#f3f5f8", "#52647e"),
}


class Figure:
    def __init__(self, width, height, title, description):
        self.parts = [
            f'<svg xmlns="http://www.w3.org/2000/svg" width="{width}" height="{height}" '
            f'viewBox="0 0 {width} {height}" role="img" aria-labelledby="title description">',
            f'<title id="title">{escape(title)}</title><desc id="description">{escape(description)}</desc>',
            '<defs><marker id="arrow" viewBox="0 0 8 8" refX="7" refY="4" '
            'markerWidth="7" markerHeight="7" orient="auto-start-reverse">'
            '<path d="M0 0L8 4L0 8" fill="#8095b2"/></marker></defs>',
            f'<rect width="{width}" height="{height}" rx="12" fill="#fff"/>',
            '<g font-family="Inter, system-ui, sans-serif">',
        ]

    def text(self, x, y, text, size=16, color=INK, bold=False, anchor="middle"):
        self.parts.append(
            f'<text x="{x}" y="{y}" font-size="{size}" fill="{color}" '
            f'text-anchor="{anchor}" font-weight="{650 if bold else 400}">{escape(text)}</text>'
        )

    def box(self, x, y, width, title, subtitle="", color="blue", height=66):
        fill, stroke = COLORS[color]
        self.parts.append(
            f'<rect x="{x}" y="{y}" width="{width}" height="{height}" '
            f'rx="8" fill="{fill}" stroke="{stroke}" stroke-opacity=".35"/>'
        )
        self.text(
            x + width / 2,
            y + (29 if subtitle else height / 2 + 5),
            title,
            color=stroke,
            bold=True,
        )
        if subtitle:
            self.text(x + width / 2, y + 49, subtitle, size=13, color=MUTED)

    def arrow(self, path):
        self.parts.append(
            f'<path d="{path}" fill="none" stroke="#8095b2" stroke-width="1.7" marker-end="url(#arrow)"/>'
        )

    def save(self, name):
        (DESTINATION / f"{name}.svg").write_text(
            "\n".join(self.parts + ["</g></svg>\n"])
        )


def publication(narrow):
    f = Figure(
        360 if narrow else 700,
        500 if narrow else 290,
        "Two inputs to one published site",
        "Build Reports uploads retained HTML. CI on main builds the manual and homepage. Assembly combines both; publishing deploys that assembled site.",
    )
    if narrow:
        f.box(25, 20, 310, "Build Reports", "Weekly or manual refresh")
        f.arrow("M180 86V110")
        f.box(25, 116, 310, "Retained reports", "Successful uploads", "purple")
        f.box(25, 212, 310, "CI on main", "Docs + homepage", "teal")
        f.arrow("M335 149H349V337H291")
        f.arrow("M180 278V305")
        f.box(70, 311, 220, "Assemble site", color="teal", height=52)
        f.arrow("M180 363V393")
        f.box(70, 399, 220, "Publish to Pages", height=52)
        f.text(180, 480, "Publish alone reuses the assembled site.", 13, MUTED)
    else:
        f.box(20, 30, 190, "Build Reports", "Weekly or manual")
        f.box(265, 30, 200, "Retained reports", "Successful uploads", "purple")
        f.box(20, 170, 190, "CI on main", "Docs + homepage", "teal")
        f.box(315, 170, 160, "Assemble site", color="teal")
        f.box(525, 170, 155, "Publish to Pages")
        f.arrow("M210 63H258")
        f.arrow("M365 96V163")
        f.arrow("M210 203H308")
        f.arrow("M475 203H518")
        f.text(
            350,
            272,
            "A refresh supplies reports to the next assembly, not to an already published site.",
            14,
            MUTED,
        )
    f.save("publication" + ("-narrow" if narrow else ""))


def architecture(narrow):
    width = 360 if narrow else 700
    f = Figure(
        width,
        830 if narrow else 610,
        "Observations, analysis and consumers",
        "Drivers run builds; readers collect Ninja, backend and optional capture or wheel observations. A BuildRun can be analyzed directly or saved and loaded. Reports and comparisons consume analysis; Parquet projects archived observations.",
    )
    if narrow:
        f.box(20, 15, 320, "CLI / build drivers", "Run a build or read an existing one")
        f.arrow("M180 81V106")
        f.box(20, 112, 320, "Readers → BuildRun", "Ninja + backend + optional evidence")
        f.arrow("M180 178V203")
        f.box(20, 209, 320, "Save / load + validate", "Portable archive", "purple")
        f.arrow("M180 275V300")
        f.arrow("M340 145H351V339H340")
        f.box(20, 306, 320, "Analyze", "Work, dependencies and artifacts", "teal")
        f.arrow("M180 372V397")
        f.box(20, 403, 320, "Render report", "HTML, diagrams and timeline")
        f.arrow("M340 339H351V524H340")
        f.box(20, 491, 320, "Comparison data", "Public summary + details")
        f.arrow("M20 242H8V622H20")
        f.box(
            20,
            589,
            320,
            "Optional Parquet export",
            "Projects archive observations",
            "purple",
        )
        f.text(180, 703, "Live observations can go directly", 15, MUTED)
        f.text(180, 726, "to analysis; saving is optional.", 15, MUTED)
        f.text(180, 775, "Readers and replay do not build.", 15, INK, True)
    else:
        f.box(20, 20, 205, "CLI / build drivers", "Existing or fresh build")
        f.box(
            265,
            20,
            410,
            "Readers → BuildRun",
            "Ninja, Meson/CMake, optional capture and wheel",
        )
        f.arrow("M225 53H258")
        f.box(60, 170, 245, "Portable archive", "Save observations", "purple")
        f.box(405, 170, 245, "Analyze", "Work, dependencies, artifacts", "teal")
        f.arrow("M470 86V163")
        f.arrow("M345 86V125H183V163")
        f.arrow("M305 203H398")
        f.text(352, 185, "load", 13, MUTED)
        f.text(352, 224, "+ validate", 12, MUTED)
        f.box(30, 350, 240, "Optional Parquet export", "Archive observations", "purple")
        f.box(310, 350, 165, "Render report", "HTML + timeline")
        f.box(500, 350, 180, "Comparison data", "Summary + details")
        f.arrow("M183 236V343")
        f.arrow("M528 236V295H392V343")
        f.arrow("M528 295H590V343")
        f.text(
            350,
            478,
            "Save once; analyze the same observations after build cleanup.",
            17,
            INK,
            True,
        )
        f.text(
            350,
            514,
            "Readers do not configure or compile. Drivers own build execution.",
            15,
            MUTED,
        )
        f.text(
            350,
            545,
            "Parquet projects records; it does not depend on rendered HTML.",
            15,
            MUTED,
        )
    f.save("architecture" + ("-narrow" if narrow else ""))


def schedule(narrow, critical):
    width = 360 if narrow else 700
    f = Figure(
        width,
        (400 if critical else 470) if narrow else 360,
        "Illustrative quickstart schedule",
        "Two workers: left takes 2 seconds, right takes 3, then combine takes 1. Elapsed time is 4 seconds; summed action work is 6 seconds. Right then combine is the critical chain. These are teaching values, not measurements.",
    )
    f.text(width / 2, 28, "Illustrative timings · not measured", 14, MUTED)
    if not critical:
        if narrow:
            f.box(15, 55, 155, "left.txt", "prepare · 2 s", height=60)
            f.box(190, 55, 155, "right.txt", "prepare · 3 s", "teal", height=60)
            f.box(90, 150, 180, "bundle.txt", "combine · 1 s", "purple", height=60)
            f.arrow("M92 115V130H180V144")
            f.arrow("M267 115V130H180")
        else:
            f.box(30, 55, 180, "left.txt", "prepare · 2 s", height=60)
            f.box(245, 55, 180, "right.txt", "prepare · 3 s", "teal", height=60)
            f.box(500, 55, 180, "bundle.txt", "combine · 1 s", "purple", height=60)
            f.arrow("M120 115V136H475V85H494")
            f.arrow("M425 85H494")
    top = (265 if narrow else 182) if not critical else (100 if narrow else 100)
    x0 = 85 if narrow else 110
    step = (width - x0 - 20) / 4
    f.text(12, top + 22, "Worker 1", 13, MUTED, anchor="start")
    f.text(12, top + 74, "Worker 2", 13, MUTED, anchor="start")
    for i in range(5):
        x = x0 + i * step
        f.parts.append(
            f'<path d="M{x} {top - 13}V{top + 92}" stroke="#dce5f1" stroke-dasharray="3 4"/>'
        )
        f.text(x, top - 23, str(i) + " s", 12, MUTED)
    for lane, start, duration, label, color in [
        (0, 0, 2, "left", "blue"),
        (1, 0, 3, "right", "teal"),
        (0, 3, 1, "combine", "purple"),
    ]:
        x, y = x0 + start * step, top + lane * 52
        fill, stroke = COLORS[color]
        f.parts.append(
            f'<rect x="{x}" y="{y}" width="{duration * step}" height="35" rx="5" fill="{fill}" stroke="{stroke}"/>'
        )
        f.text(
            x + duration * step / 2, y + 22, label, 14 if narrow else 15, stroke, True
        )
        if critical and label in ("right", "combine"):
            f.parts.append(
                f'<rect x="{x + 3}" y="{y + 3}" width="{duration * step - 6}" height="29" rx="3" fill="none" stroke="#694aa0" stroke-width="2" stroke-dasharray="5 3"/>'
            )
    if critical:
        f.text(x0 + 2.5 * step, top + 22, "idle", 12, MUTED)
        f.parts.append(
            f'<path d="M{x0} {top + 106}v8h{4 * step}v-8" fill="none" stroke="{INK}"/>'
        )
        f.text((width + x0) / 2, top + 138, "Elapsed: 4 s", 15, INK, True)
        y = top + 183
        f.text(
            width / 2,
            y,
            "Critical chain: right → combine",
            16,
            COLORS["purple"][1],
            True,
        )
        f.text(width / 2, y + 30, "Summed work: 2 + 3 + 1 = 6 s", 15, MUTED)
        if narrow:
            f.text(180, y + 69, "Worker 1 waits for right before combine.", 13, MUTED)
    else:
        f.text(
            width / 2,
            top + 130,
            "Combine starts only after both inputs finish.",
            13 if narrow else 16,
            MUTED,
        )
    f.save(
        ("critical-path" if critical else "quickstart") + ("-narrow" if narrow else "")
    )


def archives(narrow):
    width = 360 if narrow else 700
    f = Figure(
        width,
        660 if narrow else 400,
        "What survives build cleanup",
        "Saved observations support replayed reports. The portable archive does not contain original binaries or a compiler toolchain, and cannot recover CPU or memory measurements that were never captured.",
    )
    f.box(20, 20, width - 40, "Save before cleaning", "build-anatomy save", "purple")
    if narrow:
        rows = [
            (
                20,
                125,
                320,
                "Retained observations",
                "teal",
                [
                    "Commands and durations",
                    "Valid dependency observations",
                    "Captured CPU/RSS and file sizes",
                ],
            ),
            (
                20,
                295,
                320,
                "Replayable results",
                "blue",
                [
                    "Reports and dependency analysis",
                    "Comparisons from saved context",
                    "No compiler invocation",
                ],
            ),
            (
                20,
                465,
                320,
                "Not in the archive",
                "gray",
                [
                    "Original binaries and sources",
                    "Compilers or native libraries",
                    "Measurements never captured",
                ],
            ),
        ]
    else:
        rows = [
            (
                20,
                145,
                210,
                "Observations",
                "teal",
                ["Commands and durations", "Dependencies", "Captured CPU/RSS, sizes"],
            ),
            (
                245,
                145,
                210,
                "Replay",
                "blue",
                ["Reports and analysis", "Comparisons", "No compiler invocation"],
            ),
            (
                470,
                145,
                210,
                "Not retained",
                "gray",
                [
                    "Binaries and sources",
                    "Compiler toolchain",
                    "Uncaptured measurements",
                ],
            ),
        ]
    for x, y, w, title, color, items in rows:
        f.box(x, y, w, title, color=color, height=40)
        for i, item in enumerate(items):
            f.text(x + w / 2, y + 70 + 25 * i, item, 14, MUTED)
    if not narrow:
        f.arrow("M125 86V138")
        f.arrow("M230 165H238")
        f.text(
            350,
            360,
            "An archive preserves observations, not a rebuildable environment.",
            16,
            INK,
            True,
        )
    f.save("archives" + ("-narrow" if narrow else ""))


def main():
    DESTINATION.mkdir(parents=True, exist_ok=True)
    for narrow in (False, True):
        publication(narrow)
        architecture(narrow)
        schedule(narrow, False)
        schedule(narrow, True)
        archives(narrow)


if __name__ == "__main__":
    main()
