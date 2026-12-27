"""Potential recompilation work from Ninja's *transitive* include records.

This is not header parsing time. A compilation contributes its entire measured
work to every header that can invalidate it. Groups use unions, not row sums.
Full include records stay separate from the scheduling/Graphviz graph, which
would otherwise acquire hundreds of thousands of uninteresting system edges.
"""

from __future__ import annotations

from collections import Counter, defaultdict
from graphlib import CycleError, TopologicalSorter
import json
import posixpath
import re
from pathlib import Path

from .compiler_dependencies import dependency_coverage

_SOURCE = {".c", ".cc", ".cpp", ".cxx", ".c++", ".m", ".mm", ".f", ".f90", ".cu"}
_HEADER = {".h", ".hh", ".hpp", ".hxx", ".inc", ".inl", ".tcc", ".ipp"}
_OBJECT = {".o", ".obj", ".pch", ".gch"}
_LIBRARIES = {
    "boost": "Boost",
    "boost_math": "Boost",
    "eigen": "Eigen",
    "eigen3": "Eigen",
    "pybind11": "pybind11",
    "nanobind": "nanobind",
    "ducc0": "ducc0",
    "duccfft": "ducc0",
    "pocketfft": "pocketfft",
    "pythran": "Pythran",
    "_pocketfft": "pocketfft",
    "xsf": "xsf",
    "cephes": "Cephes",
    "highs": "HiGHS",
    "qhull_r": "Qhull",
    "qhull": "Qhull",
    "superlu": "SuperLU",
    "unuran": "UNU.RAN",
    "arpack": "ARPACK",
}


def _absolute(path: str, root: str) -> str:
    # Lexical normalization works on saved CI artifacts without the original
    # source tree. Do not resolve symlinks or merge unrelated same-name headers.
    path = path.replace("\\", "/")
    if not path.startswith("/") and not re.match(r"^[A-Za-z]:/", path):
        path = root + "/" + path
    return posixpath.normpath(path)


def _relative(path: str, root: str | None) -> str | None:
    return (
        path[len(root) + 1 :]
        if root and path.startswith(root.rstrip("/") + "/")
        else None
    )


class HeaderPaths:
    """Display paths and portable comparison identities, without basename matching."""

    def __init__(self, build_dir: Path):
        self.build = str(build_dir.absolute()).replace("\\", "/")
        self.source = None
        try:
            dirs = json.loads((build_dir / "meson-info/meson-info.json").read_text())[
                "directories"
            ]
            self.build = dirs.get("build", self.build).replace("\\", "/")
            self.source = dirs.get("source", "").replace("\\", "/") or None
        except (OSError, ValueError, KeyError, TypeError, AttributeError):
            pass
        self.local = str(build_dir.absolute()).replace("\\", "/")

    def absolute(self, path: str) -> str:
        # A relocated report may rewrite Meson's output paths, while its Ninja
        # inputs still use the original build directory. Map these aliases only.
        local = _relative(path.replace("\\", "/"), self.local)
        return _absolute(local if local is not None else path, self.build)

    def describe(self, path: str, generated: bool = False) -> dict:
        build_rel = _relative(path, self.build)
        source_rel = _relative(path, self.source)
        parts = path.split("/")
        lower = [part.lower() for part in parts]
        group, kind, tail = "Other external headers", "external", path
        for i, part in enumerate(lower):
            if part == "numpy" and i and lower[i - 1] == "include":
                group, kind, tail = "NumPy C API", "dependency", "/".join(parts[i:])
                break
            if part in _LIBRARIES:
                group, kind, tail = _LIBRARIES[part], "dependency", "/".join(parts[i:])
                break
            if (
                re.fullmatch(r"python\d+\.\d+[a-z]*", part)
                and i
                and lower[i - 1] == "include"
            ):
                group, kind, tail = "Python C API", "dependency", "/".join(parts[i:])
                break
        if kind == "external" and "site-packages" in lower:
            i = lower.index("site-packages") + 1
            if i < len(parts) - 1:
                group, kind, tail = parts[i], "dependency", "/".join(parts[i:])
        if kind == "external":
            # Toolchain prefixes can themselves be inside the source checkout
            # (e.g. .pixi). Classify them before the generic project fallback.
            if "/include/" in path and any(
                s in path
                for s in ("/usr/", "/sysroot/", "/lib/gcc/", "/include/c++/", "/.pixi/")
            ):
                group, kind = "System / toolchain", "system"
                tail = path.split("/include/", 1)[1]
                # Preserve GCC version/architecture to avoid merging installations.
                if "/lib/gcc/" in path:
                    tail = "gcc/" + path.split("/lib/gcc/", 1)[1]
            else:
                for marker in (
                    "subprojects",
                    "vendor",
                    "_vendor",
                    "third_party",
                    "extern",
                    "external",
                ):
                    if marker in lower and lower.index(marker) + 1 < len(parts):
                        i = lower.index(marker) + 1
                        group, kind, tail = (
                            parts[i] + " (vendored)",
                            "dependency",
                            "/".join(parts[i:]),
                        )
                        break
                else:
                    if source_rel is not None or build_rel is not None:
                        group, kind = "Project headers", "project"
        # Project-relative identity distinguishes two vendored copies, while
        # external include roots are portable across CI temporary directories.
        if build_rel is not None:
            key, display = "build:" + build_rel, build_rel
        elif (
            source_rel is not None
            and kind != "system"
            and "/.pixi/" not in path
            and "/site-packages/" not in path
        ):
            key, display = "source:" + source_rel, source_rel
        else:
            key, display = f"{group}:{tail}", tail
        return dict(
            key=key,
            path=display,
            full_path=path,
            dependency=group,
            kind=kind,
            generated=generated,
        )


