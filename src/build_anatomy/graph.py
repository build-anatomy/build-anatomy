"""Graphviz visualization for ninja build dependencies."""

from __future__ import annotations

from pathlib import Path
from typing import TYPE_CHECKING

import graphviz

if TYPE_CHECKING:
    from .ninja_parser import NinjaBuildFile


def generate_dot(
    ninja_build: NinjaBuildFile,
    target: str | None = None,
    max_depth: int | None = None,
    build_times: dict[str, float] | None = None,
) -> graphviz.Digraph:
    """Generate a Graphviz DOT graph from ninja build dependencies.

    Args:
        ninja_build: Parsed ninja build file
        target: If specified, only show dependencies for this target
        max_depth: Maximum depth of dependencies to show (None = unlimited)
        build_times: Optional dict mapping target names to build times in seconds

    Returns:
        Graphviz Digraph object
    """
    dot = graphviz.Digraph(comment="Ninja Build Dependencies")
    dot.attr(rankdir="LR")
    dot.attr("node", shape="box", style="rounded")

    if target:
        # Get subgraph for specific target
        nodes, edges = _get_target_subgraph(ninja_build, target, max_depth)
    else:
        # Get full graph
        nodes, edges = _get_full_graph(ninja_build)

    # Graphviz interprets colons in edge endpoints as port separators, even
    # when a node declaration is quoted. CMake aliases (Catch2::Catch2) and
    # Windows paths therefore need opaque IDs, with original names as labels.
    identities = {node: f"n{i}" for i, node in enumerate(sorted(nodes))}
    # Add nodes with optional timing annotations
    for node in sorted(nodes):
        label = _get_node_label(node, build_times)
        attrs = _get_node_attrs(node, build_times)
        # Keep diagrams compact, but expose the complete path in standalone SVGs.
        dot.node(identities[node], label=label, tooltip=graphviz.escape(node), **attrs)

    # Add edges
    for source, dest in sorted(edges):
        dot.edge(identities[source], identities[dest])

    return dot


def _get_target_subgraph(
    ninja_build: NinjaBuildFile,
    target: str,
    max_depth: int | None,
) -> tuple[set[str], set[tuple[str, str]]]:
    """Get nodes and edges for a specific target's dependency subgraph.

    Args:
        ninja_build: Parsed ninja build file
        target: Target to get subgraph for
        max_depth: Maximum depth (None = unlimited)

    Returns:
        Tuple of (nodes, edges)
    """
    nodes: set[str] = {target}
    edges: set[tuple[str, str]] = set()

    to_visit = [(target, 0)]
    visited: set[str] = set()

    while to_visit:
        current, depth = to_visit.pop()
        if current in visited:
            continue
        visited.add(current)

        if max_depth is not None and depth >= max_depth:
            continue

        deps = ninja_build.get_dependencies(current)
        for dep in deps:
            nodes.add(dep)
            edges.add((dep, current))  # dep -> current (dep is input to current)
            if dep not in visited:
                to_visit.append((dep, depth + 1))

    return nodes, edges


def _get_full_graph(
    ninja_build: NinjaBuildFile,
) -> tuple[set[str], set[tuple[str, str]]]:
    """Get all nodes and edges from the build file.

    Args:
        ninja_build: Parsed ninja build file

    Returns:
        Tuple of (nodes, edges)
    """
    nodes: set[str] = set()
    edges: set[tuple[str, str]] = set()

    for stmt in ninja_build.build_statements:
        for output in stmt.outputs:
            nodes.add(output)
            all_deps = (
                stmt.inputs
                + stmt.implicit_deps
                + stmt.order_only_deps
                + stmt.discovered_deps
            )
            for dep in all_deps:
                nodes.add(dep)
                edges.add((dep, output))

    return nodes, edges


def _get_node_label(node: str, build_times: dict[str, float] | None) -> str:
    """Get label for a node, optionally including build time.

    Args:
        node: Node name
        build_times: Optional dict of build times

    Returns:
        Label string
    """
    # Shorten long paths for readability
    short_name = _shorten_path(node)

    if build_times and node in build_times:
        time = build_times[node]
        return f"{short_name}\\n({time:.2f}s)"
    return short_name


def _shorten_path(path: str, max_parts: int = 3) -> str:
    """Shorten a path for display.

    Args:
        path: Full path
        max_parts: Maximum number of path components to show

    Returns:
        Shortened path
    """
    parts = path.split("/")
    if len(parts) <= max_parts:
        return path
    return ".../" + "/".join(parts[-max_parts:])


def _get_node_attrs(node: str, build_times: dict[str, float] | None) -> dict[str, str]:
    """Get Graphviz attributes for a node based on build time.

    Args:
        node: Node name
        build_times: Optional dict of build times

    Returns:
        Dict of Graphviz attributes
    """
    attrs: dict[str, str] = {}

    if build_times and node in build_times:
        time = build_times[node]
        # Color code based on build time
        if time > 10.0:
            attrs["fillcolor"] = "#ff6b6b"  # Red for slow
            attrs["style"] = "rounded,filled"
        elif time > 5.0:
            attrs["fillcolor"] = "#ffd93d"  # Yellow for medium
            attrs["style"] = "rounded,filled"
        elif time > 1.0:
            attrs["fillcolor"] = "#6bcb77"  # Green for fast
            attrs["style"] = "rounded,filled"

    return attrs


def render_graph(
    dot: graphviz.Digraph,
    output_path: str | Path,
    format: str = "svg",
) -> Path:
    """Render a Graphviz graph to a file.

    Args:
        dot: Graphviz Digraph object
        output_path: Output file path (without extension)
        format: Output format (svg, png, pdf, dot)

    Returns:
        Path to the rendered file
    """
    output_path = Path(output_path)

    if format == "dot":
        # Just save the DOT source
        dot_path = output_path.with_suffix(".dot")
        dot_path.write_text(dot.source)
        return dot_path

    # Render to image format
    # graphviz.render() adds the extension automatically
    try:
        rendered = dot.render(
            str(output_path.with_suffix("")),
            format=format,
            cleanup=True,
        )
    except graphviz.ExecutableNotFound as exc:
        raise RuntimeError(DOT_GUIDANCE) from exc
    return Path(rendered)


DOT_GUIDANCE = (
    "Graphviz 'dot' is not available. Install Graphviz and put dot on PATH, "
    "or use --no-graph for reports (--format dot for graph source)."
)


def require_dot() -> None:
    import shutil

    if shutil.which("dot") is None:
        raise RuntimeError(DOT_GUIDANCE)


def resolve_graph_policy(
    request: bool | None, has_graph: bool
) -> tuple[bool, str | None]:
    """Resolve once per report; disabled/log-only reports never probe tools.

    Only absence is optional. A present but broken renderer must still surface
    its error, rather than silently presenting an incomplete successful report.
    """
    if request is False or not has_graph:
        return False, None
    try:
        require_dot()
    except RuntimeError:
        if request is True:
            raise
        import click

        note = "Dependency diagrams omitted: Graphviz 'dot' is not installed. Dependency analysis is still available."
        click.echo("Warning: " + note, err=True)
        return False, note
    return True, None


def get_build_times_from_log(log_analysis: dict) -> dict[str, float]:
    """Extract build times dict from log analysis results.

    Args:
        log_analysis: Results from analyze_build_log()

    Returns:
        Dict mapping target names to build times in seconds
    """
    times: dict[str, float] = {}
    for target in log_analysis.get("slowest_targets", []):
        for output in target.get("outputs", [target["name"]]):
            times[output] = target["duration"]
    return times
