"""Atomic, private portable archives with bounded offline validation.

Inventories are published last by renaming a staging directory. Readers never
execute recorded commands, resolve remote schemas, or follow archive symlinks.
Derived summaries are checked against observations, not trusted as measurements.
"""

from __future__ import annotations

from dataclasses import asdict
import gzip
import hashlib
import json
from pathlib import Path
import shutil
import tempfile
from typing import Iterator

from . import encode_run, decode_run, validate_document
from ..model import BuildRun, Summary, Action, ResourceObservation, Dependency
from ..model.actions import action_totals
from ..model.artifacts import Artifact, Target

COLLECTIONS = {
    "actions": ("action", Action),
    "resources": ("resource", ResourceObservation),
    "dependencies": ("dependency", Dependency),
    "targets": ("target", Target),
    "artifacts": ("artifact", Artifact),
}
MAX_LINE = 64 * 1024 * 1024
MAX_TOTAL = 512 * 1024 * 1024


def canonical(value) -> bytes:
    return (
        json.dumps(
            value, sort_keys=True, separators=(",", ":"), allow_nan=False
        ).encode()
        + b"\n"
    )


def observation_digest(run: BuildRun) -> str:
    data = encode_run(run)
    # The canonical observation fingerprint is independent of compression and
    # derived files. It also works before the first archive is written.
    data["inventory"] = {}
    digest = hashlib.sha256(canonical(data))
    for name in COLLECTIONS:
        digest.update(name.encode())
        for record in getattr(run, name):
            document = asdict(record)
            if name == "artifacts":
                # Versioned per-artifact analyses can be recomputed without
                # manufacturing a new measurement of the build itself.
                document["extensions"] = {}
            digest.update(canonical(document))
    return digest.hexdigest()


def summarize(run: BuildRun) -> Summary:
    totals = action_totals(run.actions, run.resources)
    wheels = [a for a in run.artifacts if a.kind == "wheel"]
    members = [a for a in run.artifacts if a.stage == "wheel-member"]
    return Summary(
        run.id,
        observation_digest=observation_digest(run),
        end_to_end_ns=run.extensions.get("build-anatomy.capture/1", {})
        .get("data", {})
        .get("end_to_end_ns"),
        **totals,
        wheel_bytes=sum(a.file_bytes for a in wheels if a.file_bytes is not None)
        if wheels
        else None,
        installed_bytes=sum(a.file_bytes for a in members if a.file_bytes is not None)
        if wheels
        else None,
    )


def _digest(path: Path) -> str:
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def save(run: BuildRun, destination: Path) -> Path:
    """Publish a new archive; never overwrite another measurement."""
    destination = Path(destination)
    if destination.exists():
        raise ValueError(f"Archive already exists: {destination}")
    destination.parent.mkdir(parents=True, exist_ok=True)
    staging = Path(tempfile.mkdtemp(prefix=".run-", dir=destination.parent))
    old_inventory = run.inventory
    run.inventory = {}
    try:
        for name, (schema, _) in COLLECTIONS.items():
            _write_collection(
                staging, run, name, schema, (asdict(r) for r in getattr(run, name))
            )
        _write_collection(
            staging,
            run,
            "extensions",
            "extension",
            (dict(name=k, **v) for k, v in sorted(run.extensions.items())),
        )
        summary = asdict(summarize(run))
        validate_document("summary", summary)
        (staging / "summary.json").write_bytes(canonical(summary))
        run.inventory["summary"] = dict(
            path="summary.json",
            schema="summary",
            encoding="json",
            count=1,
            sha256=_digest(staging / "summary.json"),
        )
        document = encode_run(run)
        document["extensions"] = {}
        (staging / "run.json").write_bytes(canonical(document))
        # Same checks used by untrusted readers apply before publication.
        load(staging)
        staging.rename(destination)
    except BaseException:
        run.inventory = old_inventory
        shutil.rmtree(staging, ignore_errors=True)
        raise
    return destination


