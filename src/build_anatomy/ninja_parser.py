"""Parser for ninja build files."""

from __future__ import annotations

from collections import ChainMap
from collections.abc import Mapping
from dataclasses import dataclass, field
import posixpath
import re
import warnings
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
    implicit_outputs: list[str] = field(default_factory=list)
    validations: list[str] = field(default_factory=list)
    pool: str = ""
    uses_lto: bool = False
    deps: str = ""
    depfile: str = ""
    discovered_deps: list[str] = field(default_factory=list)


@dataclass
class NinjaBuildFile:
    """Parsed representation of a build.ninja file."""

    build_statements: list[BuildStatement] = field(default_factory=list)
    rules: dict[str, dict[str, str]] = field(default_factory=dict)
    variables: dict[str, str] = field(default_factory=dict)
    pools: dict[str, int] = field(default_factory=lambda: {"console": 1})
    loaded_dyndeps: list[str] = field(default_factory=list)
    missing_dyndeps: list[str] = field(default_factory=list)
    manifest_files: list[str] = field(default_factory=list)
    compiler_deps: dict | None = None

    def get_dependencies(self, target: str) -> set[str]:
        """Get all direct dependencies for a target.

        Args:
            target: The target to get dependencies for

        Returns:
            Set of all direct dependencies (inputs + implicit + order-only)
        """
        for stmt in self.build_statements:
            if target in stmt.outputs:
                return set(
                    stmt.inputs
                    + stmt.implicit_deps
                    + stmt.order_only_deps
                    + stmt.discovered_deps
                )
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
            all_deps = set(
                stmt.inputs
                + stmt.implicit_deps
                + stmt.order_only_deps
                + stmt.discovered_deps
            )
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
            deps = set(
                stmt.inputs
                + stmt.implicit_deps
                + stmt.order_only_deps
                + stmt.discovered_deps
            )
            for output in stmt.outputs:
                graph[output] = deps
        return graph


_DOLLAR = re.compile(r"\$(?:\$| |:|\{[a-zA-Z0-9_.-]+\}|[a-zA-Z0-9_-]+)")


def _expand(value: str, variables: Mapping[str, str]) -> str:
    """Expand once: variable values have already been evaluated at assignment."""

    def replace(match: re.Match[str]) -> str:
        token = match.group()[1:]
        if token in ("$", " ", ":"):
            return token
        return variables.get(token.strip("{}"), "")

    return _DOLLAR.sub(replace, value)


def _tokens(value: str) -> list[str]:
    """Tokenize before expansion, so escaped/expanded spaces remain in paths."""
    tokens: list[str] = []
    word = ""
    i = 0
    while i < len(value):
        char = value[i]
        if char == "$":
            match = _DOLLAR.match(value, i)
            if match is None:
                raise ValueError(f"Invalid Ninja escape: {value[i:]!r}")
            word += match.group()
            i = match.end()
            continue
        if char.isspace() or char in ":|":
            if word:
                tokens.append(word)
                word = ""
            if char in ":|":
                separator = (
                    value[i : i + 2] if value[i : i + 2] in ("||", "|@") else char
                )
                tokens.append(separator)
                i += len(separator)
                continue
        else:
            word += char
        i += 1
    if word:
        tokens.append(word)
    return tokens


def _path(token: str, variables: Mapping[str, str]) -> str:
    value = _expand(token, variables)
    if not value:
        raise ValueError(f"Empty Ninja path after expansion: {token!r}")
    return posixpath.normpath(value)


def _parse_build_line(
    line: str,
    variables: Mapping[str, str] | None = None,
) -> BuildStatement | None:
    """Parse explicit/implicit outputs and the three dependency classes.

    Validations are stored separately: they do not order the requesting edge.
    """
    variables = variables if variables is not None else {}
    tokens = _tokens(line[6:])
    if ":" not in tokens:
        return None
    colon = tokens.index(":")
    if not colon or len(tokens) <= colon + 1:
        return None
    outputs: list[str] = []
    implicit_outputs: list[str] = []
    destination = outputs
    for token in tokens[:colon]:
        if token == "|":
            destination = implicit_outputs
        elif token in ("||", "|@"):
            raise ValueError(f"Invalid output separator: {token}")
        else:
            destination.append(_path(token, variables))
    stmt = BuildStatement(
        outputs=outputs + implicit_outputs,
        rule=tokens[colon + 1],
        implicit_outputs=implicit_outputs,
    )
    destination = stmt.inputs
    separators = {
        "|": stmt.implicit_deps,
        "||": stmt.order_only_deps,
        "|@": stmt.validations,
    }
    for token in tokens[colon + 2 :]:
        if token in separators:
            destination = separators[token]
        elif token == ":":
            raise ValueError("Unescaped colon in Ninja input path")
        else:
            destination.append(_path(token, variables))
    return stmt


def _split_ninja_list(s: str) -> list[str]:
    """Split Ninja paths, preserving escaped spaces, colons and dollars."""
    return [_expand(token, {}) for token in _tokens(s)]


def _iter_logical_lines(content: str) -> Iterator[str]:
    """Join escaped newlines; a literal trailing $$ does not continue a line."""
    lines = iter(content.splitlines())
    for line in lines:
        while (len(line) - len(line.rstrip("$"))) % 2:
            try:
                continuation = next(lines)
            except StopIteration as exc:
                raise ValueError("Unterminated Ninja line continuation") from exc
            line = line[:-1] + continuation.lstrip(" ")
        yield line


