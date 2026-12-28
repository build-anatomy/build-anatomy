"""Ninja adapter: preserve execution identities before any presentation sorting."""

from __future__ import annotations

from typing import TYPE_CHECKING

if TYPE_CHECKING:
    import pandas as pd

from . import Action, ResourceObservation, Dependency


def collect_actions(frame: pd.DataFrame | None, timing: dict | None, ninja=None):
    actions: list[Action] = []
    by_output: dict[str, list[str]] = {}
    if frame is not None:
        for number, (_, rows) in enumerate(frame.groupby("command_id", sort=False)):
            first = rows.iloc[0]
            action = Action(
                id=f"execution-{number}",
                outputs=sorted(rows["target"].tolist()),
                state="success",
                start_ns=int(first["start_ms"]) * 1_000_000,
                end_ns=int(first["end_ms"]) * 1_000_000,
                duration_ns=int(first["duration_ms"]) * 1_000_000,
                clock=f"ninja-invocation-{first['build_id']}",
                resolution_ns=1_000_000,
            )
            actions.append(action)
            for output in action.outputs:
                by_output.setdefault(output, []).append(action.id)
    nodes: dict[str, str] = {}
    dependencies = []
    if ninja is not None:
        for i, stmt in enumerate(ninja.build_statements):
            node = f"command-{i}"
            for output in stmt.outputs:
                nodes[output] = node
            executions = {i for o in stmt.outputs for i in by_output.get(o, [])}
            if not executions:
                actions.append(
                    Action(
                        id=f"configured-{i}",
                        outputs=sorted(stmt.outputs),
                        inputs=list(stmt.inputs),
                        kind=stmt.rule,
                        graph_node=node,
                    )
                )
            for action in actions:
                if action.id in executions:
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
        record = measured.get(tuple(action.outputs))
        # Raw capture already rejected repeated outputs and ambiguous matches.
        if record and action.state == "success":
            action.resource_ids = [record["capture_id"]]
            accepted[record["capture_id"]] = action.id
    resources = [
        ResourceObservation(**r, action_id=accepted.get(r["id"]))
        for r in (timing or {}).get("resource_observations", [])
    ]
    return actions, resources, dependencies


def action_frame(actions: list[Action]) -> pd.DataFrame:
    import pandas as pd

    rows = []
    for number, action in enumerate(actions):
        if action.start_ns is None or action.end_ns is None:
            continue
        for output in action.outputs:
            rows.append(
                dict(
                    start_ms=action.start_ns / 1_000_000,
                    end_ms=action.end_ns / 1_000_000,
                    duration_ms=(action.duration_ns or 0) / 1_000_000,
                    target=output,
                    command_id=number,
                    build_id=action.clock,
                )
            )
    return pd.DataFrame(
        rows,
        columns=[
            "start_ms",
            "end_ms",
            "duration_ms",
            "target",
            "command_id",
            "build_id",
        ],
    )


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
