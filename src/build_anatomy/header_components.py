"""Presentation groups for includes, kept separate from invalidation identities.

Every header belongs to one component. Work is still a union of compilation
commands: a command can use several components, so component costs overlap.
Grouping changes never alter the per-header records used by PR comparisons.
"""

from __future__ import annotations

from collections import defaultdict
from fnmatch import fnmatchcase
import hashlib
import re

CATEGORIES = {
    "external": "External dependencies",
    "subproject": "Subprojects & vendored libraries",
    "project": "Project components",
    "system": "System & toolchain",
    "other": "Other",
}
_NAMES = {
    "boost_math": "Boost.Math",
    "boost": "Boost",
    "eigen": "Eigen",
    "eigen3": "Eigen",
    "highs": "HiGHS",
    "duccfft": "ducc0",
    "ducc0": "ducc0",
    "unuran": "UNU.RAN",
    "qhull_r": "Qhull",
    "qhull": "Qhull",
    "superlu": "SuperLU",
    "arpack": "ARPACK",
    "cephes": "Cephes",
    "pythran": "Pythran",
    "xsf": "xsf",
    "pybind11": "pybind11",
    "nanobind": "nanobind",
    "pocketfft": "pocketfft",
}
_VENDOR = {"subprojects", "vendor", "_vendor", "third_party", "extern", "external"}


def validate_header_config(config: dict) -> None:
    if set(config) - {"min_headers", "groups"}:
        raise ValueError("Header grouping accepts only min_headers and groups")
    minimum = config.get("min_headers", 5)
    if type(minimum) is not int or minimum < 1:
        raise ValueError("min_headers must be a positive integer")
    groups = config.get("groups", [])
    if not isinstance(groups, list):
        raise ValueError("groups must be an array of tables")
    names = set()
    for group in groups:
        if not isinstance(group, dict) or set(group) - {"name", "patterns", "category"}:
            raise ValueError("Each header group accepts name, patterns and category")
        name, patterns = group.get("name"), group.get("patterns")
        if not isinstance(name, str) or not name.strip() or name in names:
            raise ValueError("Each header group needs a distinct, nonempty name")
        names.add(name)
        if (
            not isinstance(patterns, list)
            or not patterns
            or not all(isinstance(p, str) and p for p in patterns)
        ):
            raise ValueError(f"Header group {name!r} needs a nonempty patterns array")
        category = group.get("category", "project")
        if not isinstance(category, str) or category not in CATEGORIES.keys() - {
            "other"
        }:
            raise ValueError(f"Unknown category for header group {name!r}")


def _automatic(header: dict) -> tuple[str, str, str]:
    """Return category, component identity and label using conservative paths.

    Source/build-relative prefixes distinguish two vendored copies. For project
    code, use a shallow directory label rather than guessing semantic ownership;
    arbitrary libraries can override this with explicit patterns.
    """
    key, dependency = header["key"], header["dependency"]
    if header["kind"] == "system":
        return "system", "toolchain", "System / toolchain"
    local = key.startswith(("source:", "build:"))
    relative = key.split(":", 1)[1] if local else None
    if local:
        parts = relative.split("/")
        lower = [p.lower() for p in parts]
        for i, part in enumerate(lower[:-2]):
            if part in _VENDOR:
                root = "/".join(parts[: i + 2])
                name = _NAMES.get(lower[i + 1], parts[i + 1])
                return "subproject", root, name
        # Recognizable libraries sometimes live in-tree without a vendor dir.
        if header["kind"] == "dependency":
            for i, part in enumerate(lower[:-1]):
                if part in _NAMES:
                    return "subproject", "/".join(parts[: i + 1]), _NAMES[part]
        parent = parts[:-1]
        # Skip conventional source/include containers: src/mypkg/feature or
        # include/mypkg/feature should suggest mypkg/feature, not just src.
        prefix = 1 if parent and parent[0] in {"src", "include"} else 0
        directories = parent[prefix:]
        if len(directories) >= 2 and directories[1] not in {"src", "include"}:
            root = "/".join(parent[: prefix + 2])
        elif directories:
            root = "/".join(parent[: prefix + 1])
        else:
            return "other", "other", "Other"
        return "project", root, root
    if header["kind"] == "dependency":
        name = "CPython C API" if dependency == "Python C API" else dependency
        return "external", dependency, name
    return "other", "other", "Other"


