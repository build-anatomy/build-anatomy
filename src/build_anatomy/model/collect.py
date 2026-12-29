"""The live observation boundary. Only this collector probes original files.

The Ninja adapter payload contains parsed facts, never executable instructions.
Optional inspection failures remain missing evidence. Analysis consumes these
facts identically for live builds and relocated archives.
"""

from __future__ import annotations

from dataclasses import asdict
import json
import hashlib
from pathlib import Path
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
    if snapshot.inputs.resources is not None:
        candidates.append(snapshot.inputs.resources.parent / "run-context.json")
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
    run.configuration.jobs = (
        snapshot.inputs.ninja_jobs
        if snapshot.inputs.ninja_jobs is not None
        else (snapshot.timing or {}).get("ninja_jobs")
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
    from ..diagnostics import _arguments, _output, _configuration
    from ..build_metadata import absolute, relative

    variants = {}
    for entry in compile_commands or []:
        if not isinstance(entry, dict) or not isinstance(entry.get("file"), str):
            continue
        directory = entry.get("directory", metadata.paths.build)
        args = _arguments(entry)
        if args and any(arg.endswith("/_measure.py") for arg in args) and "--" in args:
            args = args[args.index("--") + 1 :]
        if args and Path(args[0]).name in {"ccache", "sccache"}:
            args = args[1:]
        output = entry.get("output") or _output(args)
        if not output or not args:
            continue
        flags = _configuration(
            args,
            absolute(entry["file"], directory),
            absolute(output, directory),
            directory,
        )
        if flags is None:
            continue
        # Replace recorded roots, never strip feature/ABI flags. Different SIMD
        # passes remain separate even when they compile the same source file.
        normalized = [
            arg.replace(metadata.paths.build, "${build}").replace(
                metadata.paths.source or "\0", "${source}"
            )
            for arg in flags
        ]
        normalized[0] = Path(normalized[0]).name
        variants.setdefault(
            metadata.paths.output(absolute(output, directory)), []
        ).append(
            (
                Path(args[0]).name,
                hashlib.sha256(json.dumps(normalized).encode()).hexdigest(),
            )
        )
    for action in run.actions:
        choices = {
            v
            for o in action.outputs
            for v in variants.get(metadata.paths.output(o), [])
        }
        if len(choices) == 1:
            action.tool, action.variant = choices.pop()
        logical = []
        for name in action.inputs:
            path = metadata.paths.absolute(name)
            if (value := relative(path, metadata.paths.build)) is not None:
                logical.append("build:" + value)
            elif (value := relative(path, metadata.paths.source)) is not None:
                logical.append("source:" + value)
            else:
                logical.append(path)
        action.inputs = logical
    meta = asdict(metadata)
    del meta["targets"]
    run.extensions["build-anatomy/1"] = dict(
        producer=__version__,
        data=dict(
            metadata=meta,
            compile_commands=compile_commands,
            compilation_root=str((root / "build.ninja").resolve().parent),
            wheel_binary_hashes=collect_binary_hashes(snapshot.inputs.wheel),
            # Analyzer budgets affect optional evidence, not the underlying
            # build observation identity. Replay never uses capture settings.
            settings={
                k: v for k, v in snapshot.inputs.settings.items() if k != "bloaty"
            },
            notes=notes,
        ),
    )
    if snapshot.ninja is not None:
        run.extensions["ninja/1"] = dict(
            producer=__version__, data=asdict(snapshot.ninja)
        )
    if snapshot.inputs.resources is not None:
        capture = json.loads((snapshot.inputs.resources / "capture.json").read_text())
        start, end = capture.get("started_ns"), capture.get("ended_ns")
        if isinstance(start, int) and isinstance(end, int) and end >= start:
            run.extensions["build-anatomy.capture/1"] = dict(
                producer=__version__,
                data=dict(
                    end_to_end_ns=end - start,
                    clock="realtime",
                    scope="captured-build-command",
                ),
            )
    for key, machine in (
        ("build", run.environment.build),
        ("host", run.environment.output),
    ):
        recorded = metadata.machines.get(key) or {}
        machine.os = machine.os or recorded.get("system")
        machine.architecture = machine.architecture or recorded.get("cpu_family")
    reasons = []
    if not snapshot.executions:
        reasons.append("timing-unavailable")
    if snapshot.ninja is None:
        reasons.append("graph-unavailable")
    if not metadata.targets_available:
        reasons.append("configured-targets-unavailable")
    if not run.resources:
        reasons.append("resources-unavailable")
    elif any(r.association != "accepted" for r in run.resources):
        reasons.append("resources-partial")
    if snapshot.ninja is not None:
        statuses = (snapshot.ninja.compiler_deps or {}).get("statuses", {})
        timed = {o for a in run.actions if a.duration_ns is not None for o in a.outputs}
        if any(
            s.deps and set(s.outputs) & timed and statuses.get(s.outputs[0]) != "VALID"
            for s in snapshot.ninja.build_statements
        ):
            reasons.append("compiler-dependencies-partial")
        if snapshot.ninja.missing_dyndeps:
            reasons.append("dynamic-dependencies-partial")
    run.completeness = Completeness("partial" if reasons else "complete", reasons)
    return run