def _ids(mask: int) -> list[int]:
    ids = []
    while mask:
        bit = mask & -mask
        ids.append(bit.bit_length() - 1)
        mask ^= bit
    return ids


def summarize_units(units: list[dict], ids: list[int]) -> dict:
    """Summarize a unique set of compilation commands, preserving missing data."""
    times = [units[u]["duration_s"] for u in ids if units[u]["duration_s"] is not None]
    cpus = [units[u]["cpu_s"] for u in ids if units[u]["cpu_s"] is not None]
    ext = set().union(*(set(units[u]["extensions"]) for u in ids))
    return dict(
        unit_ids=ids,
        compilation_units=len(ids),
        duration_s=sum(times) if times else None,
        timed_units=len(times),
        cpu_s=sum(cpus) if cpus else None,
        cpu_measured_units=len(cpus),
        extensions=sorted(ext),
        extension_count=len(ext),
    )


def analyze_headers(build_dir, build, measurements, extensions) -> dict | None:
    """Compute invalidation reachability, counting each native command once.

    Explicit, implicit and discovered dependencies invalidate outputs. Order-only
    dependencies and validations do not. Traverse generators and archives too:
    a header may affect a compiled source indirectly, or a shared object may
    serve several extensions. `restat` can stop actual downstream rebuilding;
    this graph is potential exposure, not a simulated Ninja invocation.
    """
    if build_dir is None or build is None:
        return None
    paths = HeaderPaths(Path(build_dir))
    statements = build.build_statements
    captured = build.compiler_deps or {}
    inputs = {paths.absolute(p): v for p, v in captured.get("inputs", {}).items()}
    owner_candidates = defaultdict(set)
    for i, statement in enumerate(statements):
        for output in statement.outputs:
            owner_candidates[paths.absolute(output)].add(i)
    owners = {p: min(nodes) for p, nodes in owner_candidates.items()}
    dependencies = {}
    consumers = defaultdict(set)
    headers = set()
    unit_nodes = []
    units = []
    # Use compdb's source identity when available; the fallback remains useful
    # for archived builds without a compilation database.
    sources = {}
    try:
        records = json.loads((Path(build_dir) / "compile_commands.json").read_text())
        for entry in records:
            if entry.get("output") and entry.get("file"):
                directory = entry.get("directory", paths.build)
                sources[paths.absolute(_absolute(entry["output"], directory))] = (
                    paths.absolute(_absolute(entry["file"], directory))
                )
    except (OSError, ValueError, TypeError, AttributeError):
        pass
    by_node = defaultdict(list)
    for measurement in measurements:
        nodes = {
            owners[p]
            for output in measurement.get("outputs", [measurement["name"]])
            if (p := paths.absolute(output)) in owners
        }
        if len(nodes) == 1:
            by_node[nodes.pop()].append(measurement)
    for i, stmt in enumerate(statements):
        outputs = [paths.absolute(p) for p in stmt.outputs]
        native = stmt.rule != "phony" and any(
            Path(p).suffix.lower() in _OBJECT for p in outputs
        )
        primary = {sources[p] for p in outputs if p in sources}
        if not primary:
            primary = {
                paths.absolute(p)
                for p in stmt.inputs
                if Path(p).suffix.lower() in _SOURCE
            }
        discovered = {
            paths.absolute(p) for output in outputs for p in inputs.get(output, [])
        }
        declared = {paths.absolute(p) for p in stmt.inputs + stmt.implicit_deps}
        all_inputs = declared | discovered
        dependencies[i] = {
            owners[p] for p in all_inputs if p in owners and owners[p] != i
        }
        for p in all_inputs:
            consumers[p].add(i)
        headers.update(discovered - primary - set(outputs))
        headers.update(p for p in declared if Path(p).suffix.lower() in _HEADER)
        if native:
            unit_nodes.append(i)
            # Never guess which of multiple executions supplied the measurements.
            measured = by_node[i][0] if len(by_node[i]) == 1 else {}
            units.append(
                {
                    "key": json.dumps(
                        sorted(paths.describe(p)["key"] for p in outputs),
                        separators=(",", ":"),
                    ),
                    "outputs": stmt.outputs,
                    "source": ", ".join(
                        paths.describe(p)["path"] for p in sorted(primary)
                    )
                    or "Unknown source",
                    "duration_s": measured.get("duration"),
                    "cpu_s": measured.get("cpu_s"),
                }
            )
    coverage = dependency_coverage(build, set(unit_nodes))
    result = dict(
        schema_version=1,
        coverage=coverage,
        units=units,
        extensions=extensions,
        headers=[],
        groups=[],
        notes=[],
    )
    if any(len(nodes) > 1 for nodes in owner_candidates.values()):
        result["status"] = "unavailable"
        result["notes"].append(
            "Multiple commands produce the same normalized output path; header exposure is ambiguous."
        )
        return result
    try:
        order = list(TopologicalSorter(dependencies).static_order())
    except CycleError:
        result["notes"].append(
            "The invalidation graph contains a cycle; header exposure is unavailable."
        )
        result["status"] = "unavailable"
        return result
    unit_masks = [0] * len(statements)
    extension_masks = [0] * len(statements)
    for u, node in enumerate(unit_nodes):
        unit_masks[node] = 1 << u
    for e, extension in enumerate(extensions):
        node = owners.get(paths.absolute(extension["path"]))
        if node is not None:
            extension_masks[node] |= 1 << e
    # Bitsets make union-of-work inexpensive even for very broad system headers.
    # A multi-output command and units shared by several extensions count once.
    for node in reversed(order):
        for parent in dependencies[node]:
            unit_masks[parent] |= unit_masks[node]
            extension_masks[parent] |= extension_masks[node]
    # Missing records for a generator/PCH upstream of a native unit also
    # weaken exposure coverage, even if the native unit's own record is valid.
    coverage = dependency_coverage(
        build, {i for i, mask in enumerate(unit_masks) if mask}
    )
    result["coverage"] = coverage
    for u, node in enumerate(unit_nodes):
        units[u]["extensions"] = _ids(extension_masks[node])

    def totals(mask):
        return summarize_units(units, _ids(mask))

    groups = defaultdict(lambda: {"mask": 0, "headers": 0})
    for path in sorted(headers):
        mask = 0
        for node in consumers[path]:
            mask |= unit_masks[node]
        if not mask:
            continue
        header = paths.describe(path, generated=path in owners)
        header.update(totals(mask))
        if header["generated"]:
            header["producer"] = statements[owners[path]].outputs
        result["headers"].append(header)
        group = groups[header["dependency"]]
        group["mask"] |= mask
        group["headers"] += 1
    # Shortened external identities may collide (two include installations).
    # Keep both files and disable portable matching for this ambiguous identity.
    identities = defaultdict(list)
    for h in result["headers"]:
        identities[h["key"]].append(h)
    for matches in identities.values():
        if len(matches) > 1:
            for h in matches:
                h["key"] = "absolute:" + h["full_path"]
    for name, group in groups.items():
        result["groups"].append(
            dict(dependency=name, headers=group["headers"], **totals(group["mask"]))
        )
    metric = "cpu_s" if any(u["cpu_s"] is not None for u in units) else "duration_s"

    def sort_key(h):
        return (h[metric] is None, -(h[metric] or 0), -h["compilation_units"])

    result["headers"].sort(key=sort_key)
    result["groups"].sort(key=sort_key)
    result["status"] = "complete" if coverage["status"] == "complete" else "partial"
    result["notes"].extend(coverage["notes"])
    untracked = sum(
        not statements[node].deps and not statements[node].depfile
        for node in unit_nodes
    )
    result["coverage"]["untracked_units"] = untracked
    if untracked:
        result["status"] = "partial"
        result["notes"].append(
            f"{untracked} native compilation commands declare no compiler dependency tracking; undisclosed includes cannot be checked."
        )
    if build.missing_dyndeps:
        result["status"] = "partial"
        result["notes"].append(
            "Some dynamic dependency files are missing; exposure may be understated."
        )
    if not captured.get("inputs"):
        result["status"] = "partial"
        result["notes"].append(
            "No valid discovered include lists are available; only declared header inputs are included."
        )
    result["summary"] = totals((1 << len(units)) - 1)
    from .header_components import group_components

    group_components(result)
    return result


