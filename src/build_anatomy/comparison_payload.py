"""Allowlisted public comparison data, separate from private run archives.

The summary is bounded independently of target count. Detailed derived values
have their own version and digest; they cannot be silently paired with another
run or revision. The dictionary returned by join_documents is an internal view
for comparison renderers, not an additional on-disk contract.
"""

from __future__ import annotations

from dataclasses import asdict
import hashlib
import json
from pathlib import Path
import re
import shutil

from .model import Summary, new_id
from .storage import validate_document
from .storage.archive import canonical

FILES = ("summary.json", "comparison-details.json")
DETAIL_KEYS = (
    "targets",
    "extensions",
    "header_exposure",
    "impact_index",
    "native_targets",
)
META_KEYS = (
    "pregenerated_cython",
    "measurement_id",
    "kind",
    "channel",
    "status",
    "package",
    "project",
    "repository",
    "source",
    "version",
    "build_version",
    "run_id",
    "run_attempt",
    "resolved_at",
    "generated_at",
    "created_at",
    "profile",
    "backend",
    "dependencies",
    "external_dependencies",
    "environment",
    "flags",
    "timings_s",
    "started_ns",
    "ended_ns",
    "jobs",
    "tools",
)
ENV_KEYS = (
    "architecture",
    "system",
    "python",
    "cpu_count",
    "cpu_model",
    "compilers",
    "setup_args",
    "profile",
    "generator",
    "build_system",
    "tools",
    "memory_bytes",
)
SOURCE_KEYS = (
    "kind",
    "revision",
    "dirty",
    "sha",
    "branch",
    "tag",
    "version",
    "url",
    "sha256",
    "released_at",
    "committed_at",
)


def _safe(value):
    """Public comparisons don't need original absolute paths or flag strings."""
    if isinstance(value, dict):
        return {_safe(k): _safe(v) for k, v in value.items()}
    if isinstance(value, list):
        return [_safe(v) for v in value]
    if isinstance(value, str):
        # Preserve logical relative paths and URLs. Paths inside settings are
        # informational; private raw settings remain in the canonical archive.
        if value.startswith("/") or re.match(r"^[A-Za-z]:[\\/]", value):
            return "private:" + hashlib.sha256(value.encode()).hexdigest()[:16]
        if re.match(r"^[a-z-]+:/[^/]", value):
            return (
                value.split(":", 1)[0]
                + ":private:"
                + hashlib.sha256(value.encode()).hexdigest()[:16]
            )
        return re.sub(r"(?<==)/[^\s]+", "<absolute-path>", value)
    return value


def public_context(metadata: dict) -> dict:
    result = {k: metadata[k] for k in META_KEYS if k in metadata}
    if "environment" in result:
        result["environment"] = {
            k: v for k, v in result["environment"].items() if k in ENV_KEYS
        }
    if "source" in result:
        result["source"] = {
            k: v for k, v in result["source"].items() if k in SOURCE_KEYS
        }
    if "flags" in result:
        result["flags"] = {
            k: result["flags"][k]
            for k in ("optimization", "debug")
            if k in result["flags"]
        }
    return _safe(result)


def split_document(document: dict) -> tuple[dict, dict]:
    metadata = document["metadata"]
    identity = metadata.setdefault("measurement_id", new_id())
    values = document["metrics"]
    context = public_context(metadata)
    context["analysis_profile"] = values.get("profile")
    context["analysis_build_system"] = values.get("build_system")
    details = dict(
        format_version=1,
        detail_version=1,
        run_id=identity,
        revision=(
            (context.get("source") or {}).get("sha")
            or (context.get("source") or {}).get("revision")
        ),
        data={
            k: _safe(
                values.get(
                    k, [] if k in ("targets", "extensions", "native_targets") else None
                )
            )
            for k in DETAIL_KEYS
        },
    )
    validate_document("comparison-details", details)

    def ns(key):
        value = values.get(key)
        return round(value * 1e9) if value is not None else None

    summary = Summary(
        identity,
        executor_elapsed_ns=ns("duration"),
        end_to_end_ns=values.get("end_to_end_ns"),
        compiler_cpu_ns=ns("cpu_s"),
        peak_process_rss_bytes=values.get("peak_process_rss_bytes"),
        wheel_bytes=values.get("wheel_size_bytes"),
        installed_bytes=values.get("installed_size_bytes"),
        action_count=len(values.get("targets", [])),
        measured_actions=values.get("measured_targets", 0),
        context=context,
        details_sha256=hashlib.sha256(canonical(details)).hexdigest(),
    )
    targets = values.get("targets", [])
    if targets and all(t.get("duration") is not None for t in targets):
        summary.action_work_ns = sum(round(t["duration"] * 1e9) for t in targets)
    data = asdict(summary)
    validate_document("summary", data)
    return data, details


def write_public(directory: Path, document: dict) -> None:
    summary, details = split_document(document)
    directory.mkdir(parents=True, exist_ok=True)
    (directory / FILES[1]).write_bytes(canonical(details))
    # Summary is the commit point for this pair; readers reject mismatched data.
    (directory / FILES[0]).write_bytes(canonical(summary))


def join_documents(summary: dict, details: dict) -> dict:
    validate_document("summary", summary)
    validate_document("comparison-details", details)
    metadata = dict(summary["context"])
    if (
        summary["run_id"] != details["run_id"]
        or metadata.get("measurement_id") != summary["run_id"]
        or (
            (metadata.get("source") or {}).get("sha")
            or (metadata.get("source") or {}).get("revision")
        )
        != details["revision"]
        or hashlib.sha256(canonical(details)).hexdigest() != summary["details_sha256"]
    ):
        raise ValueError("Public summary/detail identity, revision or digest mismatch")

    def seconds(key):
        value = summary[key]
        return value / 1e9 if value is not None else None

    values: dict = dict(
        details["data"],
        duration=seconds("executor_elapsed_ns"),
        end_to_end_ns=summary["end_to_end_ns"],
        cpu_s=seconds("compiler_cpu_ns"),
        measured_targets=summary["measured_actions"],
        peak_process_rss_bytes=summary["peak_process_rss_bytes"],
        wheel_size_bytes=summary["wheel_bytes"],
        installed_size_bytes=summary["installed_bytes"],
        profile=metadata.pop("analysis_profile", None),
        build_system=metadata.pop("analysis_build_system", None),
    )
    if len(values["targets"]) != summary["action_count"]:
        raise ValueError("Comparison action count mismatch")
    return dict(schema_version=1, metadata=metadata, metrics=values)


def read_public(directory: Path) -> dict:
    return join_documents(
        *(json.loads((directory / name).read_text()) for name in FILES)
    )


def copy_public(source: Path, destination: Path) -> None:
    destination.mkdir(parents=True, exist_ok=True)
    for name in FILES:
        shutil.copy2(source / name, destination / name)


def check_manifest(directory: Path, manifest: dict) -> bool:
    """Retained HTML alone is display-only; malformed new pairs are rejected."""
    present = [(directory / name).is_file() for name in FILES]
    if not any(present):
        return False
    if not all(present):
        raise ValueError("Incomplete public comparison pair")
    actual = read_public(directory)["metadata"]
    expected = public_context(manifest)
    for key in (
        "measurement_id",
        "kind",
        "repository",
        "package",
        "project",
        "channel",
        "version",
        "run_id",
        "run_attempt",
        "source",
    ):
        if key in expected and actual.get(key) != expected[key]:
            raise ValueError(
                f"Comparison data does not match publication manifest: {key}"
            )
    return True
