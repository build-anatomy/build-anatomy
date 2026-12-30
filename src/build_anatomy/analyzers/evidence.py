"""Portable Bloaty evidence and semantic validation, independent of live inputs."""

from __future__ import annotations

from dataclasses import asdict
import json
from pathlib import Path

from .. import __version__
from ..storage import validate_document
from ..wheel_observations import WheelObservation, validate_member_path
from ..wheel_analysis import native_candidate
from .bloaty import Config, KEYS, SOURCES, SECTION_KEY, SYMBOL_KEY

WHEEL_KIND = "build-anatomy.wheel-bloaty"
POLICY = "elf-shared-and-scripts/1"


def validate_result(record: dict) -> None:
    validate_document("bloaty-result", record)
    rows = record["rows"]
    if len({r["label"] for r in rows}) != len(rows):
        raise ValueError("Duplicate Bloaty row labels")
    if record["status"] == "ok":
        if (
            record["reason"] is not None
            or not rows
            or record["input_sha256"] is None
            or record["elf"] is None
        ):
            raise ValueError("Incomplete successful Bloaty result")
        if sum(r["file_bytes"] for r in rows) != record["input_file_bytes"]:
            raise ValueError("Bloaty file totals do not reconcile")
    elif rows or not record["reason"]:
        raise ValueError("Unmeasured Bloaty result must have a reason and no rows")
    options = record["options"]
    if options["source"] == "sections":
        if options["limit"] != 0 or any(r["kind"] != "section" for r in rows):
            raise ValueError("Sections must include all rows")
    else:
        kind = "symbol" if options["source"] == "symbols" else "compileunit"
        if not 1 <= options["limit"] <= 100 or any(
            r["kind"] not in {kind, "other", "synthetic"} for r in rows
        ):
            raise ValueError("Invalid detail result")


def validate_extensions(extensions: dict) -> None:
    # Unknown versions and legacy opaque bloaty.sections/1 remain untouched.
    for key in KEYS:
        if key in extensions:
            record = extensions[key]["data"]
            validate_result(record)
            if record["options"]["source"] != SOURCES[key]:
                raise ValueError("Bloaty extension source does not match its key")


def coverage(members: list[dict]) -> dict:
    result = dict(
        candidate_files=len(members),
        candidate_bytes=sum(m["file_bytes"] for m in members),
        analyzed_files=0,
        analyzed_bytes=0,
        failed_files=0,
        skipped_files=0,
        unavailable_files=0,
    )
    for member in members:
        status = member["extensions"][SECTION_KEY]["data"]["status"]
        if status == "ok":
            result["analyzed_files"] += 1
            result["analyzed_bytes"] += member["file_bytes"]
        else:
            result[status + "_files"] += 1
    return result


def make_wheel_evidence(
    wheel: WheelObservation, members: list[dict], config: Config, symbols: int
) -> dict:
    result = dict(
        kind=WHEEL_KIND,
        schema_version=1,
        producer_version=__version__,
        wheel=dict(
            filename=wheel.filename,
            sha256=wheel.sha256,
            archive_bytes=wheel.archive_bytes,
        ),
        policy=dict(selection=POLICY, limits=asdict(config), symbols=symbols),
        coverage=coverage(members),
        members=sorted(members, key=lambda member: member["path"]),
    )
    validate_wheel_evidence(result, wheel)
    return result


def validate_wheel_evidence(document: dict, wheel: WheelObservation) -> None:
    validate_document("wheel-bloaty", document)
    if (
        wheel.sha256 is None
        or document["wheel"]["sha256"] != wheel.sha256
        or document["wheel"]["archive_bytes"] != wheel.archive_bytes
    ):
        raise ValueError("Bloaty sidecar does not match the wheel digest and size")
    sizes = {m.path: m.uncompressed_bytes for m in wheel.members}
    seen = set()
    for member in document["members"]:
        path = member["path"]
        validate_member_path(path)
        if path in seen or path not in sizes or member["file_bytes"] != sizes[path]:
            raise ValueError(
                "Bloaty sidecar has duplicate, unknown or mismatched members"
            )
        parts = path.split("/")
        if native_candidate(path) != "shared-object" and not (
            len(parts) > 2
            and parts[0].endswith(".data")
            and parts[1] == "scripts"
            and native_candidate(path) is None
        ):
            raise ValueError("Bloaty member is outside the recorded selection policy")
        seen.add(path)
        validate_extensions(member["extensions"])
        records = [extension["data"] for extension in member["extensions"].values()]
        for record in records:
            if record["input_file_bytes"] != sizes[path]:
                raise ValueError("Bloaty input length does not match wheel inventory")
        digests = {r["input_sha256"] for r in records if r["input_sha256"] is not None}
        if len(digests) > 1:
            raise ValueError("Bloaty analyses describe different binary bytes")
        has_symbols = SYMBOL_KEY in member["extensions"]
        if has_symbols != bool(document["policy"]["symbols"]):
            raise ValueError("Bloaty symbol coverage contradicts requested policy")
        if (
            has_symbols
            and member["extensions"][SYMBOL_KEY]["data"]["options"]["limit"]
            != document["policy"]["symbols"]
        ):
            raise ValueError("Bloaty symbol limit contradicts requested policy")
    if document["coverage"] != coverage(document["members"]):
        raise ValueError("Bloaty sidecar coverage does not match member observations")
    shared = {path for path in sizes if native_candidate(path) == "shared-object"}
    if not shared <= seen:
        raise ValueError("Bloaty sidecar omits shared-object candidates")


def load_wheel_evidence(path: Path, wheel: WheelObservation) -> dict:
    document = json.loads(path.read_text(encoding="utf-8"))
    validate_wheel_evidence(document, wheel)
    return document


def all_failed(document: dict) -> bool:
    counts = document["coverage"]
    return counts["failed_files"] > 0 and counts["analyzed_files"] == 0
