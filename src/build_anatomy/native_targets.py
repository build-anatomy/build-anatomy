"""Attribute measured command work without confusing it with elapsed time.

Logical targets describe ownership; Ninja describes prerequisites. Inclusive
sets overlap between consumers, so their totals must never be added together.
Only executions present in the selected log contribute measured work.
"""

from __future__ import annotations

from collections import defaultdict
from dataclasses import asdict
import hashlib

from .build_metadata import BuildMetadata


def analyze_targets(
    metadata: BuildMetadata,
    build,
    measurements: list[dict],
    *,
    outputs: dict | None = None,
) -> dict:
    paths = metadata.paths
    statements = build.build_statements if build is not None else []
    producers = defaultdict(set)
    owners = defaultdict(set)
    for i, stmt in enumerate(statements):
        for output in stmt.outputs:
            producers[paths.output(output)].add(i)
    for target in metadata.targets:
        for output in target.outputs:
            owners[paths.output(output)].add(target.id)
    measured = defaultdict(set)
    for i, command in enumerate(measurements):
        for output in command.get("outputs", [command["name"]]):
            measured[paths.output(output)].add(i)
    edges = []
    executed = []
    for stmt in statements:
        # Ordering prerequisites count toward inclusive build work, just as in
        # the historical extension totals. They are NOT invalidation edges.
        inputs = (
            stmt.inputs
            + stmt.implicit_deps
            + stmt.order_only_deps
            + stmt.discovered_deps
        )
        edges.append({p for name in inputs for p in producers[paths.output(name)]})
        executed.append(
            set()
            if stmt.rule == "phony"
            else {m for name in stmt.outputs for m in measured[paths.output(name)]}
        )
    output_consumers = defaultdict(set)
    candidates = defaultdict(set)
    inclusive = {}
    target_deps = defaultdict(set)
    ambiguous_outputs = [key for key, ids in producers.items() if len(ids) > 1]
    for target in metadata.targets:
        roots = {p for name in target.outputs for p in producers[paths.output(name)]}
        seen = set()
        pending = list(roots)
        while pending:
            node = pending.pop()
            if node in seen:
                continue
            seen.add(node)
            pending.extend(edges[node] - seen)
        inclusive[target.id] = {m for node in seen for m in executed[node]}
        for node in seen:
            for output in statements[node].outputs:
                output_consumers[paths.output(output)].add(target.id)
        # Ownership is a separate traversal: shared libraries and custom targets
        # retain their own commands rather than becoming consumer direct work.
        seen = set()
        pending = list(roots)
        while pending:
            node = pending.pop()
            if node in seen:
                continue
            seen.add(node)
            boundary = {
                t for o in statements[node].outputs for t in owners[paths.output(o)]
            }
            other = boundary - {target.id}
            if other:
                target_deps[target.id].update(other)
                continue
            for m in executed[node]:
                candidates[m].add(target.id)
            pending.extend(edges[node] - seen)
    # A consumer can mention a second output of a prerequisite command directly
    # (objects extracted from a static library are another example). Prefer the
    # prerequisite target's ownership over its downstream consumers, while two
    # unrelated consumers still leave ownership ambiguous.
    ancestors = {}
    for target in metadata.targets:
        seen = set()
        pending = list(target_deps[target.id])
        while pending:
            parent = pending.pop()
            if parent in seen:
                continue
            seen.add(parent)
            pending.extend(target_deps[parent] - seen)
        ancestors[target.id] = seen
    for command, ids in list(candidates.items()):
        candidates[command] = {t for t in ids if not (ancestors[t] & (ids - {t}))}
    direct = defaultdict(set)
    for command, ids in candidates.items():
        if len(ids) == 1:
            direct[next(iter(ids))].add(command)

    def totals(ids):
        rows = [measurements[i] for i in sorted(ids)]
        cpu = [r["cpu_s"] for r in rows if r.get("cpu_s") is not None]
        rss = [
            r["peak_process_rss_bytes"]
            for r in rows
            if r.get("peak_process_rss_bytes") is not None
        ]
        # Ninja durations have millisecond resolution. Sum integers to preserve
        # the historical totals rather than accumulating float rounding noise.
        return dict(
            duration_s=sum(round(r["duration"] * 1000) for r in rows) / 1000,
            commands=len(rows),
            cpu_s=sum(cpu) if cpu else None,
            cpu_measured=len(cpu),
            peak_process_rss_bytes=max(rss, default=None),
            rss_measured=len(rss),
        )

    consumers = defaultdict(set)
    for target, dependencies in target_deps.items():
        for dependency in dependencies:
            consumers[dependency].add(target)
    targets = []
    for target in metadata.targets:
        sizes = {}
        unique_files = {}
        for output in target.outputs:
            if outputs is not None:
                observation = outputs.get(paths.output(output), {})
                size = observation.get("size_bytes")
                if size is not None:
                    sizes[output] = size
                    unique_files[observation["file_id"]] = size
                continue
            try:
                file = paths.local_file(output)
                stat = file.stat()
                if file.is_file():
                    sizes[output] = stat.st_size
                    unique_files[(stat.st_dev, stat.st_ino)] = stat.st_size
            except OSError:
                pass
        # Names may repeat. The hash retains exact output identity and prevents
        # distinct targets collapsing onto one detail page after sanitization.
        key = repr((target.kind, sorted(target.outputs)))
        slug = hashlib.sha256((target.id + key).encode()).hexdigest()[:16]
        targets.append(
            dict(
                **asdict(target),
                filename="targets/" + slug,
                direct=totals(direct[target.id]),
                inclusive=totals(inclusive[target.id]),
                direct_commands=sorted(direct[target.id]),
                inclusive_commands=sorted(inclusive[target.id]),
                prerequisites=sorted(target_deps[target.id]),
                consumers=sorted(consumers[target.id]),
                output_sizes=sizes,
                size_bytes=sum(unique_files.values()) if unique_files else None,
            )
        )
    targets.sort(key=lambda t: (-t["inclusive"]["duration_s"], t["outputs"], t["id"]))
    assigned = set().union(*direct.values()) if direct else set()
    return dict(
        schema_version=1,
        targets=targets,
        output_consumers={o: sorted(ids) for o, ids in output_consumers.items()},
        unassigned=totals(set(range(len(measurements))) - assigned),
        ambiguous_commands=[
            dict(outputs=measurements[m].get("outputs", []), targets=sorted(ids))
            for m, ids in candidates.items()
            if len(ids) > 1
        ],
        notes=metadata.notes
        + (
            [
                "Multiple Ninja producers have the same normalized output; attribution is ambiguous."
            ]
            if ambiguous_outputs
            else []
        ),
    )
