"""Reusable source-file → build-command impact, independent of report rendering.

This is recorded build influence, not proof of runtime/test coverage. Keep the
source roots and graph from each revision: deletions and renamed generators need
both sides. Timing changes alone are never evidence that a PR affected a target.
"""

from __future__ import annotations

from collections import defaultdict, deque
from functools import cache
from pathlib import Path
import posixpath

from .compiler_dependencies import dependency_coverage
from .header_exposure import HeaderPaths


def parse_changed_files(raw: bytes) -> list[dict]:
    """Parse git diff --name-status -z, preserving spaces, newlines and renames."""
    tokens = raw.decode("utf-8", errors="surrogateescape").split("\0")
    if tokens and tokens[-1] == "":
        tokens.pop()
    result = []
    i = 0
    while i < len(tokens):
        status = tokens[i]
        count = 2 if status.startswith(("R", "C")) else 1
        if not status or i + count >= len(tokens):
            raise ValueError("Incomplete git name-status diff")
        names = tokens[i + 1 : i + count + 1]
        if count == 2:
            old, new = names
        else:
            old = None if status == "A" else names[0]
            new = None if status == "D" else names[0]
        result.append(dict(status=status, old_path=old, new_path=new))
        i += count + 1
    return result


def build_impact_index(
    build_dir: Path, build, extensions: list[dict], metadata=None
) -> dict:
    """Archive compact reverse-dependency inputs for arbitrary future diffs.

    System include lists are irrelevant to a repository diff and omitted. File
    keys are repository-relative; output keys are build-relative. Multi-output
    rules remain one command. Order-only/validation edges don't invalidate a
    consumer and aren't content-influence edges. Available dyndeps and valid
    compiler-discovered inputs are included.
    """
    from .buildsystems import read_metadata

    metadata = metadata or read_metadata(build_dir)
    paths = HeaderPaths(build_dir, metadata)
    captured = build.compiler_deps or {}
    discovered = {paths.absolute(p): v for p, v in captured.get("inputs", {}).items()}
    statements = build.build_statements
    # A Meson regeneration edge connects every build definition to build.ninja.
    # Treat configuration separately, rather than making every edit affect all.
    active = [
        s
        for s in statements
        if s.rule != "REGENERATE_BUILD" and "build.ninja" not in s.outputs
    ]
    owners = defaultdict(set)
    for i, stmt in enumerate(active):
        for output in stmt.outputs:
            owners[paths.absolute(output)].add(i)

    @cache
    def source(path):
        prefix = (paths.source or "").rstrip("/") + "/"
        if (
            paths.source
            and path.startswith(prefix)
            and not path.startswith(paths.build.rstrip("/") + "/")
        ):
            key = paths.describe(path)["key"]
            return key.removeprefix("source:") if key.startswith("source:") else None
        return None

    def output(path):
        absolute = paths.absolute(path)
        prefix = paths.build.rstrip("/") + "/"
        return absolute[len(prefix) :] if absolute.startswith(prefix) else absolute

    inputs = defaultdict(set)
    commands = []
    for i, stmt in enumerate(active):
        deps = set()
        all_inputs = (
            stmt.inputs
            + stmt.implicit_deps
            + [p for o in stmt.outputs for p in discovered.get(paths.absolute(o), [])]
        )
        for name in all_inputs:
            absolute = paths.absolute(name)
            if absolute in owners:
                deps.update(owners[absolute] - {i})
            elif (relative := source(absolute)) is not None:
                inputs[relative].add(i)
        commands.append(
            dict(
                outputs=[output(p) for p in stmt.outputs],
                dependencies=sorted(deps),
                rule=stmt.rule,
            )
        )
    definitions = defaultdict(set)
    notes = []
    if metadata.targets_available:
        for target in metadata.targets:
            defined = source(paths.absolute(target.defined_in or ""))
            if defined:
                for name in target.outputs:
                    definitions[defined].update(owners.get(paths.absolute(name), set()))
    else:
        notes.append(
            "Build target definitions unavailable; build-configuration changes cannot be scoped."
        )
    coverage = dependency_coverage(build, set(range(len(statements))))
    notes.extend(coverage["notes"])
    if not paths.source:
        notes.append(
            "Source root unavailable; repository-relative inputs could not be identified."
        )
    if build.missing_dyndeps:
        notes.append("Dynamic dependency files are missing.")
    if any(len(ids) > 1 for ids in owners.values()):
        notes.append(
            "Multiple commands own the same normalized output; selection is conservative."
        )
    untracked = sum(
        any(Path(o).suffix in {".o", ".obj"} for o in s.outputs)
        and not (s.deps or s.depfile)
        for s in active
        if s.rule != "phony"
    )
    if untracked:
        notes.append(
            f"{untracked} native commands have no compiler dependency tracking."
        )
    return dict(
        schema_version=1,
        source_root_known=bool(paths.source),
        commands=commands,
        source_inputs={k: sorted(v) for k, v in sorted(inputs.items())},
        definitions={k: sorted(v) for k, v in sorted(definitions.items())},
        extensions=[e["path"] for e in extensions],
        native_targets=[
            dict(id=t.id, outputs=t.outputs, name=t.name) for t in metadata.targets
        ],
        notes=notes,
        coverage=coverage,
        status="partial" if notes else "complete",
    )