def group_components(data: dict | None, config: dict | None = None) -> None:
    """Attach component summaries without dropping headers or double-counting work."""
    if data is None or data.get("status") == "unavailable":
        return
    from .header_exposure import summarize_units

    config = config or {}
    validate_header_config(config)
    minimum = config.get("min_headers", 5)
    candidates = {}
    for i, header in enumerate(data["headers"]):
        explicit = False
        for rule in config.get("groups", []):
            # Match full stable identities, not basenames or report-relative
            # paths. The first matching rule wins; no header is duplicated.
            if any(fnmatchcase(header["key"], pattern) for pattern in rule["patterns"]):
                category, identity, name = (
                    rule.get("category", "project"),
                    "configured:" + rule["name"],
                    rule["name"],
                )
                explicit = True
                break
        else:
            category, identity, name = _automatic(header)
        group = candidates.setdefault(
            (category, identity),
            dict(
                category=category,
                identity=identity,
                name=name,
                header_ids=[],
                explicit=explicit,
            ),
        )
        group["header_ids"].append(i)
    components = []
    other = dict(
        category="other", identity="other", name="Other", header_ids=[], explicit=False
    )
    folded = []
    for group in candidates.values():
        if group["category"] == "other" or (
            not group["explicit"] and len(group["header_ids"]) < minimum
        ):
            other["header_ids"].extend(group["header_ids"])
            if group["category"] != "other":
                folded.append(group["name"])
        else:
            components.append(group)
    if other["header_ids"]:
        components.append(other)
    # Distinct vendored copies stay separate. Show the path when their friendly
    # names collide so the overview still tells readers which copy they see.
    by_name = defaultdict(list)
    for component in components:
        by_name[(component["category"], component["name"])].append(component)
    for matches in by_name.values():
        if len(matches) > 1:
            for component in matches:
                component["name"] += f" ({component['identity']})"
    for component in components:
        headers = [data["headers"][i] for i in component["header_ids"]]
        ids = sorted({u for h in headers for u in h["unit_ids"]})
        component.update(summarize_units(data["units"], ids))
        component["headers"] = len(headers)
        component["generated_headers"] = sum(h["generated"] for h in headers)
        # Stable filenames don't depend on sort order or arbitrary config names.
        identity = component["category"] + ":" + component["identity"]
        slug = (
            re.sub(r"[^a-z0-9]+", "-", component["name"].lower()).strip("-")[:60]
            or "component"
        )
        suffix = hashlib.sha256(identity.encode()).hexdigest()[:10]
        component["filename"] = f"headers/{slug}-{suffix}"
    metric = (
        "cpu_s" if any(u["cpu_s"] is not None for u in data["units"]) else "duration_s"
    )
    components.sort(key=lambda c: (c[metric] is None, -(c[metric] or 0), c["name"]))
    data["components"] = components
    data["component_grouping"] = dict(
        min_headers=minimum, folded=sorted(folded), config=config
    )


def component_payload(data: dict, component: dict) -> dict:
    """Only embed this component's headers and units in its offline detail page."""
    unit_ids = component["unit_ids"]
    remap = {old: new for new, old in enumerate(unit_ids)}
    return dict(
        units=[data["units"][i] for i in unit_ids],
        extensions=data["extensions"],
        consumer_label=data.get("consumer_label", "extensions"),
        headers=[
            {
                **data["headers"][i],
                "unit_ids": [remap[u] for u in data["headers"][i]["unit_ids"]],
            }
            for i in component["header_ids"]
        ],
    )
