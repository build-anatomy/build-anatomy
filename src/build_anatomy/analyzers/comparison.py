"""Offline section deltas using the wheel inventory's authoritative pairings."""

from __future__ import annotations

from collections import defaultdict

from .. import __version__
from ..storage import validate_document
from ..wheel_compare import compare_wheels
from ..wheel_snapshot import encode_snapshot, decode_snapshot
from .bloaty import SECTION_KEY
from .evidence import validate_wheel_evidence
from .presentation import wheel_view

KIND = "build-anatomy.wheel-bloaty-comparison"
METRICS = ("file_bytes", "vm_bytes")


def section_delta(old: dict, new: dict) -> list[dict]:
    """Missing labels are zero only after both full measurements succeeded."""
    if old["status"] != "ok" or new["status"] != "ok":
        raise ValueError("Section deltas require two complete measurements")
    before = {r["label"]: r for r in old["rows"]}
    after = {r["label"]: r for r in new["rows"]}
    rows = [
        dict(
            label=label,
            **{
                metric: after.get(label, {}).get(metric, 0)
                - before.get(label, {}).get(metric, 0)
                for metric in METRICS
            },
        )
        for label in sorted(before.keys() | after.keys())
    ]
    if (
        sum(r["file_bytes"] for r in rows)
        != new["input_file_bytes"] - old["input_file_bytes"]
    ):
        raise ValueError("Section deltas do not reconcile with unpacked input changes")
    return rows


def compare_evidence(old_wheel, new_wheel, old: dict | None, new: dict | None) -> dict:
    for wheel, evidence in ((old_wheel, old), (new_wheel, new)):
        if evidence is not None:
            validate_wheel_evidence(evidence, wheel)
    before = {m["path"]: m for m in old["members"]} if old else {}
    after = {m["path"]: m for m in new["members"]} if new else {}
    # Different budgets can select different subsets. Conservatively suppress
    # aggregate deltas in that case, while retaining individual complete pairs.
    policies_match = bool(
        old
        and new
        and old["policy"]["selection"] == new["policy"]["selection"]
        and old["policy"]["limits"] == new["policy"]["limits"]
    )
    warnings = []
    if old and new and not policies_match:
        warnings.append(
            "Selection policies differ; aggregate section deltas are suppressed."
        )
    if old is None or new is None:
        warnings.append(
            "One-sided evidence: inventory and coverage only; no section delta."
        )
    pairs = []
    for row in compare_wheels(old_wheel, new_wheel)["files"]:
        left, right = before.get(row["baseline_path"]), after.get(row["candidate_path"])
        if left is None and right is None:
            continue
        baseline = left["extensions"][SECTION_KEY]["data"] if left else None
        candidate = right["extensions"][SECTION_KEY]["data"] if right else None
        delta = None
        status = row["status"]
        if status == "paired":
            if baseline is None or candidate is None:
                status = "one-sided"
            elif baseline["status"] != "ok" or candidate["status"] != "ok":
                status = "unmeasured"
            elif any(
                baseline[key] != candidate[key] for key in ("tool", "elf", "options")
            ):
                status = "incompatible"
                warnings.append(
                    "Tool identity, ELF machine/class or options differ; affected binary deltas are suppressed."
                )
            else:
                status = "comparable"
                delta = section_delta(baseline, candidate)
        pairs.append(
            dict(
                baseline_path=row["baseline_path"],
                candidate_path=row["candidate_path"],
                match_rule=row["match_rule"],
                status=status,
                rows=delta,
            )
        )
    totals = defaultdict(lambda: dict(file_bytes=0, vm_bytes=0))
    if policies_match:
        for pair in pairs:
            for row in pair["rows"] or []:
                for metric in METRICS:
                    totals[row["label"]][metric] += row[metric]
    return dict(
        pairs=pairs,
        sections=[dict(label=k, **v) for k, v in sorted(totals.items())],
        aggregate_available=policies_match,
        comparable_pairs=sum(p["status"] == "comparable" for p in pairs),
        warnings=sorted(set(warnings)),
        wheel_download_delta=new_wheel.archive_bytes - old_wheel.archive_bytes,
    )


def encode_delta(old_wheel, new_wheel, old, new) -> dict:
    document = dict(
        kind=KIND,
        schema_version=1,
        producer_version=__version__,
        baseline=dict(wheel=encode_snapshot(old_wheel), evidence=old),
        candidate=dict(wheel=encode_snapshot(new_wheel), evidence=new),
        analysis=compare_evidence(old_wheel, new_wheel, old, new),
    )
    validate_delta(document)
    return document


def validate_delta(document: dict) -> None:
    validate_document("wheel-bloaty-comparison", document)
    old, new = document["baseline"], document["candidate"]
    expected = compare_evidence(
        decode_snapshot(old["wheel"]),
        decode_snapshot(new["wheel"]),
        old["evidence"],
        new["evidence"],
    )
    if document["analysis"] != expected:
        raise ValueError("Bloaty comparison contradicts its source observations")


def comparison_view(document: dict) -> dict:
    groups, records, links = [], [], {}
    analysis = document["analysis"]
    for side in ("baseline", "candidate"):
        evidence = document[side]["evidence"]
        if evidence is None:
            continue
        view = wheel_view(evidence)
        groups.append(dict(name=side.title(), coverage=evidence["coverage"]))
        for record in view["records"]:
            record.update(id=f"{side}-{record['id']}", stage=side.title())
            pair = next(
                p for p in analysis["pairs"] if p[side + "_path"] == record["path"]
            )
            record["comparison_status"] = pair["status"]
            records.append(record)
            links[record["path"]] = record["id"]
    for pair in analysis["pairs"]:
        if pair["rows"] is None:
            continue
        # A delta is a presentation record, never a successful analyzer result.
        record = next(
            r.copy()
            for r in records
            if r["stage"] == "Candidate" and r["path"] == pair["candidate_path"]
        )
        record.update(
            id=f"delta-{len(records)}",
            stage="Candidate − baseline",
            delta=pair["rows"],
            symbols=None,
        )
        records.insert(0, record)
        links[record["path"]] = record["id"]
    return dict(
        mode="compare", groups=groups, records=records, links=links, comparison=analysis
    )
