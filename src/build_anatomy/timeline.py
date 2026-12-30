"""Timeline visualization for build traces."""

from __future__ import annotations

import json
import re
from collections import Counter
from pathlib import Path
from typing import Any


def load_trace(trace_path: Path) -> list[dict[str, Any]]:
    """Load trace events from a trace.json file.

    Args:
        trace_path: Path to the trace.json file

    Returns:
        List of trace event dictionaries
    """
    with open(trace_path) as f:
        return json.load(f)


def shorten_target_name(name: str) -> str:
    """Extract just the filename from a target name.

    Args:
        name: Full target path (e.g., 'scipy/optimize/_core.cpython-314.so')

    Returns:
        Filename only (e.g., '_core.cpython-314.so'), with 'meson-generated_' stripped
    """
    parts = name.replace("\\", "/").split("/")
    filename = parts[-1] if parts else name
    # Strip meson-generated_ prefix if present
    if filename.startswith("meson-generated_"):
        filename = filename[len("meson-generated_") :]
    return filename


def detect_package_name(events: list[dict[str, Any]]) -> str | None:
    """Auto-detect the Python package directory name from trace event paths.

    Looks at extension module outputs (.cpython-*.so, .pyd, etc.) and finds
    the most common top-level directory, skipping known non-package prefixes
    like 'src/'.

    Args:
        events: List of trace event dictionaries with 'name' keys.

    Returns:
        Detected package name, or None if no extension modules found.
    """
    ext_pattern = re.compile(r"\.(so|pyd)$")
    top_dirs: list[str] = []
    for event in events:
        path = event["name"].replace("\\", "/")
        if not ext_pattern.search(path):
            continue
        parts = path.split("/")
        if len(parts) < 2:
            continue
        top = parts[0]
        # Skip known non-package prefixes
        if top in ("src", "build"):
            top = parts[1] if len(parts) > 2 else top
        top_dirs.append(top)
    if not top_dirs:
        return None
    most_common, _count = Counter(top_dirs).most_common(1)[0]
    return most_common


def get_submodule(name: str, project_name: str | None = None) -> str | None:
    """Extract the submodule from a target path.

    Args:
        name: Full target path (e.g., 'numpy/random/_generator.cpython-314.so')
        project_name: Package name (e.g., 'numpy'). If None, auto-detected
            from the first path component.

    Returns:
        Submodule name (e.g., 'random'), 'submodules' for subprojects,
        or None for root-level files (e.g., numpy/__init__.py)
    """
    parts = name.replace("\\", "/").split("/")
    # Check for submodules/subprojects directory
    if "subprojects" in parts or "submodules" in parts:
        return "submodules"
    # Use project_name if provided, otherwise auto-detect from first component
    pkg = project_name or (parts[0] if len(parts) >= 2 else None)
    if pkg is None:
        return None
    try:
        parts_lower = [p.lower() for p in parts]
        pkg_idx = parts_lower.index(pkg.lower())
        if pkg_idx + 1 < len(parts):
            candidate = parts[pkg_idx + 1]
            # If it's a file (contains '.'), it's a root-level target
            if "." in candidate:
                return None
            return candidate
    except ValueError:
        pass
    return None


