"""MkDocs site generation for build reports."""

from __future__ import annotations

import shutil
import subprocess
import json
from pathlib import Path
from typing import TYPE_CHECKING

import yaml

if TYPE_CHECKING:
    from .ninja_parser import NinjaBuildFile
    from .report import BuildReport


def generate_mkdocs_config(
    report: "BuildReport",
    output_dir: Path,
) -> Path:
    """Generate mkdocs.yml configuration file.

    Args:
        report: BuildReport with title and section info
        output_dir: Directory to write mkdocs.yml

    Returns:
        Path to generated mkdocs.yml
    """
    from .report import get_registered_sections

    # Build navigation from registered sections
    nav = []
    for section_class in get_registered_sections():
        section = section_class()
        nav.append({section.name: f"{section.filename}.md"})

    config = {
        "site_name": report.title,
        "use_directory_urls": False,
        "theme": {
            "name": "material",
            "palette": {
                "scheme": "default",
                "primary": "indigo",
                "accent": "indigo",
            },
            "features": [
                "navigation.instant",
                "navigation.sections",
            ],
        },
        "nav": nav,
        "markdown_extensions": [
            "tables",
            "fenced_code",
        ],
        "extra_javascript": ["js/image-zoom.js"],
    }

    # Fall back to simpler theme if material not available
    config_simple = {
        "site_name": report.title,
        "use_directory_urls": False,
        "theme": "readthedocs",
        "nav": nav,
        "markdown_extensions": [
            "tables",
            "fenced_code",
        ],
        "extra_javascript": ["js/image-zoom.js"],
    }

    config_path = output_dir / "mkdocs.yml"

    # Try material theme first, fall back to readthedocs
    try:
        import material  # noqa: F401

        config_to_use = config
    except ImportError:
        config_to_use = config_simple

    with open(config_path, "w") as f:
        yaml.dump(config_to_use, f, default_flow_style=False, sort_keys=False)

    return config_path


def generate_docs_directory(
    report: "BuildReport",
    output_dir: Path,
    ninja_build: "NinjaBuildFile | None" = None,
    build_times: dict[str, float] | None = None,
    ninja_log_path: Path | None = None,
) -> Path:
    """Generate the docs/ directory with markdown files.

    Args:
        report: BuildReport with analysis data
        output_dir: Base output directory
        ninja_build: Parsed NinjaBuildFile for generating per-extension graphs
        build_times: Optional dict mapping target names to build times
        ninja_log_path: Path to .ninja_log for trace generation

    Returns:
        Path to docs/ directory
    """
    from .report import generate_all_sections

    docs_dir = output_dir / "docs"
    docs_dir.mkdir(parents=True, exist_ok=True)

    # Generate trace.json from ninja log if available
    if ninja_log_path and ninja_log_path.exists():
        from .tracing import generate_trace_json
        from .timeline import generate_timeline_image

        trace_path = generate_trace_json(ninja_log_path, docs_dir)
        report.trace_json_path = trace_path

        # A new/empty build has no events to plot, but still deserves a report.
        if json.loads(trace_path.read_text()):
            timeline_path = docs_dir / "timeline.png"
            generate_timeline_image(trace_path, timeline_path, project_name=report.project_name)
            report.timeline_png_path = timeline_path

    # Generate all section markdown files
    sections = generate_all_sections(report)
    for filename, content in sections.items():
        md_file = docs_dir / f"{filename}.md"
        md_file.write_text(content)

    # Add custom JS for double-click-to-open on images
    js_dir = docs_dir / "js"
    js_dir.mkdir(exist_ok=True)
    (js_dir / "image-zoom.js").write_text(
        "document.addEventListener('dblclick', function(e) {\n"
        "  var img = e.target.closest('img');\n"
        "  if (img) { window.location.href = img.src; }\n"
        "});\n"
    )

    # Generate individual extension module pages
    if report.extension_modules:
        _generate_extension_pages(report, docs_dir, ninja_build, build_times)

    # Copy graph SVG if available (skip if already in docs_dir)
    if report.graph_svg_path and report.graph_svg_path.exists():
        dest = docs_dir / report.graph_svg_path.name
        if report.graph_svg_path.resolve() != dest.resolve():
            shutil.copy(report.graph_svg_path, dest)

    return docs_dir


def _generate_extension_pages(
    report: "BuildReport",
    docs_dir: Path,
    ninja_build: "NinjaBuildFile | None",
    build_times: dict[str, float] | None,
) -> None:
    """Generate individual extension module pages with dependency graphs.

    Args:
        report: BuildReport with extension module data
        docs_dir: Path to docs/ directory
        ninja_build: Parsed NinjaBuildFile for graph generation
        build_times: Optional dict mapping target names to build times
    """
    from .graph import generate_dot, render_graph
    from .report import generate_extension_module_page, sanitize_filename

    extensions_dir = docs_dir / "extensions"
    extensions_dir.mkdir(exist_ok=True)

    for ext in report.extension_modules:
        name = ext["name"]
        path = ext["path"]
        safe_name = sanitize_filename(name)

        # Generate dependency graph if ninja_build is available
        graph_filename: str | None = None
        if ninja_build:
            dot = generate_dot(
                ninja_build,
                target=path,
                build_times=build_times,
            )
            graph_path = extensions_dir / f"{safe_name}"
            rendered = render_graph(dot, graph_path, format="svg")
            graph_filename = rendered.name

        # Generate markdown page
        content = generate_extension_module_page(ext, graph_filename)
        md_file = extensions_dir / f"{safe_name}.md"
        md_file.write_text(content)


def generate_site(
    report: "BuildReport",
    output_dir: Path,
    build: bool = True,
    ninja_build: "NinjaBuildFile | None" = None,
    build_times: dict[str, float] | None = None,
    ninja_log_path: Path | None = None,
) -> Path:
    """Generate complete MkDocs site.

    Args:
        report: BuildReport with analysis data
        output_dir: Directory to output the site
        build: If True, run mkdocs build to generate static site
        ninja_build: Parsed NinjaBuildFile for generating per-extension graphs
        build_times: Optional dict mapping target names to build times
        ninja_log_path: Path to .ninja_log for trace generation

    Returns:
        Path to site directory (output_dir/site if built, output_dir otherwise)
    """
    output_dir = Path(output_dir)
    output_dir.mkdir(parents=True, exist_ok=True)

    # Generate mkdocs.yml
    generate_mkdocs_config(report, output_dir)

    # Generate docs/
    generate_docs_directory(
        report, output_dir, ninja_build, build_times, ninja_log_path
    )

    if build:
        # Run mkdocs build
        result = subprocess.run(
            ["mkdocs", "build"],
            cwd=output_dir,
            capture_output=True,
            text=True,
        )
        if result.returncode != 0:
            raise RuntimeError(f"mkdocs build failed: {result.stderr}")

        return output_dir / "site"

    return output_dir


def serve_site(output_dir: Path, port: int = 8000) -> None:
    """Start MkDocs development server.

    Args:
        output_dir: Directory containing mkdocs.yml
        port: Port to serve on

    Note:
        This blocks until the server is stopped.
    """
    subprocess.run(
        ["mkdocs", "serve", "--dev-addr", f"localhost:{port}"],
        cwd=output_dir,
    )
