"""Versioned comparison eligibility and conservative identity matching.

A policy states the intended varying axis. Unknown required facts never compare
as equal. Publication trust and same-workflow rules remain the CI layer's job;
these policies also work for private histories spanning workflow runs.
"""

from __future__ import annotations

from collections import defaultdict
from dataclasses import dataclass, field
import re
from typing import Any, Callable

from .model import BuildRun, Action
from .model.artifacts import Target, Artifact


@dataclass(frozen=True)
class Policy:
    name: str
    axis: str
    required: tuple[str, ...]
    version: int = 1
    normalize_python_abi: bool = False


_COMMON = (
    "source.repository",
    "configuration.profile",
    "environment.output.os",
    "environment.output.architecture",
)
_TIMING = (
    "environment.build.os",
    "environment.build.architecture",
    "environment.build.cpu_model",
    "configuration.jobs",
    "configuration.cache",
)
_CONFIG = ("configuration.requested", "configuration.verified")
POLICIES = {
    "source": Policy(
        "source",
        "source.revision",
        _COMMON + _TIMING + _CONFIG + ("environment.toolchains",),
    ),
    "toolchain": Policy(
        "toolchain",
        "environment.toolchains",
        _COMMON + _TIMING + _CONFIG + ("source.revision",),
    ),
    "configuration": Policy(
        "configuration",
        "configuration",
        _COMMON + _TIMING[:-2] + ("source.revision", "environment.toolchains"),
    ),
    "binary-size": Policy(
        "binary-size",
        "source.revision",
        _COMMON + _CONFIG + ("environment.toolchains",),
    ),
}


@dataclass
class Eligibility:
    policy: str
    version: int
    axis: str
    eligible: bool
    reasons: list[str] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)
    metrics: dict[str, bool] = field(default_factory=dict)


def _get(run, key):
    value = run
    for part in key.split("."):
        value = (
            value.get(part) if isinstance(value, dict) else getattr(value, part, None)
        )
    return value


def _known(value):
    return value is not None and value not in ("", "unknown", [], {})


def eligibility(base: BuildRun, head: BuildRun, policy: str = "source") -> Eligibility:
    selected = POLICIES[policy]
    reasons = []
    warnings = []
    for key in selected.required:
        left, right = _get(base, key), _get(head, key)
        if not _known(left) or not _known(right):
            reasons.append(f"Unknown required context: {key}")
        elif left != right:
            reasons.append(f"Context differs: {key}")
    if base.status != "success" or head.status != "success":
        reasons.append("Both measurements must be successful")
    left, right = _get(base, selected.axis), _get(head, selected.axis)
    if not _known(left) or not _known(right):
        reasons.append(f"Unknown varying axis: {selected.axis}")
    elif left == right:
        warnings.append("Repeated attempts at the same varying-axis value")
    if base.environment.dependencies != head.environment.dependencies:
        warnings.append("Recorded dependency sets differ")
    if base.environment.analyzer != head.environment.analyzer:
        warnings.append("Analyzer environments differ (informational)")
    allowed = not reasons
    metrics = dict(
        timing=allowed and policy != "binary-size",
        binary_size=allowed,
        compiler_cpu=allowed and policy != "binary-size",
        process_rss=allowed and policy != "binary-size",
    )
    methods = [
        {(r.method, r.scope) for r in run.resources if r.association == "accepted"}
        for run in (base, head)
    ]
    for run in (base, head):
        timed = {
            a.id
            for a in run.actions
            if a.duration_ns is not None and a.parent_id is None
        }
        captured = {
            r.action_id
            for r in run.resources
            if r.association == "accepted"
            and r.compiler_cpu_ns is not None
            and r.peak_process_rss_bytes is not None
        }
        if not timed or not timed <= captured:
            metrics["compiler_cpu"] = metrics["process_rss"] = False
            warnings.append(
                "Resource coverage is incomplete; CPU/RSS regression flags suppressed"
            )
    if not methods[0] or methods[0] != methods[1]:
        metrics["compiler_cpu"] = metrics["process_rss"] = False
        warnings.append("Capture method/scope differs or is unknown")
    return Eligibility(
        selected.name,
        selected.version,
        selected.axis,
        allowed,
        reasons,
        list(dict.fromkeys(warnings)),
        metrics,
    )


@dataclass
class Matches:
    matched: list[tuple[Any, Any]] = field(default_factory=list)
    unmatched: list[dict] = field(default_factory=list)
    ambiguous: list[dict] = field(default_factory=list)


def match_records(
    left: list, right: list, key: Callable, right_key: Callable | None = None
) -> Matches:
    """Never choose arbitrarily from duplicate matching keys on either side."""
    maps = []
    result = Matches()
    for side, records in enumerate((left, right)):
        groups = defaultdict(list)
        for record in records:
            identity = (right_key or key)(record) if side else key(record)
            if identity is None:
                result.unmatched.append(
                    dict(
                        key=None,
                        before=[record] if side == 0 else [],
                        after=[record] if side == 1 else [],
                        reason="unknown-matching-key",
                    )
                )
            else:
                groups[identity].append(record)
        maps.append(groups)
    before, after = maps
    for identity in sorted(before.keys() | after.keys(), key=repr):
        a, b = before.get(identity, []), after.get(identity, [])
        if len(a) > 1 or len(b) > 1:
            result.ambiguous.append(
                dict(key=identity, before=a, after=b, reason="duplicate-matching-key")
            )
        elif a and b:
            result.matched.append((a[0], b[0]))
        else:
            result.unmatched.append(
                dict(
                    key=identity, before=a, after=b, reason="removed" if a else "added"
                )
            )
    return result


