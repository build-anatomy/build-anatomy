"""Zensical site generation for build reports."""

from __future__ import annotations

import shutil
import subprocess
import sys
import json
import re
from pathlib import Path
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from .ninja_parser import NinjaBuildFile
    from .report import BuildReport


def generate_zensical_config(
    report: "BuildReport",
    output_dir: Path,
) -> Path:
    """Generate a native zensical.toml configuration.

    Args:
        report: BuildReport with title and section info
        output_dir: Directory to write zensical.toml

    Returns:
        Path to generated zensical.toml
    """
    from .report import selected_sections

    # JSON's quoted strings are also TOML basic strings. Serialize each dynamic
    # string rather than interpolating titles or section names into TOML syntax.
    nav = []
    for section_class in selected_sections(report):
        section = section_class()
        nav.append(
            "{"
            + json.dumps(section.name, ensure_ascii=False)
            + " = "
            + json.dumps(f"{section.filename}.md", ensure_ascii=False)
            + "}"
        )
    config_path = output_dir / "zensical.toml"
    # Instant navigation needs a sitemap with absolute URLs. Local-file reports
    # have no publication URL, so keep ordinary links working there by default.
    features = ["navigation.sections"]
    site_url = ""
    if report.site_url:
        site_url = f"site_url = {json.dumps(report.site_url, ensure_ascii=False)}\n"
        features.append("navigation.instant")
    scripts = [
        "js/tablesort.js",
        "js/report-tables.js",
        "js/parallelism.js",
        "js/headers.js",
        "js/image-zoom.js",
    ]
    if report.binary_sizes is not None:
        scripts.append("js/bloaty-report.js")
    config_path.write_text(
        "[project]\n"
        f"site_name = {json.dumps(report.title, ensure_ascii=False)}\n"
        f"{site_url}"
        "use_directory_urls = false\n"
        'copyright = "Generated with Build Anatomy"\n'
        f"nav = [{', '.join(nav)}]\n"
        f"extra_javascript = {json.dumps(scripts)}\n"
        'extra_css = ["css/report.css"]\n'
        "\n[project.theme]\n"
        'logo = "assets/logo.svg"\n'
        f"features = {json.dumps(features)}\n"
        # Use system fonts, keeping downloaded reports independent of a CDN.
        "font = false\n"
        "\n[project.theme.palette]\n"
        'scheme = "default"\n'
        'primary = "indigo"\n'
        'accent = "indigo"\n'
        "\n[project.markdown_extensions]\n"
        "tables = {}\n"
        "fenced_code = {}\n"
        "admonition = {}\n"
        '"pymdownx.details" = {}\n'
    )
    return config_path


