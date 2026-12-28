"""The live observation boundary. Only this collector probes original files.

The Ninja adapter payload contains parsed facts, never executable instructions.
Optional inspection failures remain missing evidence. Analysis consumes these
facts identically for live builds and relocated archives.
"""

from __future__ import annotations

from dataclasses import asdict
import json
from typing import TYPE_CHECKING

from .. import __version__
from ..compiler_dependencies import load_dependencies
from ..diagnostics import collect_binary_hashes
from ..python_artifacts import python_exports
from . import BuildRun, Completeness
from .actions import collect_actions
from .artifacts import collect_artifacts

if TYPE_CHECKING:
    from ..pipeline import BuildSnapshot


def collect_run(snapshot: BuildSnapshot) -> BuildRun:
    from ..storage import decode_run

    root = snapshot.inputs.build_dir
    # Producers place the attempt identity alongside their build evidence. A raw
    # import has no historical attempt ID: assign one once, then retain it on save.
    candidates = [root / "run-context.json", root.parent / "run-context.json"]
    context = next((p for p in candidates if p.is_file()), None)
    run = snapshot.inputs.context or (
        decode_run(json.loads(context.read_text())) if context else BuildRun()
    )
    run.provenance.tool_version = __version__
    metadata = snapshot.metadata
    run.source.version = run.source.version or metadata.project_version
    run.configuration.build_system = metadata.build_system
    run.configuration.executor = "ninja"
    run.configuration.profile = snapshot.inputs.profile
    run.configuration.jobs = snapshot.inputs.ninja_jobs or (snapshot.timing or {}).get(
        "ninja_jobs"
    )
    if snapshot.ninja is not None:
        load_dependencies(root, snapshot.ninja)
    run.actions, run.resources, run.dependencies = collect_actions(
        snapshot.executions, snapshot.timing, snapshot.ninja
    )
    run.targets = metadata.targets
    run.artifacts = collect_artifacts(metadata, run.actions, snapshot.inputs.wheel)
    exports = metadata.packaging.setdefault("python_exports", {})
    for artifact in run.artifacts:
        if artifact.root == "build" and artifact.path.endswith((".so", ".pyd")):
            if artifact.path not in exports:
                exports[artifact.path] = (
                    python_exports(metadata.paths.local_file(artifact.path))
                    if artifact.file_bytes is not None
                    else []
                )
    compile_commands = None
    notes = []
    try:
        compile_commands = json.loads((root / "compile_commands.json").read_text())
        if not isinstance(compile_commands, list):
            raise ValueError("compile_commands must be an array")
    except (OSError, ValueError) as exc:
        compile_commands = None
        notes.append(f"Compilation database unavailable: {type(exc).__name__}")
    meta = asdict(metadata)
    del meta["targets"]
    run.extensions["build-anatomy/1"] = dict(
        producer=__version__,
        data=dict(
            metadata=meta,
            compile_commands=compile_commands,
            compilation_root=str((root / "build.ninja").resolve().parent),
            wheel_binary_hashes=collect_binary_hashes(snapshot.inputs.wheel),
            settings=snapshot.inputs.settings,
            notes=notes,
        ),
    )
    if snapshot.ninja is not None:
        run.extensions["ninja/1"] = dict(
            producer=__version__, data=asdict(snapshot.ninja)
        )
    reasons = []
    if snapshot.executions is None or snapshot.executions.empty:
        reasons.append("timing-unavailable")
    if snapshot.ninja is None:
        reasons.append("graph-unavailable")
    if not metadata.targets_available:
        reasons.append("configured-targets-unavailable")
    if not run.resources:
        reasons.append("resources-unavailable")
    elif any(r.association != "accepted" for r in run.resources):
        reasons.append("resources-partial")
    run.completeness = Completeness("partial" if reasons else "complete", reasons)
    return run