def comparison_summary(data: dict | None) -> dict | None:
    """Small, portable snapshot of header→command edges for revision comparison."""
    if data is None or data.get("status") == "unavailable":
        return None
    return {
        "schema_version": 1,
        "status": data["status"],
        "units": [u["key"] for u in data["units"]],
        "headers": [
            {k: h[k] for k in ("key", "path", "dependency", "unit_ids")}
            for h in data["headers"]
        ],
    }


def compare_headers(
    base: dict | None, head: dict | None, *, match_python_versions: bool = False
) -> dict | None:
    """Compare observed edges; absence is not evidence when coverage is partial."""
    if (
        not base
        or not head
        or base.get("schema_version") != 1
        or head.get("schema_version") != 1
    ):
        return None

    def identities(left, right):
        def normalize(key):
            return (
                re.sub(r"\.cpython-\d+(?=-)", ".cpython", key)
                if match_python_versions
                else key
            )

        # Match the existing cached-main target comparison: ignore only the
        # CPython version tag, and never collapse distinct outputs in one build.
        ambiguous = {
            key
            for records in (left, right)
            for key, count in Counter(normalize(k) for k in records).items()
            if count > 1
        }
        return tuple(
            [
                normalize(key) if normalize(key) not in ambiguous else key
                for key in records
            ]
            for records in (left, right)
        )

    old_keys, new_keys = identities(
        [h["key"] for h in base["headers"]], [h["key"] for h in head["headers"]]
    )
    old_unit_keys, new_unit_keys = identities(base["units"], head["units"])
    before = dict(zip(old_keys, base["headers"]))
    after = dict(zip(new_keys, head["headers"]))
    changes = []
    for key in before.keys() | after.keys():
        old, new = before.get(key), after.get(key)
        old_units = {old_unit_keys[i] for i in old["unit_ids"]} if old else set()
        new_units = {new_unit_keys[i] for i in new["unit_ids"]} if new else set()
        added, removed = new_units - old_units, old_units - new_units
        if added or removed:
            changes.append(
                dict(
                    path=(new or old)["path"],
                    dependency=(new or old)["dependency"],
                    added=len(added),
                    removed=len(removed),
                    before=len(old_units),
                    after=len(new_units),
                )
            )
    changes.sort(key=lambda c: (-max(c["added"], c["removed"]), c["path"]))
    return dict(
        partial=base["status"] != "complete" or head["status"] != "complete",
        changes=changes,
    )