def _write_collection(root, run, name, schema, records):
    path = root / (name + ".jsonl.gz")
    count = 0
    with (
        path.open("wb") as raw,
        gzip.GzipFile(fileobj=raw, mode="wb", filename="", mtime=0) as stream,
    ):
        for record in records:
            validate_document(schema, record)
            stream.write(canonical(record))
            count += 1
    run.inventory[name] = dict(
        path=path.name,
        schema=schema,
        encoding="jsonl+gzip",
        count=count,
        sha256=_digest(path),
    )


def _safe_file(root: Path, name: str) -> Path:
    # All inventory files are flat and owned by this format. Optional evidence
    # and analyses are deliberately not traversed by core validation/replay.
    if not name or Path(name).name != name or "\\" in name or name in {".", ".."}:
        raise ValueError(f"Unsafe archive path: {name!r}")
    path = root / name
    if path.is_symlink() or not path.is_file():
        raise ValueError(f"Missing or unsafe archive file: {name}")
    if path.stat().st_size > MAX_TOTAL:
        raise ValueError(f"Archive file exceeds size limit: {name}")
    return path


def _read_json(path: Path) -> dict:
    try:
        value = json.loads(
            path.read_bytes(),
            parse_constant=lambda v: (_ for _ in ()).throw(
                ValueError(f"Nonfinite number {v}")
            ),
        )
        if not isinstance(value, dict):
            raise ValueError("expected an object")
        return value
    except ValueError as exc:
        raise ValueError(f"{path.name}: {exc}") from exc


def _records(path: Path, schema: str) -> Iterator[dict]:
    total = 0
    line = 0
    try:
        with gzip.open(path, "rb") as stream:
            while raw := stream.readline(MAX_LINE + 1):
                line += 1
                total += len(raw)
                if len(raw) > MAX_LINE or total > MAX_TOTAL:
                    raise ValueError("decompression limit exceeded")
                if not raw.endswith(b"\n"):
                    raise ValueError("truncated JSON line")
                value = json.loads(raw)
                # canonical() also rejects nonfinite numbers inside extensions.
                canonical(value)
                validate_document(schema, value)
                yield value
    except (ValueError, OSError, EOFError) as exc:
        raise ValueError(f"{path.name}: line {line}: {exc}") from exc


def load(root: Path) -> BuildRun:
    """Validate schemas, digests and references without the build or evidence."""
    root = Path(root)
    run = decode_run(_read_json(_safe_file(root, "run.json")))
    expected = set(COLLECTIONS) | {"extensions", "summary"}
    if run.inventory.keys() != expected:
        raise ValueError(
            "run.json: inventory must contain all core collections and summary"
        )
    for name, entry in run.inventory.items():
        suffix = ".json" if name == "summary" else ".jsonl.gz"
        schema = (
            COLLECTIONS[name][0]
            if name in COLLECTIONS
            else name.removesuffix("s")
            if name == "extensions"
            else name
        )
        if (
            entry["path"] != name + suffix
            or entry["schema"] != schema
            or entry["encoding"] != ("json" if name == "summary" else "jsonl+gzip")
        ):
            raise ValueError(f"run.json: invalid inventory contract for {name}")
        path = _safe_file(root, entry["path"])
        if _digest(path) != entry["sha256"]:
            raise ValueError(f"{path.name}: checksum mismatch")
        if name == "summary":
            continue
        records = list(_records(path, schema))
        if len(records) != entry["count"]:
            raise ValueError(f"{path.name}: record count mismatch")
        if name == "extensions":
            if len({r["name"] for r in records}) != len(records):
                raise ValueError("extensions: duplicate name")
            run.extensions = {
                r["name"]: {k: r[k] for k in ("producer", "data")} for r in records
            }
        else:
            constructor = COLLECTIONS[name][1]
            setattr(run, name, [constructor(**r) for r in records])
    _validate_relationships(run)
    summary = _read_json(root / "summary.json")
    validate_document("summary", summary)
    if run.inventory["summary"]["count"] != 1 or summary != asdict(summarize(run)):
        raise ValueError(
            "summary.json: aggregates or run identity disagree with observations"
        )
    return run


