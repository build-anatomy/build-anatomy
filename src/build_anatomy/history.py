"""Experimental typed historical projection; Arrow is optional and imported lazily.

Canonical archives remain the source of truth. This bounded projection has no
arbitrary backend columns, command lines or inferred Arrow types.
"""

from __future__ import annotations

from dataclasses import asdict
from datetime import datetime, timezone
import gzip
from importlib import import_module
import hashlib
import json
from pathlib import Path
import time

from .storage.archive import load, observation_digest, summarize, canonical
from .comparisons import target_key, project_identity

PROJECTION_VERSION = 1


def schemas():
    pa = import_module("pyarrow")

    text, integer = pa.string(), pa.int64()
    metadata = {
        b"projection_version": b"1",
        b"source_format_version": b"1",
        b"duration_unit": b"nanoseconds",
        b"size_unit": b"bytes",
    }
    fields = {
        "runs": [
            ("run_id", text),
            ("repository", text),
            ("revision", text),
            ("measured_at", pa.timestamp("us", tz="UTC")),
            ("status", text),
            ("configuration_key", text),
            ("build_os", text),
            ("build_architecture", text),
            ("output_os", text),
            ("output_architecture", text),
            ("compiler", text),
            ("profile", text),
            ("jobs", integer),
            ("elapsed_ns", integer),
            ("compiler_cpu_ns", integer),
            ("peak_process_rss_bytes", integer),
            ("action_count", integer),
            ("measured_actions", integer),
            ("wheel_bytes", integer),
        ],
        "targets": [
            ("run_id", text),
            ("target_id", text),
            ("matching_key", text),
            ("kind", text),
            ("direct_work_ns", integer),
            ("inclusive_work_ns", integer),
            ("output_bytes", integer),
        ],
        "artifacts": [
            ("run_id", text),
            ("artifact_id", text),
            ("path", text),
            ("kind", text),
            ("stage", text),
            ("container_id", text),
            ("file_bytes", integer),
            ("compressed_bytes", integer),
        ],
    }
    return {
        name: pa.schema(columns, metadata=metadata) for name, columns in fields.items()
    }


def project(run) -> dict[str, list[dict]]:
    from .pipeline import from_run, derive

    summary = summarize(run)
    config = hashlib.sha256(canonical(asdict(run.configuration))).hexdigest()
    result = {
        "runs": [
            dict(
                run_id=run.id,
                repository=run.source.repository,
                revision=run.source.revision,
                measured_at=datetime.fromisoformat(
                    run.measured_at.replace("Z", "+00:00")
                ).astimezone(timezone.utc)
                if run.measured_at
                else None,
                status=run.status,
                configuration_key=config,
                build_os=run.environment.build.os,
                build_architecture=run.environment.build.architecture,
                output_os=run.environment.output.os,
                output_architecture=run.environment.output.architecture,
                compiler=json.dumps(run.environment.toolchains, sort_keys=True)
                if run.environment.toolchains
                else None,
                profile=run.configuration.profile,
                jobs=run.configuration.jobs,
                elapsed_ns=summary.executor_elapsed_ns,
                compiler_cpu_ns=summary.compiler_cpu_ns,
                peak_process_rss_bytes=summary.peak_process_rss_bytes,
                action_count=summary.action_count,
                measured_actions=summary.measured_actions,
                wheel_bytes=summary.wheel_bytes,
            )
        ],
        "targets": [],
        "artifacts": [],
    }
    native = {}
    if "build-anatomy/1" in run.extensions:
        analysis = derive(from_run(run))
        native = {
            t["id"]: t for t in (analysis.native_analysis or {}).get("targets", [])
        }
    for target in run.targets:
        observed = native.get(target.id, {})

        def work(scope):
            value = observed.get(scope, {})
            return round(value["duration_s"] * 1e9) if value.get("commands") else None

        result["targets"].append(
            dict(
                run_id=run.id,
                target_id=target.id,
                matching_key=json.dumps(target_key(target, project_identity(run))),
                kind=target.kind,
                direct_work_ns=work("direct"),
                inclusive_work_ns=work("inclusive"),
                output_bytes=observed.get("size_bytes"),
            )
        )
    for artifact in run.artifacts:
        result["artifacts"].append(
            dict(
                run_id=run.id,
                artifact_id=artifact.id,
                path=artifact.path,
                kind=artifact.kind,
                stage=artifact.stage,
                container_id=artifact.container_id,
                file_bytes=artifact.file_bytes,
                compressed_bytes=artifact.compressed_bytes,
            )
        )
    return result


