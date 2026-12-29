"""Portable standalone wheel snapshots; no build archive or renderer dependency."""

from __future__ import annotations

from dataclasses import asdict
import json
from pathlib import Path
from typing import Any

from . import __version__
from .storage import validate_document
from .wheel_analysis import CLASSIFICATION_VERSION, inspect_wheel
from .wheel_observations import (
    WheelIdentity,
    WheelMember,
    WheelObservation,
    filename_identity,
    read_wheel,
    validate_observation,
)

KIND = "build-anatomy.wheel-snapshot"


def encode_snapshot(wheel: WheelObservation) -> dict[str, Any]:
    if wheel.sha256 is None:
        raise ValueError("Standalone snapshots require an archive SHA-256")
    result = dict(
        kind=KIND,
        schema_version=1,
        producer_version=__version__,
        classification_version=CLASSIFICATION_VERSION,
        filename=wheel.filename,
        identity=asdict(wheel.identity) if wheel.identity else None,
        sha256=wheel.sha256,
        latest_member_date=wheel.latest_member_date,
        totals=inspect_wheel(wheel)["totals"],
        members=[asdict(m) for m in sorted(wheel.members, key=lambda m: m.path)],
    )
    # Convert tuples to their JSON array representation before schema validation.
    result = json.loads(json.dumps(result))
    decode_snapshot(result)
    return result


def decode_snapshot(data: Any) -> WheelObservation:
    if not isinstance(data, dict) or data.get("kind") != KIND:
        raise ValueError(
            "Expected a standalone wheel snapshot, not wheel-size.json, a build archive or a comparison"
        )
    if data.get("schema_version") != 1:
        raise ValueError(
            f"Unsupported wheel snapshot schema version: {data.get('schema_version')!r}"
        )
    if data.get("classification_version") != CLASSIFICATION_VERSION:
        raise ValueError(
            f"Unsupported wheel classification version: {data.get('classification_version')!r}"
        )
    validate_document("wheel-snapshot", data)
    ident = data["identity"]
    identity = (
        WheelIdentity(
            ident["distribution"],
            ident["version"],
            ident["build_tag"],
            tuple(ident["tags"]),
        )
        if ident
        else None
    )
    if identity != filename_identity(data["filename"]):
        raise ValueError("Snapshot identity does not match its original filename")
    wheel = WheelObservation(
        data["filename"],
        data["totals"]["archive_bytes"],
        tuple(WheelMember(**m) for m in data["members"]),
        data["sha256"],
        identity,
        data.get("latest_member_date"),
    )
    validate_observation(wheel)
    if inspect_wheel(wheel)["totals"] != data["totals"]:
        raise ValueError("Snapshot totals do not match member observations")
    return wheel


def load_wheel(path: Path) -> WheelObservation:
    if path.suffix.lower() == ".json":
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
        except ValueError as exc:
            raise ValueError(
                f"Cannot read wheel snapshot {path.name!r}: {exc}"
            ) from exc
        return decode_snapshot(data)
    return read_wheel(path, fingerprint=True)