def _abi(value: str, normalize: bool) -> str:
    return re.sub(r"\.cpython-\d+(?=-)", ".cpython", value) if normalize else value


def target_key(
    target: Target, project: str, *, normalize_python_abi: bool = False
) -> tuple:
    # Output variants distinguish same-named targets in subdirectories and SIMD
    # specializations. Inclusive costs are never summed across these matches.
    return (
        project,
        target.subproject,
        target.kind,
        target.name,
        tuple(sorted(_abi(o, normalize_python_abi) for o in target.outputs)),
    )


def action_key(action: Action) -> tuple | None:
    if action.variant is None:
        return None
    return (
        action.kind,
        action.language,
        action.tool,
        tuple(sorted(action.inputs)),
        action.variant,
    )


def artifact_key(artifact: Artifact, *, normalize_python_abi: bool = False) -> tuple:
    return (
        artifact.root,
        artifact.stage,
        artifact.kind,
        _abi(artifact.path, normalize_python_abi),
    )


def project_identity(run: BuildRun) -> str:
    metadata = (
        run.extensions.get("build-anatomy/1", {}).get("data", {}).get("metadata", {})
    )
    return run.source.repository or metadata.get("project_name") or f"unknown:{run.id}"


def compare_runs(base: BuildRun, head: BuildRun, policy: str = "source") -> dict:
    from dataclasses import asdict

    selected = POLICIES[policy]
    left, right = project_identity(base), project_identity(head)

    def action_identity(action, project):
        key = action_key(action)
        return (project, key) if key is not None else None

    return dict(
        eligibility=asdict(eligibility(base, head, policy)),
        targets=match_records(
            base.targets,
            head.targets,
            lambda t: target_key(
                t, left, normalize_python_abi=selected.normalize_python_abi
            ),
            lambda t: target_key(
                t, right, normalize_python_abi=selected.normalize_python_abi
            ),
        ),
        actions=match_records(
            base.actions,
            head.actions,
            lambda a: action_identity(a, left),
            lambda a: action_identity(a, right),
        ),
        artifacts=match_records(
            base.artifacts,
            head.artifacts,
            lambda a: (
                left,
                artifact_key(a, normalize_python_abi=selected.normalize_python_abi),
            ),
            lambda a: (
                right,
                artifact_key(a, normalize_python_abi=selected.normalize_python_abi),
            ),
        ),
    )


def showcase_context(base: dict, dev: dict) -> tuple[bool, list[str]]:
    notes = []
    same_run = (
        base.get("run_id")
        and base.get("run_attempt")
        and str(base["run_id"]) == str(dev.get("run_id"))
        and str(base.get("run_attempt")) == str(dev.get("run_attempt"))
    )
    if not same_run:
        notes.append("These reports come from different workflow runs or attempts.")
    fields = (
        "architecture",
        "system",
        "compilers",
        "setup_args",
        "cpu_count",
        "cpu_model",
        "profile",
    )
    if base.get("profile") in {"cmake", "scikit-build-core"} or dev.get("profile") in {
        "cmake",
        "scikit-build-core",
    }:
        fields += ("generator", "build_system")
    if (
        base.get("profile") == "scikit-build-core"
        or dev.get("profile") == "scikit-build-core"
    ):
        fields += ("tools",)
    if base.get("kind") != "native":
        fields += ("python",)
    a, b = base.get("environment", {}), dev.get("environment", {})
    differences = [
        key for key in fields if not a.get(key) or not b.get(key) or a[key] != b[key]
    ]
    if differences:
        notes.append(
            "Recorded build environments differ or are incomplete: "
            + ", ".join(differences)
            + "."
        )
    if base.get("profile", "meson-python") != dev.get("profile", "meson-python"):
        differences.append("packaging profile")
        notes.append("Packaging profiles differ; these builds are not comparable.")
    comparable = bool(same_run and not differences)
    if not comparable:
        notes.append(
            "Automatic attention flags are disabled; inspect the context before attributing differences to source changes."
        )
    if base.get("dependencies") != dev.get("dependencies"):
        notes.append(
            "Isolated build dependencies differ; measurements may include dependency effects."
        )
    if base.get("external_dependencies") != dev.get("external_dependencies"):
        notes.append(
            "External native dependencies differ; measurements may include dependency effects."
        )
    if base.get("pregenerated_cython") != dev.get("pregenerated_cython"):
        notes.append(
            "Pre-generated Cython sources differ; checkout builds may include generation omitted by a source release."
        )
    return comparable, notes
