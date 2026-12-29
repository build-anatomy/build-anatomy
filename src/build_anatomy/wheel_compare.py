"""Compare complete wheel inventories before choosing presentation cutoffs."""

from __future__ import annotations

from collections import defaultdict
from typing import Any

from packaging.utils import canonicalize_name
from packaging.version import InvalidVersion, Version

from . import __version__
from .storage import validate_document
from .wheel_analysis import CLASSIFICATION_VERSION, METRICS, inspect_wheel
from .wheel_observations import WheelObservation
from .wheel_snapshot import decode_snapshot, encode_snapshot

KIND = "build-anatomy.wheel-comparison"


def versioned_key(path: str, wheel: WheelObservation) -> tuple[str, str] | None:
    root, slash, suffix = path.partition("/")
    stem, dot, kind = root.rpartition(".")
    if (
        not slash
        or not dot
        or kind not in {"dist-info", "data"}
        or wheel.identity is None
    ):
        return None
    distribution, sep, version = stem.rpartition("-")
    try:
        if (
            sep
            and canonicalize_name(distribution) == wheel.identity.distribution
            and Version(version) == Version(wheel.identity.version)
        ):
            return kind, suffix
    except InvalidVersion:
        pass
    return None


def change_row(
    name: str, baseline: dict | None, candidate: dict | None
) -> dict[str, Any]:
    old = {m: baseline[m] if baseline else 0 for m in METRICS}
    new = {m: candidate[m] if candidate else 0 for m in METRICS}
    return dict(
        name=name,
        baseline=old,
        candidate=new,
        delta={m: new[m] - old[m] for m in METRICS},
    )


def compare_wheels(
    baseline: WheelObservation, candidate: WheelObservation
) -> dict[str, Any]:
    old_view, new_view = inspect_wheel(baseline), inspect_wheel(candidate)
    old = {m["path"]: m for m in old_view["files"]}
    new = {m["path"]: m for m in new_view["files"]}
    pairs: list[tuple[str | None, str | None, str | None]] = [
        (p, p, "exact") for p in sorted(old.keys() & new.keys())
    ]
    unmatched_old, unmatched_new = set(old) - set(new), set(new) - set(old)
    if (
        baseline.identity
        and candidate.identity
        and baseline.identity.distribution == candidate.identity.distribution
    ):
        old_keys, new_keys = defaultdict(list), defaultdict(list)
        for path in sorted(unmatched_old):
            if key := versioned_key(path, baseline):
                old_keys[key].append(path)
        for path in sorted(unmatched_new):
            if key := versioned_key(path, candidate):
                new_keys[key].append(path)
        for key in sorted(old_keys.keys() & new_keys.keys()):
            if len(old_keys[key]) == len(new_keys[key]) == 1:
                left, right = old_keys[key][0], new_keys[key][0]
                pairs.append((left, right, "versioned-root"))
                unmatched_old.remove(left)
                unmatched_new.remove(right)
    pairs += [(p, None, None) for p in sorted(unmatched_old)]
    pairs += [(None, p, None) for p in sorted(unmatched_new)]
    files = []
    for left, right, rule in pairs:
        row = change_row(right or left or "", old.get(left), new.get(right))
        row.update(
            baseline_path=left,
            candidate_path=right,
            match_rule=rule,
            status="added"
            if left is None
            else "removed"
            if right is None
            else "paired",
        )
        files.append(row)
    files.sort(
        key=lambda r: (r["name"], r["baseline_path"] or "", r["candidate_path"] or "")
    )
    overhead = change_row(
        "ZIP overhead",
        {"compressed_bytes": baseline.overhead_bytes, "uncompressed_bytes": 0},
        {"compressed_bytes": candidate.overhead_bytes, "uncompressed_bytes": 0},
    )
    summary = {}
    for metric, total in [
        ("compressed_bytes", "archive_bytes"),
        ("uncompressed_bytes", "uncompressed_bytes"),
    ]:
        rows = [*files, overhead]
        summary[total] = dict(
            baseline=old_view["totals"][total],
            candidate=new_view["totals"][total],
            delta=new_view["totals"][total] - old_view["totals"][total],
            growth=sum(max(0, r["delta"][metric]) for r in rows),
            shrinkage=sum(max(0, -r["delta"][metric]) for r in rows),
        )
    groups = {}
    for key in ("categories", "packages"):
        before = {r["name"]: r for r in old_view[key]}
        after = {r["name"]: r for r in new_view[key]}
        groups[key] = [
            change_row(name, before.get(name), after.get(name))
            for name in sorted(before.keys() | after.keys())
        ]
    warnings = []
    if not baseline.identity or not candidate.identity:
        warnings.append(
            "Unknown wheel identity on one or both sides; versioned-root matching is disabled."
        )
    else:
        for field in ("distribution", "tags", "build_tag"):
            if getattr(baseline.identity, field) != getattr(candidate.identity, field):
                warnings.append(
                    f"Wheel {field.replace('_', ' ')} differ; size changes may reflect different build or platform content."
                )
    return dict(
        summary=summary,
        files=files,
        overhead=overhead,
        **groups,
        counts=dict(
            added=len(unmatched_new),
            removed=len(unmatched_old),
            paired=len(pairs) - len(unmatched_old) - len(unmatched_new),
        ),
        warnings=warnings,
    )


