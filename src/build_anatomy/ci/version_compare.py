"""Compare release and development measurements without treating noise as proof."""

from __future__ import annotations

import json
import math
from pathlib import Path

from .comparison_page import write_page
from ..comparisons import showcase_context as context, match_records

FIELDS = [
    ("duration", "Duration (s)", 1),
    ("cpu_s", "CPU (s)", 1),
    ("peak_process_rss_bytes", "Peak RSS (MiB)", 1024**2),
]


def value(record: dict, key: str) -> float | None:
    result = record.get(key)
    if (
        isinstance(result, (int, float))
        and not isinstance(result, bool)
        and math.isfinite(result)
        and result >= 0
    ):
        return result
    return None


def relative_change(base: float | None, dev: float | None) -> float | None:
    # Missing and zero baselines do not imply an infinite regression. Retain the
    # actual values, but leave the percentage and its attention flag unknown.
    return (dev / base - 1) * 100 if base not in (0, None) and dev is not None else None


def target_changes(
    base: list[dict],
    dev: list[dict],
    minimum: float = 5,
    threshold: float = 20,
    *,
    flag: bool = True,
) -> tuple[list[dict], list[dict]]:
    if (
        not math.isfinite(minimum)
        or minimum < 0
        or not math.isfinite(threshold)
        or threshold <= 0
    ):
        raise ValueError(
            "Minimum duration must be nonnegative and change threshold positive"
        )
    left, right = ({r["name"]: r for r in records} for records in (base, dev))
    if match_records(base, dev, lambda row: row["name"]).ambiguous:
        raise ValueError("Duplicate target names cannot be compared unambiguously")
    matched, unmatched = [], []
    for name in left.keys() | right.keys():
        a, b = left.get(name, {}), right.get(name, {})
        # Use either side: a target that grows from 2 s to 10 s must not vanish
        # from the report. Compare exact build-relative names, never basenames.
        if max(value(a, "duration") or 0, value(b, "duration") or 0) < minimum:
            continue
        changes = {
            key: relative_change(value(a, key), value(b, key)) for key, _, _ in FIELDS
        }
        flags = [
            key
            for key, change in changes.items()
            if flag and change is not None and abs(change) >= threshold - 1e-10
        ]
        row = {"name": name, "release": a, "dev": b, "changes": changes, "flags": flags}
        if name in left and name in right:
            matched.append(row)
        else:
            row["status"] = "Added" if name in right else "Removed"
            unmatched.append(row)
    # Start with the largest increases; reversing the sort brings the largest
    # decreases first. Unknown percentages remain last in either direction.
    matched.sort(
        key=lambda r: (
            -r["changes"]["duration"]
            if r["changes"]["duration"] is not None
            else math.inf,
            r["name"],
        )
    )
    unmatched.sort(
        key=lambda r: (
            -max(
                value(r["release"], "duration") or 0, value(r["dev"], "duration") or 0
            ),
            r["name"],
        )
    )
    return matched, unmatched


def write_version_comparison(
    destination: Path,
    release: dict,
    dev: dict,
    *,
    minimum: float = 5,
    threshold: float = 20,
) -> dict:
    a, b = release["metadata"], dev["metadata"]
    native = a.get("kind") == "native"
    identity = "project" if native else "package"
    if (
        release.get("schema_version") != 1
        or dev.get("schema_version") != 1
        or a.get("kind") not in ("package", "native")
        or b.get("kind") != a.get("kind")
        or a[identity] != b[identity]
        or a.get("channel") != "release"
        or b.get("channel") != "dev"
        or a.get("status") != "success"
        or b.get("status") != "success"
    ):
        raise ValueError(
            "Expected successful release/dev measurements for the same project"
        )
    comparable, notes = context(a, b)
    am, bm = release["metrics"], dev["metrics"]
    matched, unmatched = target_changes(
        am["targets"], bm["targets"], minimum, threshold, flag=comparable
    )
    flagged = sum(bool(r["flags"]) for r in matched)
    summary = {
        "policy": "showcase/1",
        "minimum_duration_s": minimum,
        "change_threshold_percent": threshold,
        "flags_enabled": comparable,
        "matched_targets": len(matched),
        "flagged_targets": flagged,
        "unmatched_targets": len(unmatched),
    }
    title = f"{a[identity]} · Release vs development"
    from .version_page import render

    write_page(
        destination, title, render(release, dev, matched, unmatched, summary, notes)
    )
    (destination / "comparison.json").write_text(
        json.dumps(
            {
                "schema_version": 1,
                "summary": summary,
                "release": release,
                "dev": dev,
                "matched": matched,
                "unmatched": unmatched,
                "notes": notes,
            },
            indent=2,
        )
        + "\n"
    )
    return summary


def publish_comparisons(
    destination: Path, reports: list[dict], *, minimum: float = 5, threshold: float = 20
) -> dict:
    versions = {}
    for report in reports:
        if report["kind"] in ("package", "native") and report.get("channel") in (
            "release",
            "dev",
        ):
            key = (
                f"native/{report['project']}"
                if report["kind"] == "native"
                else report["package"]
            )
            versions.setdefault(key, {})[report["channel"]] = report
    comparisons = {}
    for package, channels in versions.items():
        if set(channels) != {"release", "dev"}:
            continue
        documents = []
        try:
            for channel in ("release", "dev"):
                report = channels[channel]
                from ..comparison_payload import read_public

                document = read_public(destination / report["path"])
                metadata = document["metadata"]
                # Never join a new report with stale measurements accidentally
                # left in its artifact. Both identity and revision must match.
                if (
                    any(
                        str(metadata.get(k)) != str(report.get(k))
                        for k in (
                            "project" if report["kind"] == "native" else "package",
                            "kind",
                            "channel",
                            "version",
                            "run_id",
                            "run_attempt",
                        )
                    )
                    or metadata["source"] != report["source"]
                ):
                    raise ValueError("Measurements do not match the published report")
                # Older reports lack a generation timestamp. Keep the artifact
                # date available here with its own label, never as a release date.
                metadata["artifact_created_at"] = report.get("created_at")
                documents.append(document)
            path = f"{package}/compare"
            summary = write_version_comparison(
                destination / path, *documents, minimum=minimum, threshold=threshold
            )
            comparisons[package] = {"path": path, **summary}
        except (ValueError, KeyError, OSError, TypeError) as exc:
            # Retained HTML may lack the versioned comparison pair. Keep publishing the
            # individual reports; do not offer a broken comparison link.
            print(f"Cannot compare {package}: {exc}")
    return comparisons
