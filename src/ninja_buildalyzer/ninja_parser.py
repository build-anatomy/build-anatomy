"""Parser for ninja build files."""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Iterator


@dataclass
class BuildStatement:
    """Represents a single build statement from a ninja file."""

    outputs: list[str]
    rule: str
    inputs: list[str] = field(default_factory=list)
    implicit_deps: list[str] = field(default_factory=list)
    order_only_deps: list[str] = field(default_factory=list)


@dataclass
class NinjaBuildFile:
    """Parsed representation of a build.ninja file."""

    build_statements: list[BuildStatement] = field(default_factory=list)
    rules: dict[str, dict[str, str]] = field(default_factory=dict)
    variables: dict[str, str] = field(default_factory=dict)

    def get_dependencies(self, target: str) -> set[str]:
        """Get all direct dependencies for a target.

        Args:
            target: The target to get dependencies for

        Returns:
            Set of all direct dependencies (inputs + implicit + order-only)
        """
        for stmt in self.build_statements:
            if target in stmt.outputs:
                return set(stmt.inputs + stmt.implicit_deps + stmt.order_only_deps)
        return set()

    def get_all_dependencies(self, target: str) -> set[str]:
        """Recursively get all dependencies for a target.

        Args:
            target: The target to get dependencies for

        Returns:
            Set of all transitive dependencies
        """
        visited: set[str] = set()
        to_visit = [target]

        while to_visit:
            current = to_visit.pop()
            if current in visited:
                continue
            visited.add(current)

            deps = self.get_dependencies(current)
            to_visit.extend(deps - visited)

        visited.discard(target)  # Don't include the target itself
        return visited

    def get_dependents(self, target: str) -> set[str]:
        """Get all targets that directly depend on the given target.

        Args:
            target: The target to find dependents for

        Returns:
            Set of targets that have this target as a dependency
        """
        dependents: set[str] = set()
        for stmt in self.build_statements:
            all_deps = set(stmt.inputs + stmt.implicit_deps + stmt.order_only_deps)
            if target in all_deps:
                dependents.update(stmt.outputs)
        return dependents

    def build_dependency_graph(self) -> dict[str, set[str]]:
        """Build a complete dependency graph.

        Returns:
            Dict mapping each target to its set of direct dependencies
        """
        graph: dict[str, set[str]] = {}
        for stmt in self.build_statements:
            deps = set(stmt.inputs + stmt.implicit_deps + stmt.order_only_deps)
            for output in stmt.outputs:
                graph[output] = deps
        return graph


def _parse_build_line(line: str) -> BuildStatement | None:
    """Parse a build statement line.

    Format: build OUTPUT1 OUTPUT2: RULE INPUT1 INPUT2 | IMPLICIT || ORDER_ONLY

    Args:
        line: A line starting with 'build '

    Returns:
        BuildStatement or None if parsing fails
    """
    # Remove 'build ' prefix
    line = line[6:].strip()

    # Split on ': ' to separate outputs from rule+inputs
    colon_idx = line.find(": ")
    if colon_idx == -1:
        return None

    outputs_str = line[:colon_idx].strip()
    rest = line[colon_idx + 2 :].strip()

    # Parse outputs (space-separated, but may contain $ escapes)
    outputs = _split_ninja_list(outputs_str)

    # Split rest into rule and dependencies
    parts = rest.split(None, 1)
    if not parts:
        return None

    rule = parts[0]
    deps_str = parts[1] if len(parts) > 1 else ""

    # Parse dependencies: inputs | implicit || order_only
    inputs: list[str] = []
    implicit_deps: list[str] = []
    order_only_deps: list[str] = []

    # Split on || first (order-only), then on | (implicit)
    if "||" in deps_str:
        deps_part, order_part = deps_str.split("||", 1)
        order_only_deps = _split_ninja_list(order_part.strip())
    else:
        deps_part = deps_str

    if "|" in deps_part:
        input_part, implicit_part = deps_part.split("|", 1)
        inputs = _split_ninja_list(input_part.strip())
        implicit_deps = _split_ninja_list(implicit_part.strip())
    else:
        inputs = _split_ninja_list(deps_part.strip())

    return BuildStatement(
        outputs=outputs,
        rule=rule,
        inputs=inputs,
        implicit_deps=implicit_deps,
        order_only_deps=order_only_deps,
    )


def _split_ninja_list(s: str) -> list[str]:
    """Split a space-separated ninja list, handling $ escapes.

    Args:
        s: Space-separated string

    Returns:
        List of individual items
    """
    if not s:
        return []

    # Simple split for now - a full implementation would handle $-escapes
    return s.split()


def _iter_logical_lines(content: str) -> Iterator[str]:
    """Iterate over logical lines, joining continuation lines.

    Ninja uses $ at end of line for continuation.

    Args:
        content: File content

    Yields:
        Complete logical lines
    """
    lines = content.splitlines()
    i = 0
    while i < len(lines):
        line = lines[i]

        # Join continuation lines
        while line.rstrip().endswith("$") and i + 1 < len(lines):
            line = line.rstrip()[:-1] + lines[i + 1].lstrip()
            i += 1

        yield line
        i += 1


def parse_ninja_file(path: str | Path) -> NinjaBuildFile:
    """Parse a build.ninja file.

    Args:
        path: Path to the build.ninja file

    Returns:
        Parsed NinjaBuildFile object
    """
    path = Path(path)
    content = path.read_text()

    result = NinjaBuildFile()

    current_rule: str | None = None

    for line in _iter_logical_lines(content):
        stripped = line.strip()

        # Skip empty lines and comments
        if not stripped or stripped.startswith("#"):
            continue

        # Build statements
        if stripped.startswith("build "):
            stmt = _parse_build_line(stripped)
            if stmt:
                result.build_statements.append(stmt)
            current_rule = None

        # Rule definitions
        elif stripped.startswith("rule "):
            rule_name = stripped[5:].strip()
            result.rules[rule_name] = {}
            current_rule = rule_name

        # Variable assignments (indented = part of rule, unindented = global)
        elif "=" in stripped:
            if line.startswith(" ") or line.startswith("\t"):
                # Part of current rule
                if current_rule:
                    var_name, _, var_value = stripped.partition("=")
                    result.rules[current_rule][var_name.strip()] = var_value.strip()
            else:
                # Global variable
                var_name, _, var_value = stripped.partition("=")
                result.variables[var_name.strip()] = var_value.strip()
                current_rule = None
        else:
            current_rule = None

    return result