def generate_docs_directory(
    report: "BuildReport",
    output_dir: Path,
    ninja_build: "NinjaBuildFile | None" = None,
    build_times: dict[str, float] | None = None,
    ninja_log_path: Path | None = None,
    include_graph: bool | None = None,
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

    from .graph import resolve_graph_policy, generate_dot, render_graph

    draw_graphs, report.graph_note = resolve_graph_policy(
        include_graph, bool(ninja_build and ninja_build.build_statements)
    )
    if ninja_build is not None or include_graph is False:
        report.graph_svg_path = None
    if draw_graphs and ninja_build is not None:
        report.graph_svg_path = render_graph(
            generate_dot(ninja_build, build_times=build_times), docs_dir / "deps"
        )
    elif report.graph_svg_path is None:
        for directory in (docs_dir, output_dir / "site"):
            (directory / "deps.svg").unlink(missing_ok=True)

    # Remove only our generated timeline assets, including the former PNG.
    report.timeline_path = None
    for directory in (docs_dir, output_dir / "site"):
        for name in ("timeline.png", "timeline.svg", "trace.json"):
            (directory / name).unlink(missing_ok=True)

    # Generate trace.json from ninja log if available
    if report.trace_events is not None or (ninja_log_path and ninja_log_path.exists()):
        from .tracing import generate_trace_json
        from .timeline import generate_timeline_image

        if report.trace_events is not None:
            trace_path = docs_dir / "trace.json"
            trace_path.write_text(json.dumps(report.trace_events))
        else:
            assert ninja_log_path is not None
            trace_path = generate_trace_json(ninja_log_path, docs_dir)
        report.trace_json_path = trace_path

        # A new/empty build has no events to plot, but still deserves a report.
        if json.loads(trace_path.read_text()):
            timeline_path = docs_dir / "timeline.svg"
            generate_timeline_image(
                trace_path, timeline_path, project_name=report.project_name
            )
            report.timeline_path = timeline_path

    # Remove only files owned by disabled sections, including previous exports.
    # This matters when reusing one report directory for different capabilities.
    from .report import selected_sections, get_registered_sections

    selected = {s().filename for s in selected_sections(report)}
    for section in get_registered_sections():
        if section().filename not in selected:
            (docs_dir / (section().filename + ".md")).unlink(missing_ok=True)
            (output_dir / "site" / (section().filename + ".html")).unlink(
                missing_ok=True
            )
    for section, directory, export in [
        ("extension_modules", "extensions", None),
        ("build_targets", "targets", "native-targets.json"),
        ("package_size", None, "wheel-size.json"),
    ]:
        if section not in selected:
            if directory:
                shutil.rmtree(docs_dir / directory, ignore_errors=True)
                shutil.rmtree(output_dir / "site" / directory, ignore_errors=True)
            if export:
                (docs_dir / export).unlink(missing_ok=True)
                (output_dir / "site" / export).unlink(missing_ok=True)
    if "build_targets" in selected:
        assert report.native_analysis is not None
        from .native_page import render_target
        from .analyzers.presentation import target_link
        from .target_settings import TargetSettings

        settings = TargetSettings(report.build_dir, ninja_build, report.metadata)
        directory = docs_dir / "targets"
        directory.mkdir(exist_ok=True)
        current = set()
        for target in report.native_analysis["targets"]:
            path = docs_dir / target["filename"]
            data = (
                settings.for_target(target["outputs"][0])
                if target["outputs"]
                else {
                    "target": target,
                    "dependencies": [],
                    "notes": [],
                }
            )
            for suffix in (".md", ".settings.json"):
                current.add(path.name + suffix)
            path.with_suffix(".md").write_text(
                render_target(target, report.native_analysis, data)
                + target_link(report.binary_sizes, target=target["id"])
            )
            path.with_suffix(".settings.json").write_text(
                json.dumps(data, indent=2) + "\n"
            )
        for old in directory.iterdir():
            if old.name not in current and re.fullmatch(
                r"[0-9a-f]{16}\.(md|settings\.json)", old.name
            ):
                old.unlink()
                stale = (
                    output_dir
                    / "site/targets"
                    / (old.stem + ".html" if old.suffix == ".md" else old.name)
                )
                stale.unlink(missing_ok=True)
        (docs_dir / "native-targets.json").write_text(
            json.dumps(report.native_analysis, indent=2) + "\n"
        )

    # Generate all section markdown files
    sections = generate_all_sections(report)
    for filename, content in sections.items():
        md_file = docs_dir / f"{filename}.md"
        md_file.write_text(
            content + ("\n" + report.graph_note if report.graph_note else "")
        )
    if report.wheel_contents is not None:
        (docs_dir / "wheel-size.json").write_text(
            json.dumps(report.wheel_contents, indent=2) + "\n"
        )
    if report.parallelism is not None:
        (docs_dir / "parallelism.json").write_text(
            json.dumps(report.parallelism, indent=2) + "\n"
        )
    # Remove obsolete generated component pages when grouping changes on a
    # subsequent report run. Leave unrelated user-authored files alone.
    current_header_pages = {
        c["filename"] + ".md"
        for c in (report.header_exposure or {}).get("components", [])
    }
    for path in (docs_dir / "headers").glob("*.md"):
        if (
            re.fullmatch(r"[a-z0-9-]+-[0-9a-f]{10}\.md", path.name)
            and path.relative_to(docs_dir).as_posix() not in current_header_pages
        ):
            path.unlink()
    if report.header_exposure is not None:
        from .header_page import render_component

        # Component pages are linked from the overview, like extension pages;
        # hundreds of include paths never enter the top-level navigation.
        for component in report.header_exposure.get("components", []):
            path = docs_dir / (component["filename"] + ".md")
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(render_component(report.header_exposure, component))
        (docs_dir / "header-exposure.json").write_text(
            json.dumps(report.header_exposure, indent=2) + "\n"
        )
    if report.impact_index is not None:
        (docs_dir / "impact-index.json").write_text(
            json.dumps(report.impact_index, separators=(",", ":")) + "\n"
        )
    if report.diagnostics is not None:
        (docs_dir / "diagnostics.json").write_text(
            json.dumps(report.diagnostics, indent=2) + "\n"
        )

    # Add custom JS for double-click-to-open on images
    js_dir = docs_dir / "js"
    js_dir.mkdir(exist_ok=True)
    package_dir = Path(__file__).parent
    (docs_dir / "assets").mkdir(exist_ok=True)
    shutil.copy(package_dir / "assets" / "logo.svg", docs_dir / "assets/logo.svg")
    # Ship the pinned sorter and its license with each report. A CDN reference
    # would make an otherwise self-contained CI artifact depend on the network.
    shutil.copy(package_dir / "_vendor" / "tablesort" / "tablesort.js", js_dir)
    shutil.copy(
        package_dir / "_vendor" / "tablesort" / "LICENSE",
        js_dir / "tablesort-LICENSE.txt",
    )
    shutil.copy(package_dir / "assets" / "report-tables.js", js_dir)
    shutil.copy(package_dir / "assets" / "parallelism.js", js_dir)
    shutil.copy(package_dir / "assets" / "headers.js", js_dir)
    if report.binary_sizes is not None:
        shutil.copy(package_dir / "assets" / "bloaty-report.js", js_dir)
    else:
        (js_dir / "bloaty-report.js").unlink(missing_ok=True)
        (output_dir / "site/js/bloaty-report.js").unlink(missing_ok=True)
    css_dir = docs_dir / "css"
    css_dir.mkdir(exist_ok=True)
    shutil.copy(package_dir / "assets" / "report.css", css_dir)
    (js_dir / "image-zoom.js").write_text(
        "document.addEventListener('dblclick', function(e) {\n"
        "  var img = e.target.closest('img');\n"
        "  if (img) { window.location.href = img.src; }\n"
        "});\n"
    )

    # Generate individual extension module pages
    if report.extension_modules:
        _generate_extension_pages(
            report, docs_dir, ninja_build, build_times, draw_graphs
        )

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
    draw_graphs: bool,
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
    from .target_settings import TargetSettings

    extensions_dir = docs_dir / "extensions"
    extensions_dir.mkdir(exist_ok=True)
    settings_index = TargetSettings(report.build_dir, ninja_build, report.metadata)

    for ext in report.extension_modules:
        name = ext["name"]
        path = ext["path"]
        safe_name = sanitize_filename(name)

        # Generate dependency graph if ninja_build is available
        graph_filename: str | None = None
        if draw_graphs and ninja_build:
            dot = generate_dot(
                ninja_build,
                target=path,
                build_times=build_times,
            )
            graph_path = extensions_dir / f"{safe_name}"
            rendered = render_graph(dot, graph_path, format="svg")
            graph_filename = rendered.name
        else:
            for directory in (extensions_dir, docs_dir.parent / "site/extensions"):
                (directory / f"{safe_name}.svg").unlink(missing_ok=True)

        # Generate markdown page
        settings = settings_index.for_target(path)
        settings_filename = f"{safe_name}.settings.json"
        (extensions_dir / settings_filename).write_text(
            json.dumps(settings, indent=2) + "\n"
        )
        content = generate_extension_module_page(
            ext, graph_filename, settings, settings_filename
        )
        from .analyzers.presentation import target_link

        content += target_link(report.binary_sizes, output=path)
        md_file = extensions_dir / f"{safe_name}.md"
        md_file.write_text(
            content + ("\n" + report.graph_note if report.graph_note else "")
        )


def generate_site(
    report: "BuildReport",
    output_dir: Path,
    build: bool = True,
    ninja_build: "NinjaBuildFile | None" = None,
    build_times: dict[str, float] | None = None,
    ninja_log_path: Path | None = None,
    include_graph: bool | None = None,
) -> Path:
    """Generate complete Zensical site.

    Args:
        report: BuildReport with analysis data
        output_dir: Directory to output the site
        build: If True, run zensical build to generate static site
        ninja_build: Parsed NinjaBuildFile for generating per-extension graphs
        build_times: Optional dict mapping target names to build times
        ninja_log_path: Path to .ninja_log for trace generation

    Returns:
        Path to site directory (output_dir/site if built, output_dir otherwise)
    """
    output_dir = Path(output_dir)
    output_dir.mkdir(parents=True, exist_ok=True)

    generate_zensical_config(report, output_dir)

    # Generate docs/
    generate_docs_directory(
        report, output_dir, ninja_build, build_times, ninja_log_path, include_graph
    )

    if build:
        # Select the native config explicitly, including when regenerating a
        # report directory that still contains an old mkdocs.yml.
        result = subprocess.run(
            [
                sys.executable,
                "-I",
                "-m",
                "zensical",
                "build",
                "--config-file",
                "zensical.toml",
            ],
            cwd=output_dir,
            capture_output=True,
            text=True,
        )
        if result.returncode != 0:
            raise RuntimeError(
                f"zensical build failed:\n{result.stdout}\n{result.stderr}"
            )

        return output_dir / "site"

    return output_dir


def serve_site(output_dir: Path, port: int = 8000) -> None:
    """Start Zensical development server.

    Args:
        output_dir: Directory containing zensical.toml
        port: Port to serve on

    Note:
        This blocks until the server is stopped.
    """
    subprocess.run(
        [
            sys.executable,
            "-I",
            "-m",
            "zensical",
            "serve",
            "--config-file",
            "zensical.toml",
            "--dev-addr",
            f"localhost:{port}",
        ],
        cwd=output_dir,
        check=True,
    )