def _configuration(path: str) -> bool:
    return posixpath.basename(path) in {
        "meson.build",
        "meson.options",
        "meson_options.txt",
        "CMakeLists.txt",
        "pyproject.toml",
        ".gitmodules",
    } or path.endswith((".cmake", ".wrap"))


def select_affected(index: dict | None, changes: list[dict], side: str) -> dict:
    """Return outputs with their changed-file evidence; retain unmapped changes.

    Scoped Meson changes are candidates, not a Meson-language semantic analysis.
    Unscoped configuration changes conservatively select the entire graph.
    These qualifications must travel with the data, including future test users.
    """
    if (
        not index
        or index.get("schema_version") != 1
        or not index.get("source_root_known")
    ):
        return dict(
            status="unavailable",
            outputs={},
            files=[],
            notes=["Build impact index unavailable for this revision."],
        )
    commands = index["commands"]
    consumers = defaultdict(set)
    for i, command in enumerate(commands):
        for parent in command["dependencies"]:
            consumers[parent].add(i)
    evidence = defaultdict(lambda: {"inputs": set(), "configuration": set()})
    files = []
    notes = list(index["notes"])
    for change in changes:
        path = change.get("old_path" if side == "base" else "new_path")
        if path is None:
            continue
        seeds = set(index["source_inputs"].get(path, []))
        # Gitlink/submodule updates name a directory, while the recorded inputs
        # name files inside it. Include that subtree without basename matching.
        for source_path, nodes in index["source_inputs"].items():
            if source_path.startswith(path.rstrip("/") + "/"):
                seeds.update(nodes)
        reason = "inputs"
        if _configuration(path):
            reason = "configuration"
            scoped = set(index["definitions"].get(path, []))
            if scoped:
                # A target definition can change flags for its own sources or
                # libraries. Include prerequisites, then their consumers too.
                todo = list(scoped)
                while todo:
                    node = todo.pop()
                    if node in seeds:
                        continue
                    seeds.add(node)
                    todo.extend(commands[node]["dependencies"])
                notes.append(
                    f"{path}: possible effects scoped by Meson target definitions; variables may also affect targets outside that scope."
                )
            else:
                seeds.update(range(len(commands)))
                notes.append(
                    f"{path}: unscoped build configuration; all commands are possible effects."
                )
        visited = set(seeds)
        todo = deque(seeds)
        while todo:
            node = todo.popleft()
            evidence[node][reason].add(path)
            for dependent in consumers[node] - visited:
                visited.add(dependent)
                todo.append(dependent)
        files.append(
            dict(
                path=path,
                status=change["status"],
                reason=reason,
                commands=sum(commands[n]["rule"] != "phony" for n in visited),
            )
        )
    outputs = {}
    for node, reasons in evidence.items():
        if commands[node]["rule"] != "phony":
            for output in commands[node]["outputs"]:
                outputs[output] = {k: sorted(v) for k, v in reasons.items()}
    return dict(
        status="partial" if notes else "complete",
        outputs=outputs,
        files=files,
        notes=list(dict.fromkeys(notes)),
    )


def comparison_impact(metadata: dict, base: dict, head: dict) -> dict:
    diff = metadata.get("changed_files")
    if diff is None:
        return dict(
            status="unavailable",
            notes=["The PR file diff was not captured by this older report."],
            sides={},
        )
    sides = {
        "base": select_affected(base.get("impact_index"), diff, "base"),
        "head": select_affected(head.get("impact_index"), diff, "head"),
    }
    notes = [
        f"{side}: {note}" for side, result in sides.items() for note in result["notes"]
    ]
    status = (
        "unavailable"
        if any(r["status"] == "unavailable" for r in sides.values())
        else "partial"
        if notes
        else "complete"
    )
    return dict(status=status, notes=notes, sides=sides)
