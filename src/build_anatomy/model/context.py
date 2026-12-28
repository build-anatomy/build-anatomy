"""Translate producer metadata once; unknown context stays unknown."""

from __future__ import annotations

from ..storage import encode_run
import json
from datetime import datetime, timezone
from pathlib import Path
import platform
from typing import Any

from . import BuildRun, Configuration, Environment, Machine, Provenance, Source, new_id
from .. import __version__


def verified_release(flags: dict) -> dict:
    """The public baseline needs verification, not private per-file flags."""
    return {k: flags[k] for k in ("optimization", "debug") if k in flags}


def from_metadata(metadata: dict[str, Any]) -> BuildRun:
    origin = metadata.get("source") or {}
    env = metadata.get("environment") or {}
    config = metadata.get("profile")
    system = env.get("build_system") or (
        "meson"
        if config in {"meson", "meson-python"}
        else "cmake"
        if config in {"cmake", "scikit-build-core"}
        else None
    )
    model = env.get("cpu_model") or []
    if isinstance(model, str):
        model = [model]
    build = Machine(
        os=env.get("system"),
        architecture=env.get("architecture"),
        cpu_model=model,
        available_cpus=env.get("cpu_count"),
        memory_bytes=env.get("memory_bytes"),
    )
    # Do not silently equate the build and output machine for a cross build.
    output = metadata.get("output_machine") or {}
    measured_at = metadata.get("measured_at")
    if measured_at is None and isinstance(metadata.get("started_ns"), int):
        measured_at = datetime.fromtimestamp(
            metadata["started_ns"] / 1e9, timezone.utc
        ).isoformat()
    run = BuildRun(
        id=metadata.setdefault("measurement_id", new_id()),
        measured_at=measured_at,
        status=metadata.get("status", "unknown")
        if metadata.get("status") in {"running", "success", "failed", "cancelled"}
        else "unknown",
        source=Source(
            repository=metadata.get("repository"),
            revision=origin.get("sha") or origin.get("revision"),
            dirty=origin.get("dirty"),
            tag=origin.get("tag"),
            version=origin.get("version") or metadata.get("version"),
            url=origin.get("url"),
            sha256=origin.get("sha256"),
            branch=origin.get("branch"),
            committed_at=origin.get("committed_at"),
            released_at=origin.get("released_at"),
        ),
        environment=Environment(
            analyzer=Machine(os=platform.system(), architecture=platform.machine()),
            build=build,
            output=Machine(
                os=output.get("system"), architecture=output.get("cpu_family")
            ),
            toolchains=env.get("compilers") or {},
            python_abi=env.get("python_abi"),
            dependencies=metadata.get("dependencies") or [],
        ),
        configuration=Configuration(
            build_system=system,
            executor="ninja",
            packaging_backend=metadata.get("backend"),
            profile=config or "auto",
            requested={
                "setup_args": env.get("setup_args")
                or metadata.get("setup_options")
                or []
            },
            verified=verified_release(metadata.get("flags") or {}),
            jobs=metadata.get("ninja_jobs"),
            cache="unknown",
        ),
        provenance=Provenance(
            method="managed-build",
            tool_version=__version__,
            ci={
                k: metadata[k]
                for k in ("run_id", "run_attempt")
                if metadata.get(k) not in (None, "0", 0)
            },
        ),
    )
    return run


def write_context(metadata: dict[str, Any], output: Path) -> BuildRun:
    run = from_metadata(metadata)
    (output / "run-context.json").write_text(
        json.dumps(encode_run(run, validate=False), indent=2) + "\n"
    )
    return run