def _validate_relationships(run: BuildRun) -> None:
    ids = {}
    for name in ("actions", "resources", "targets", "artifacts"):
        records = getattr(run, name)
        ids[name] = {r.id for r in records}
        if len(ids[name]) != len(records):
            raise ValueError(f"{name}: duplicate ID")
    actions = {a.id: a for a in run.actions}
    accepted = set()
    for resource in run.resources:
        if resource.association == "accepted":
            if resource.action_id not in actions or resource.action_id in accepted:
                raise ValueError(
                    "resources: invalid or duplicate accepted action reference"
                )
            accepted.add(resource.action_id)
            if resource.id not in actions[resource.action_id].resource_ids:
                raise ValueError("resources: association is not reciprocal")
        elif resource.action_id is not None:
            raise ValueError("resources: unmatched observation has an action")
    resource_map = {r.id: r for r in run.resources}
    for action in run.actions:
        if len(set(action.resource_ids)) != len(action.resource_ids):
            raise ValueError("actions: duplicate resource reference")
        for identity in action.resource_ids:
            resource = resource_map.get(identity)
            if (
                resource is None
                or resource.action_id != action.id
                or resource.association != "accepted"
            ):
                raise ValueError("actions: resource association is not reciprocal")
        if set(action.resource_ids) - ids["resources"]:
            raise ValueError("actions: unknown resource reference")
        if action.parent_id is not None and action.parent_id not in actions:
            raise ValueError("actions: unknown parent")
        if action.start_ns is not None and action.end_ns is not None:
            if (
                action.end_ns < action.start_ns
                or action.duration_ns != action.end_ns - action.start_ns
            ):
                raise ValueError("actions: invalid timing order/duration")
            if action.clock is None or action.resolution_ns is None:
                raise ValueError("actions: timed execution needs clock and resolution")
        seen = {action.id}
        parent = action.parent_id
        while parent is not None:
            if parent in seen:
                raise ValueError("actions: cyclic parent scopes")
            seen.add(parent)
            parent = actions[parent].parent_id
    nodes = {a.graph_node for a in run.actions if a.graph_node is not None}
    for edge in run.dependencies:
        if edge.consumer not in nodes or (
            not edge.producer.startswith("file:") and edge.producer not in nodes
        ):
            raise ValueError("dependencies: unknown graph node")
    for target in run.targets:
        if set(target.dependencies) - ids["targets"]:
            raise ValueError("targets: unknown configured target reference")
    for artifact in run.artifacts:
        if (
            set(artifact.producers) - ids["actions"]
            or set(artifact.targets) - ids["targets"]
        ):
            raise ValueError("artifacts: unknown producer or target")
        refs = set(artifact.derived_from) | {
            r for r in (artifact.container_id, artifact.alias_of) if r is not None
        }
        if refs - ids["artifacts"] or artifact.id in refs:
            raise ValueError("artifacts: invalid artifact reference")

    artifact_map = {a.id: a for a in run.artifacts}
    for artifact in run.artifacts:
        pending = list(artifact.derived_from) + [
            r for r in (artifact.container_id, artifact.alias_of) if r
        ]
        visited = set()
        while pending:
            identity = pending.pop()
            if identity == artifact.id:
                raise ValueError("artifacts: cyclic relationship")
            if identity in visited:
                continue
            visited.add(identity)
            parent = artifact_map[identity]
            pending.extend(parent.derived_from)
            pending.extend(r for r in (parent.container_id, parent.alias_of) if r)
        if (
            artifact.alias_of
            and artifact.file_bytes != artifact_map[artifact.alias_of].file_bytes
        ):
            raise ValueError("artifacts: aliases have inconsistent sizes")