def generate_timeline_image(
    trace_path: Path,
    output_path: Path,
    *,
    project_name: str | None = None,
) -> Path:
    """Write a deterministic, self-contained SVG (timestamps are microseconds).

    One rectangle per execution preserves overlap and zero-duration markers;
    detailed exploration remains available in the unchanged Perfetto trace.
    No user text is interpreted as XML, styling or a URL.
    """
    import hashlib
    import math
    import xml.etree.ElementTree as ET

    def clean(value):
        # XML 1.0 excludes control characters and unpaired Unicode surrogates.
        return "".join(
            c
            for c in str(value)
            if c in "\t\n\r"
            or 0x20 <= ord(c) <= 0xD7FF
            or 0xE000 <= ord(c) <= 0xFFFD
            or 0x10000 <= ord(c) <= 0x10FFFF
        )

    def add(parent, tag, text=None, **attrs):
        node = ET.SubElement(
            parent, tag, {k.replace("_", "-"): clean(v) for k, v in attrs.items()}
        )
        if text is not None:
            node.text = clean(text)
        return node

    events = [e for e in load_trace(trace_path) if e.get("ph", "X") == "X"]
    for event in events:
        if not all(math.isfinite(event[k]) for k in ("ts", "dur")) or event["dur"] < 0:
            raise ValueError("Timeline intervals must be finite and nonnegative")
    project_name = detect_package_name(events) or project_name
    lanes = sorted({(e.get("pid", 0), e["tid"]) for e in events})
    rows = {lane: i for i, lane in enumerate(lanes)}
    groups = sorted({get_submodule(e["name"], project_name) or "Other" for e in events})
    palette = (
        "#85b9df",
        "#f5bc78",
        "#93cd9e",
        "#e89b9c",
        "#baabe0",
        "#d2b698",
        "#e6b2d7",
        "#abc6c6",
    )
    colors = {
        g: palette[
            int.from_bytes(hashlib.sha256(clean(g).encode()).digest()[:2])
            % len(palette)
        ]
        for g in groups
    }
    colors["Other"] = colors["submodules"] = "#c9ced6"
    left, top, width, row_height = 130, 85, 1050, 30
    bottom = top + max(1, len(lanes)) * row_height
    height = bottom + 65 + math.ceil(len(groups) / 5) * 28
    root = ET.Element(
        "svg",
        {
            "xmlns": "http://www.w3.org/2000/svg",
            "viewBox": f"0 0 {left + width + 25} {height}",
            "role": "img",
            "aria-labelledby": "timeline-title timeline-description",
        },
    )
    add(root, "title", "Build timeline", id="timeline-title")
    add(
        root,
        "desc",
        "Build commands plotted against elapsed time in seconds, with one row per "
        "execution lane. Bar widths show command durations; bars that overlap "
        "horizontally ran concurrently. Colors group commands by project component. "
        "Each bar has a title containing its full target name and duration. "
        "The trace.json download provides the underlying timing data for Perfetto.",
        id="timeline-description",
    )
    add(root, "rect", x=0, y=0, width="100%", height="100%", fill="#ffffff", rx=6)
    content = add(
        root, "g", font_family="system-ui, sans-serif", font_size=13, fill="#202938"
    )
    add(
        content,
        "text",
        "Build timeline",
        x=left,
        y=30,
        font_size=20,
        font_weight="bold",
    )
    if events:
        start = min(e["ts"] for e in events) / 1e6
        end = max(e["ts"] + e["dur"] for e in events) / 1e6
        span = end - start
        scale = width / (span or 1)
        raw_tick = (span or 1) / 8
        power = 10 ** math.floor(math.log10(raw_tick))
        step = next(m * power for m in (1, 2, 5, 10) if m * power >= raw_tick)
        add(content, "text", f"{span:.1f}s elapsed · {len(lanes)} lanes", x=left, y=55)
        tick = math.ceil(start / step) * step
        while tick <= end + step * 0.001:
            x = left + (tick - start) * scale
            add(
                content,
                "line",
                x1=f"{x:.2f}",
                x2=f"{x:.2f}",
                y1=top - 10,
                y2=bottom,
                stroke="#d9dee7",
            )
            add(
                content,
                "text",
                f"{tick:g}s",
                x=f"{x:.2f}",
                y=bottom + 23,
                text_anchor="middle",
            )
            tick += step
        for lane, row in rows.items():
            add(
                content,
                "text",
                f"Process {lane[0]} · {lane[1]}",
                x=left - 10,
                y=top + row * row_height + 18,
                text_anchor="end",
            )
        for event in events:
            x = left + (event["ts"] / 1e6 - start) * scale
            y = top + rows[(event.get("pid", 0), event["tid"])] * row_height
            bar_width = max(1, event["dur"] / 1e6 * scale)
            group = add(content, "g")
            details = [event["name"], f"Duration: {event['dur'] / 1e6:.6g}s"]
            details.extend(
                f"{key}: {value}"
                for key, value in sorted(event.get("args", {}).items())
            )
            add(group, "title", "\n".join(details))
            add(
                group,
                "rect",
                x=f"{x:.2f}",
                y=y,
                width=f"{bar_width:.2f}",
                height=24,
                rx=2,
                fill=colors[get_submodule(event["name"], project_name) or "Other"],
                stroke="#ffffff",
                stroke_width="0.5",
            )
            if bar_width >= 80:
                name = shorten_target_name(event["name"])
                limit = int(bar_width / 8) - 2
                label = name if len(name) <= limit else name[: limit - 1] + "…"
                add(group, "text", label, x=f"{x + 5:.2f}", y=y + 17, font_size=12)
    else:
        add(content, "text", "No measured executions", x=left, y=top)
    for i, group in enumerate(groups):
        x, y = left + (i % 5) * 210, bottom + 50 + (i // 5) * 28
        add(content, "rect", x=x, y=y, width=15, height=15, fill=colors[group])
        label = add(content, "text", group[:23], x=x + 22, y=y + 13)
        add(label, "title", group)
    output_path = Path(output_path).with_suffix(".svg")
    ET.ElementTree(root).write(output_path, encoding="utf-8", xml_declaration=True)
    return output_path