def json_row(row):
    return {k: v.isoformat() if isinstance(v, datetime) else v for k, v in row.items()}


def export(archives: list[Path], destination: Path) -> dict:
    """Export validated runs once, rejecting conflicting imports of one attempt."""
    pa = import_module("pyarrow")
    pq = import_module("pyarrow.parquet")

    tables = {"runs": [], "targets": [], "artifacts": []}
    seen = {}
    for archive in archives:
        run = load(archive)
        fingerprint = observation_digest(run)
        if run.id in seen:
            if seen[run.id] != fingerprint:
                raise ValueError(f"Conflicting observations for run {run.id}")
            continue
        seen[run.id] = fingerprint
        for name, rows in project(run).items():
            tables[name].extend(rows)
    destination.mkdir(parents=True, exist_ok=False)
    evidence = dict(
        projection_version=PROJECTION_VERSION,
        runs=len(seen),
        compression=dict(parquet="zstd", jsonl="gzip level 6"),
        tables={},
    )
    for name, schema in schemas().items():
        rows = tables[name]
        table = pa.Table.from_pylist(rows, schema=schema)
        # Compare exactly these columns and rows, not a full canonical archive.
        start = time.perf_counter()
        pq.write_table(table, destination / (name + ".parquet"), compression="zstd")
        arrow_write = time.perf_counter() - start
        start = time.perf_counter()
        with (
            (destination / (name + ".jsonl.gz")).open("wb") as raw,
            gzip.GzipFile(
                fileobj=raw, mode="wb", filename="", mtime=0, compresslevel=6
            ) as stream,
        ):
            for row in rows:
                stream.write(canonical(json_row(row)))
        json_write = time.perf_counter() - start
        # Query two columns without loading any action records.
        selected = {
            "runs": ["run_id", "elapsed_ns"],
            "targets": ["matching_key", "direct_work_ns"],
            "artifacts": ["stage", "file_bytes"],
        }[name]
        start = time.perf_counter()
        selected_arrow = pq.read_table(
            destination / (name + ".parquet"), columns=selected
        ).to_pylist()
        arrow_read = time.perf_counter() - start
        start = time.perf_counter()
        with gzip.open(destination / (name + ".jsonl.gz"), "rt") as stream:
            selected_json = [
                {k: row[k] for k in selected} for row in map(json.loads, stream)
            ]
        json_read = time.perf_counter() - start
        if selected_arrow != selected_json:
            raise AssertionError("Projection query parity failed")
        actual = pq.read_table(destination / (name + ".parquet"))
        if [json_row(r) for r in actual.to_pylist()] != [json_row(r) for r in rows]:
            raise AssertionError("Projection full readback parity failed")
        evidence["tables"][name] = dict(
            rows=len(rows),
            columns=len(schema),
            parquet_bytes=(destination / (name + ".parquet")).stat().st_size,
            jsonl_gzip_bytes=(destination / (name + ".jsonl.gz")).stat().st_size,
            parquet_write_s=arrow_write,
            jsonl_write_s=json_write,
            parquet_selected_read_s=arrow_read,
            jsonl_selected_read_s=json_read,
        )
    (destination / "benchmark.json").write_bytes(canonical(evidence))
    return evidence