def encode_comparison(
    baseline: WheelObservation, candidate: WheelObservation
) -> dict[str, Any]:
    result = dict(
        kind=KIND,
        schema_version=1,
        producer_version=__version__,
        classification_version=CLASSIFICATION_VERSION,
        baseline=encode_snapshot(baseline),
        candidate=encode_snapshot(candidate),
        analysis=compare_wheels(baseline, candidate),
    )
    validate_comparison(result)
    return result


def validate_comparison(document: Any) -> None:
    if not isinstance(document, dict) or document.get("kind") != KIND:
        raise ValueError("Expected a standalone wheel comparison")
    if (
        document.get("schema_version") != 1
        or document.get("classification_version") != CLASSIFICATION_VERSION
    ):
        raise ValueError(
            "Unsupported wheel comparison schema or classification version"
        )
    validate_document("wheel-comparison", document)
    old, new = (
        decode_snapshot(document["baseline"]),
        decode_snapshot(document["candidate"]),
    )
    if compare_wheels(old, new) != document["analysis"]:
        raise ValueError("Comparison accounting does not match its source observations")


def percentage(baseline: int, delta: int) -> str:
    if baseline == 0:
        return "new" if delta else "—"
    return f"{delta / baseline * 100:+.1f}%"


def comparison_text(
    baseline: WheelObservation, candidate: WheelObservation, top: int = 10
) -> str:
    view = compare_wheels(baseline, candidate)
    lines = [f"{baseline.filename} → {candidate.filename}"]
    for label, wheel in [("Baseline", baseline), ("Candidate", candidate)]:
        identity = wheel.identity
        lines.append(
            f"{label} identity: "
            + (
                f"{identity.distribution} {identity.version}; build {identity.build_tag or 'none'}; "
                + ", ".join(identity.tags)
                if identity
                else "unknown"
            )
        )
    for metric, label in [
        ("archive_bytes", "Download"),
        ("uncompressed_bytes", "Unpacked payload"),
    ]:
        s = view["summary"][metric]
        lines += [
            f"{label}: {s['baseline']:,} → {s['candidate']:,} bytes; {s['delta']:+,} ({percentage(s['baseline'], s['delta'])}); growth +{s['growth']:,}, shrinkage -{s['shrinkage']:,}"
        ]
    lines += [
        f"Files: +{view['counts']['added']} added, -{view['counts']['removed']} removed, {view['counts']['paired']} paired",
        "Equal sizes do not establish equal contents. Directory/category views are alternative breakdowns.",
    ]
    for metric in METRICS:
        for group in ("packages", "categories", "files"):
            rows = view[group]
            for growing in (True, False):
                changes = sorted(
                    (
                        r
                        for r in rows
                        if (
                            r["delta"][metric] > 0
                            if growing
                            else r["delta"][metric] < 0
                        )
                    ),
                    key=lambda r: (-abs(r["delta"][metric]), r["name"]),
                )
                lines += [
                    "",
                    f"{group.title()} {metric} — "
                    + ("increases" if growing else "decreases")
                    + ":",
                ]
                for r in changes[:top]:
                    status = f" [{r['status']}]" if "status" in r else ""
                    lines.append(
                        f"  {r['delta'][metric]:+,} ({percentage(r['baseline'][metric], r['delta'][metric])})  {r['name']}{status}"
                    )
                if len(changes) > top:
                    residual = sum(r["delta"][metric] for r in changes[top:])
                    lines.append(
                        f"  {residual:+,}  Remaining {len(changes) - top} changes"
                    )
    lines.append(
        f"ZIP overhead: {view['overhead']['delta']['compressed_bytes']:+,} download bytes (counted separately)"
    )
    return "\n".join(lines)