def parse_ninja_file(path: str | Path) -> NinjaBuildFile:
    """Read a manifest, its includes and existing dyndep files.

    Include paths are relative to the build directory (Ninja's working directory),
    not to the including file. Compiler-discovered depfile/.ninja_deps headers are
    not part of this manifest parser.
    """
    path = Path(path).resolve()
    root = path.parent
    result = NinjaBuildFile()
    active: set[Path] = set()
    dynamic: list[tuple[BuildStatement, ChainMap[str, str], dict[str, str]]] = []

    def read_file(filename: Path, variables: ChainMap, rules: ChainMap) -> None:
        filename = filename.resolve()
        if filename in active:
            raise ValueError(f"Recursive Ninja include: {filename}")
        active.add(filename)
        result.manifest_files.append(
            str(filename.relative_to(root))
            if filename.is_relative_to(root)
            else str(filename)
        )
        lines = list(_iter_logical_lines(filename.read_text()))
        i = 0
        while i < len(lines):
            line = lines[i]
            i += 1
            stripped = line.strip()
            if not stripped or stripped.startswith("#"):
                continue
            if line[0].isspace():
                raise ValueError(f"Unexpected Ninja indentation in {filename}: {line}")
            kind, _, value = stripped.partition(" ")
            if kind in ("include", "subninja"):
                include = root / _expand(value, variables)
                if kind == "include":
                    read_file(include, variables, rules)
                else:
                    read_file(include, variables.new_child(), rules.new_child())
                continue
            if kind in ("build", "rule", "pool"):
                bindings: dict[str, str] = {}
                while i < len(lines):
                    entry = lines[i]
                    if not entry.strip() or entry.lstrip().startswith("#"):
                        i += 1
                        continue
                    if not entry[0].isspace():
                        break
                    key, sep, val = entry.strip().partition("=")
                    if not sep:
                        raise ValueError(f"Invalid Ninja binding: {entry}")
                    # Edge bindings are evaluated in the enclosing scope;
                    # rule bindings remain lazy expressions.
                    bindings[key.strip()] = (
                        val.lstrip()
                        if kind == "rule"
                        else _expand(val.lstrip(), variables)
                    )
                    i += 1
                if kind == "rule":
                    rules[value] = bindings
                    result.rules.setdefault(value, bindings)
                elif kind == "pool":
                    result.pools[value] = int(bindings["depth"])
                elif kind == "build":
                    edge_vars = variables.new_child(bindings)
                    stmt = _parse_build_line(stripped, edge_vars)
                    if stmt is None:
                        raise ValueError(f"Invalid Ninja build statement: {stripped}")
                    result.build_statements.append(stmt)
                    dynamic.append((stmt, edge_vars, rules.get(stmt.rule, {})))
                continue
            if kind == "default":
                continue
            key, sep, val = stripped.partition("=")
            if not sep:
                raise ValueError(f"Unsupported Ninja statement: {stripped}")
            variables[key.strip()] = _expand(val.lstrip(), variables)
        active.remove(filename)

    read_file(path, ChainMap(result.variables), ChainMap())

    # Dyndep augments an existing edge rather than creating a separate command.
    producers = {
        output: stmt for stmt in result.build_statements for output in stmt.outputs
    }
    seen: set[Path] = set()
    for stmt, variables, rule in dynamic:
        special = {
            "in": " ".join(stmt.inputs),
            "out": " ".join(o for o in stmt.outputs if o not in stmt.implicit_outputs),
        }
        for key in ("deps", "depfile"):
            value = variables.maps[0].get(
                key,
                _expand(
                    rule.get(key, variables.get(key, "")), ChainMap(special, variables)
                ),
            )
            setattr(stmt, key, value)
        # Pool bindings on an edge override its rule, including an explicit
        # empty binding. Pools limit scheduling; they are not dependency edges.
        stmt.pool = variables.maps[0].get(
            "pool", _expand(rule.get("pool", variables.get("pool", "")), variables)
        )
        command = _expand(rule.get("command", ""), variables)
        stmt.uses_lto = bool(
            re.search(r"(?:^|\s)(?:-flto(?:=\S+)?|-ipo|/LTCG|/GL)(?:\s|$)", command)
        )
        if "dyndep" in variables:
            name = variables["dyndep"]
        else:
            name = _expand(rule.get("dyndep", ""), ChainMap(special, variables))
        if not name:
            continue
        filename = (root / name).resolve()
        if filename in seen:
            continue
        seen.add(filename)
        result.manifest_files.append(
            str(filename.relative_to(root))
            if filename.is_relative_to(root)
            else str(filename)
        )
        if not filename.exists():
            result.missing_dyndeps.append(str(filename))
            warnings.warn(f"Missing Ninja dyndep file: {filename}", stacklevel=2)
            continue
        result.loaded_dyndeps.append(str(filename))
        for line in _iter_logical_lines(filename.read_text()):
            if not line.startswith("build "):
                continue
            extra = _parse_build_line(line)
            if extra is None or extra.rule != "dyndep":
                raise ValueError(f"Invalid Ninja dyndep statement: {line}")
            original = producers[extra.outputs[0]]
            for output in extra.implicit_outputs:
                if output not in original.outputs:
                    original.outputs.append(output)
                    original.implicit_outputs.append(output)
                    producers[output] = original
            original.implicit_deps.extend(
                dep for dep in extra.implicit_deps if dep not in original.implicit_deps
            )
    return result
