"""Timeline visualization for build traces."""

from __future__ import annotations

import json
import re
from collections import Counter
from pathlib import Path
from typing import Any

import matplotlib.pyplot as plt
import matplotlib.patches as mpatches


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
    figsize: tuple[float, float] | None = None,
    dpi: int = 150,
    colormap: str = "tab20",
) -> Path:
    """Generate a static PNG timeline image from a trace.json file.

    Args:
        trace_path: Path to the trace.json file
        output_path: Path where the PNG should be saved
        project_name: Package name (e.g., 'numpy') for submodule detection.
            If None, auto-detected from target paths.
        figsize: Figure size (width, height) in inches. Auto-calculated if None.
        dpi: Resolution in dots per inch
        colormap: Matplotlib colormap name for coloring bars

    Returns:
        Path to the generated PNG file
    """
    events = load_trace(trace_path)

    if not events:
        raise ValueError("No events found in trace file")

    # Auto-detect package name from extension module paths
    detected_name = detect_package_name(events)
    if detected_name is not None:
        project_name = detected_name

    # Extract unique thread IDs and sort them
    tids = sorted(set(event["tid"] for event in events))
    tid_to_row = {tid: i for i, tid in enumerate(tids)}
    num_threads = len(tids)

    # Convert timestamps from microseconds to seconds
    # Find time range for x-axis
    min_ts = min(event["ts"] for event in events) / 1_000_000
    max_ts = max((event["ts"] + event["dur"]) for event in events) / 1_000_000

    # Collect unique submodules and assign colors
    # None represents root-level files (e.g., scipy/__init__.py)
    submodules_with_none = set(
        get_submodule(event["name"], project_name) for event in events
    )
    submodules = sorted(s for s in submodules_with_none if s is not None)
    cmap = plt.get_cmap(colormap)
    submodule_colors: dict[str | None, str | tuple[float, float, float, float]] = {}
    color_idx = 0
    for submod in submodules:
        if submod == "submodules":
            submodule_colors[submod] = "#d3d3d3"  # Light gray
        else:
            submodule_colors[submod] = cmap(color_idx % 20 / 20)
            color_idx += 1
    # Root-level files get light gray, excluded from legend
    submodule_colors[None] = "#d3d3d3"

    # Auto-calculate figure size if not provided
    if figsize is None:
        width = max(16, (max_ts - min_ts) / 5)  # Scale width with duration
        height = max(6, num_threads * 0.6 + 2)  # Scale height with threads
        figsize = (min(width, 24), min(height, 20))  # Cap at reasonable size

    fig, ax = plt.subplots(figsize=figsize)

    # Draw bars for each event
    for event in events:
        tid = event["tid"]
        row = tid_to_row[tid]
        start = event["ts"] / 1_000_000  # Convert to seconds
        duration = event["dur"] / 1_000_000
        name = shorten_target_name(event["name"])
        submod = get_submodule(event["name"], project_name)

        # Color by submodule
        color = submodule_colors[submod]

        # Draw the bar
        ax.barh(
            row,
            duration,
            left=start,
            height=0.8,
            color=color,
            edgecolor="white",
            linewidth=0.5,
        )

        # Add label if bar is wide enough
        if duration > (max_ts - min_ts) * 0.02:  # Only label if > 2% of total width
            # Truncate label to fit
            max_chars = int(duration / (max_ts - min_ts) * 100)
            label = name[:max_chars] + "..." if len(name) > max_chars else name
            ax.text(
                start + duration / 2,
                row,
                label,
                ha="center",
                va="center",
                fontsize=13,
                color="black",
                clip_on=True,
            )

    # Configure axes
    ax.set_yticks(range(num_threads))
    ax.set_yticklabels([f"Process {tid + 1}" for tid in tids], fontsize=15)
    ax.set_xlabel("Time (seconds)", fontsize=15)
    ax.set_xlim(min_ts, max_ts)
    ax.set_ylim(-0.5, num_threads - 0.5)
    ax.tick_params(axis="x", labelsize=15)

    # Add grid
    ax.grid(axis="x", alpha=0.3, linestyle="--")

    # Title (positioned at x=0.25 of axis width)
    total_duration = max_ts - min_ts
    ax.set_title(
        f"Build Timeline ({total_duration:.1f}s total, {num_threads} threads)",
        fontsize=17,
        loc="left",
        x=0.15,
    )

    # Add legend for submodules (above the figure, top right)
    legend_patches = [
        mpatches.Patch(color=submodule_colors[submod], label=submod)
        for submod in submodules
    ]
    if legend_patches:
        ax.legend(
            handles=legend_patches,
            loc="lower right",
            bbox_to_anchor=(1, 1.02),
            ncol=min(len(submodules), 8),
            fontsize=13,
            title="Submodule",
            title_fontsize=15,
        )

    # Tight layout
    plt.tight_layout()

    # Save
    output_path = Path(output_path)
    if not output_path.suffix:
        output_path = output_path.with_suffix(".png")

    fig.savefig(output_path, dpi=dpi, bbox_inches="tight")
    plt.close(fig)

    return output_path
