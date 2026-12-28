"""Ninja adapter: preserve execution identities before any presentation sorting."""

from __future__ import annotations

from dataclasses import replace
from collections.abc import Iterable

from . import Action, ResourceObservation, Dependency


def action_indexes(
    actions: Iterable[Action],
) -> tuple[dict[str, Action], dict[str, set[str]]]:
    """Index top-level measured work without collapsing repeated output names."""
    by_id = {
        a.id: a for a in actions if a.duration_ns is not None and a.parent_id is None
    }
    by_output: dict[str, set[str]] = {}
    for action in by_id.values():
        for output in action.outputs:
            by_output.setdefault(output, set()).add(action.id)
    return by_id, by_output


def cumulative_work_ns(
    by_id: dict[str, Action], by_output: dict[str, set[str]], outputs: Iterable[str]
) -> int:
    # Union execution identities, not filenames: one command may emit many
    # outputs and an output may be written by more than one execution.
    ids = {i for output in outputs for i in by_output.get(output, ())}
    return sum(by_id[i].duration_ns or 0 for i in ids)


def collect_actions(executions: list[Action] | None, timing: dict | None, ninja=None):
    actions = [replace(a) for a in executions or []]
    by_id, by_output = action_indexes(actions)
    nodes: dict[str, str] = {}
    dependencies = []
    if ninja is not None:
        for i, stmt in enumerate(ninja.build_statements):
            node = f"command-{i}"
            for output in stmt.outputs:
                nodes[output] = node
            matched_ids = {i for o in stmt.outputs for i in by_output.get(o, [])}
            if not matched_ids:
                actions.append(
                    Action(
                        id=f"configured-{i}",
                        outputs=sorted(stmt.outputs),
                        inputs=list(stmt.inputs),
                        kind=stmt.rule,
                        graph_node=node,
                    )
                )
            for action_id in matched_ids:
                action = by_id[action_id]
                action.graph_node = node
                action.inputs = list(stmt.inputs)
                action.kind = stmt.rule
        for i, stmt in enumerate(ninja.build_statements):
            for kind, values in (
                ("explicit", stmt.inputs),
                ("implicit", stmt.implicit_deps),
                ("order-only", stmt.order_only_deps),
                ("validation", stmt.validations),
                ("discovered", stmt.discovered_deps),
            ):
                for name in sorted(set(values)):
                    dependencies.append(
                        Dependency(
                            producer=nodes.get(name, "file:" + name),
                            consumer=f"command-{i}",
                            kind=kind,
                        )
                    )
    measured = {
        tuple(sorted(t.get("outputs", [t["name"]]))): t
        for t in (timing or {}).get("slowest_targets", [])
        if t.get("capture_id")
    }
    accepted = {}
    for action in actions:
        record = measured.get(tuple(sorted(action.outputs)))
        # Raw capture already rejected repeated outputs and ambiguous matches.
        if record and action.state == "success":
            action.resource_ids = [record["capture_id"]]
            accepted[record["capture_id"]] = action.id
    resources = [
        ResourceObservation(**r, action_id=accepted.get(r["id"]))
        for r in (timing or {}).get("resource_observations", [])
    ]
    return actions, resources, dependencies


def action_totals(actions: list[Action], resources: list[ResourceObservation]) -> dict:
    # Child timing scopes are informational, not another copy of parent work.
    timed = [a for a in actions if a.duration_ns is not None and a.parent_id is None]
    ids = {a.id for a in timed}
    measured = [
        r for r in resources if r.association == "accepted" and r.action_id in ids
    ]
    cpus = [r.compiler_cpu_ns for r in measured if r.compiler_cpu_ns is not None]
    peaks = [
        r.peak_process_rss_bytes
        for r in measured
        if r.peak_process_rss_bytes is not None
    ]
    clocks = {a.clock for a in timed}
    starts = [a.start_ns for a in timed if a.start_ns is not None]
    ends = [a.end_ns for a in timed if a.end_ns is not None]
    return dict(
        action_work_ns=sum(a.duration_ns for a in timed if a.duration_ns is not None)
        if timed
        else None,
        executor_elapsed_ns=max(ends) - min(starts)
        if starts and ends and len(clocks) == 1
        else None,
        compiler_cpu_ns=sum(cpus) if cpus else None,
        peak_process_rss_bytes=max(peaks, default=None),
        action_count=len(timed),
        measured_actions=len({r.action_id for r in measured}),
    )
