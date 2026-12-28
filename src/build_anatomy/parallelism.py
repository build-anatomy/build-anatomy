"""Observed Ninja scheduling and a separate, fixed-duration dependency model."""

from __future__ import annotations

from collections import defaultdict, deque
import json
from pathlib import Path
import posixpath

from .compiler_dependencies import dependency_coverage


def recorded_jobs(resources: Path | None) -> int | None:
    """Only trust an explicit -j from a directly captured Ninja invocation.

    A Python build frontend can choose its own arguments. Neither its parent's
    CPU count nor the peak seen in a log establishes Ninja's configured limit.
    """
    if resources is None or not (resources / "capture.json").exists():
        return None
    args = json.loads((resources / "capture.json").read_text()).get("command", [])
    if not args or Path(args[0]).name not in {"ninja", "ninja-build", "ninja.exe"}:
        return None
    limit = None
    for i, arg in enumerate(args[1:], 1):
        if arg == "--":
            break
        value = (
            args[i + 1]
            if arg == "-j" and i + 1 < len(args)
            else arg[2:]
            if arg.startswith("-j")
            else ""
        )
        if value.isdigit():
            limit = int(value)
    return limit


def _dependency_model(commands: list[dict], build) -> dict:
    result = {
        "status": "unavailable",
        "critical_path_s": None,
        "selected_path": [],
        "notes": [],
    }
    if build is None:
        result["notes"].append(
            "No build manifest: only observed concurrency is available."
        )
        return result
    result.update(pools=build.pools, loaded_dyndeps=len(build.loaded_dyndeps))
    statements = build.build_statements
    owners = {output: i for i, stmt in enumerate(statements) for output in stmt.outputs}
    predecessors = {
        i: {
            owners[path]
            for path in stmt.inputs
            + stmt.implicit_deps
            + stmt.order_only_deps
            + stmt.discovered_deps
            if path in owners
        }
        for i, stmt in enumerate(statements)
    }
    measured = {}
    unmatched = 0
    for command in commands:
        nodes = {owners[path] for path in command["outputs"] if path in owners}
        if len(nodes) > 1:
            result.update(
                status="inconsistent",
                notes=[
                    "One logged execution maps to multiple manifest commands. Model metrics are withheld."
                ],
            )
            return result
        node = next(iter(nodes)) if nodes else len(statements) + command["id"]
        if node in measured:
            result.update(
                status="inconsistent",
                notes=[
                    "An output was built more than once in the selected log. Model metrics are withheld."
                ],
            )
            return result
        measured[node] = command
        predecessors.setdefault(node, set())
        if nodes:
            stmt = statements[node]
            command.update(
                rule=stmt.rule,
                pool=stmt.pool,
                uses_lto=stmt.uses_lto,
                order_only_deps=stmt.order_only_deps,
            )
        else:
            unmatched += 1
    # Restrict the model to this invocation's executed commands and ancestors.
    # Clean/unmeasured producers have zero weight, but preserve dependency order;
    # phony aliases must never sever a chain or become extra counted work.
    relevant = set(measured)
    pending = list(measured)
    while pending:
        for parent in predecessors[pending.pop()] - relevant:
            relevant.add(parent)
            pending.append(parent)
    coverage = dependency_coverage(build, relevant)
    result["compiler_dependencies"] = coverage
    result["notes"].extend(coverage["notes"])
    successors = defaultdict(set)
    degree = {}
    for node in relevant:
        degree[node] = len(predecessors[node])
        for parent in predecessors[node]:
            successors[parent].add(node)
    queue = deque(sorted(node for node, count in degree.items() if not count))
    order = []
    while queue:
        node = queue.popleft()
        order.append(node)
        for child in sorted(successors[node]):
            degree[child] -= 1
            if not degree[child]:
                queue.append(child)
    if len(order) != len(relevant):
        result.update(
            status="inconsistent",
            notes=[
                "The relevant dependency graph contains a cycle. Model metrics are withheld."
            ],
        )
        return result
    durations = {
        node: measured[node]["duration_ms"] if node in measured else 0 for node in order
    }
    earliest, finish, observed_finish, previous = {}, {}, {}, {}
    violations = 0
    for node in order:
        parents = predecessors[node]
        parent = max(sorted(parents), key=lambda p: finish[p]) if parents else None
        previous[node] = parent
        earliest[node] = finish[parent] if parent is not None else 0
        finish[node] = earliest[node] + durations[node]
        ready = max((observed_finish[p] for p in parents), default=0)
        observed_finish[node] = ready
        if node in measured:
            command = measured[node]
            observed_finish[node] = command["end_ms"]
            if ready > command["start_ms"] + 1:
                violations += 1
            command["known_ready_s"] = ready / 1000
            command["start_gap_s"] = max(0, command["start_ms"] - ready) / 1000
    if violations:
        for command in commands:
            command["start_gap_s"] = command["known_ready_s"] = None
        result.update(
            status="inconsistent",
            notes=[
                f"{violations} commands started before their modeled dependencies finished. The log/manifest may describe different builds; model metrics are withheld."
            ],
        )
        return result
    last = max(order, key=lambda node: finish[node])
    critical = finish[last]
    remaining = {}
    for node in reversed(order):
        remaining[node] = durations[node] + max(
            (remaining[c] for c in successors[node]), default=0
        )
    selected = []
    while last is not None:
        if last in measured:
            selected.append(measured[last]["id"])
        last = previous[last]
    selected.reverse()
    for node, command in measured.items():
        slack = critical - earliest[node] - remaining[node]
        command.update(
            earliest_start_s=earliest[node] / 1000,
            latest_start_s=(earliest[node] + slack) / 1000,
            slack_s=slack / 1000,
            critical=slack == 0,
            selected_path=command["id"] in selected,
        )
    unmeasured = sum(
        node not in measured and statements[node].rule != "phony"
        for node in order
        if node < len(statements)
    )
    result.update(
        status="modeled",
        critical_path_s=critical / 1000,
        selected_path=selected,
        unmatched_commands=unmatched,
        unmeasured_producers=unmeasured,
        pools=build.pools,
        loaded_dyndeps=len(build.loaded_dyndeps),
    )
    if unmatched:
        result["notes"].append(
            f"{unmatched} logged commands have no manifest producer; they are modeled as independent work."
        )
    if unmeasured:
        result["notes"].append(
            f"{unmeasured} prerequisite commands have no measurements in this invocation and carry zero model duration (for example, clean outputs in an incremental build)."
        )
    if build.missing_dyndeps:
        result["notes"].append(
            f"{len(build.missing_dyndeps)} dynamic-dependency files are missing; those dependencies are not modeled."
        )
    # A barrier is a candidate for inspection, not proof that its dependencies
    # are unnecessary. Count descendants once, even through multi-output edges.
    barriers = []
    for node, command in measured.items():
        if not command["critical"] or command["duration_ms"] < 1000:
            continue
        descendants, todo = set(), list(successors[node])
        while todo:
            child = todo.pop()
            if child not in descendants:
                descendants.add(child)
                todo.extend(successors[child])
        following = [measured[n] for n in descendants if n in measured]
        if len(following) >= 2:
            barriers.append(
                {
                    "command_id": command["id"],
                    "commands": len(following),
                    "work_s": sum(c["duration_ms"] for c in following) / 1000,
                }
            )
    result["barriers"] = sorted(barriers, key=lambda b: -b["work_s"])
    return result


def analyze_parallelism(actions, build=None, *, jobs: int | None = None) -> dict:
    """Analyze one inferred Ninja invocation, with times relative to first start.

    Durations are observed wall time, not CPU work or contention-free costs.
    The longest path ignores resource limits, pools and scheduler policy. Never
    fold observed waiting into dependency weights or call the residual CPU idle.
    """
    if jobs is not None and jobs < 0:
        raise ValueError("Ninja job limit must be nonnegative (zero means unlimited)")
    commands = []
    clocks = set()
    for command_id, action in enumerate(actions):
        if (
            action.start_ns is None
            or action.end_ns is None
            or action.parent_id is not None
        ):
            continue
        start, end = action.start_ns / 1_000_000, action.end_ns / 1_000_000
        if start < 0 or end < start:
            raise ValueError("Invalid command timestamps")
        clocks.add(action.clock)
        outputs = list(dict.fromkeys(posixpath.normpath(p) for p in action.outputs))
        commands.append(
            {
                "id": int(command_id),
                "name": ", ".join(outputs),
                "outputs": outputs,
                "start_ms": start,
                "end_ms": end,
                "duration_ms": end - start,
                "rule": "unknown",
                "pool": "",
                "uses_lto": False,
                "critical": None,
                "selected_path": False,
                "slack_s": None,
                "known_ready_s": None,
                "start_gap_s": None,
            }
        )
    start = min((c["start_ms"] for c in commands), default=0)
    for command in commands:
        command["start_ms"] -= start
        command["end_ms"] -= start
    elapsed = max((c["end_ms"] for c in commands), default=0) / 1000
    work = sum(c["duration_ms"] for c in commands) / 1000
    if not commands:
        model = {
            "status": "unavailable",
            "critical_path_s": None,
            "selected_path": [],
            "notes": ["No completed commands in the selected log."],
        }
    elif len(clocks) > 1:
        model = {
            "status": "inconsistent",
            "critical_path_s": None,
            "selected_path": [],
            "notes": [
                "Multiple invocations were combined. Analyze one invocation for dependency metrics."
            ],
        }
    else:
        model = _dependency_model(commands, build)
    events = defaultdict(lambda: [0, 0])
    for command in commands:
        if not command["duration_ms"]:
            continue
        for time, sign in ((command["start_ms"], 1), (command["end_ms"], -1)):
            events[time][0] += sign
            events[time][1] += sign * int(command["selected_path"])
    # Aggregate coincident starts/ends before making half-open intervals. This
    # avoids inventing a concurrency spike when one job hands off to the next.
    times = sorted({0, max((c["end_ms"] for c in commands), default=0), *events})
    segments, active, on_path = [], 0, 0
    for a, b in zip(times, times[1:]):
        active += events[a][0]
        on_path += events[a][1]
        segments.append(
            {
                "start_s": a / 1000,
                "end_s": b / 1000,
                "jobs": active,
                "path_jobs": on_path,
            }
        )
    peak = max((s["jobs"] for s in segments), default=0)
    if jobs and peak > jobs:
        model["notes"].append(
            "Observed concurrency exceeds the supplied job limit. Check that the limit and log refer to the same build."
        )
    threshold = max(1, (jobs or peak) // 2)
    tail_start = max((s["end_s"] for s in segments if s["jobs"] > threshold), default=0)
    for command in commands:
        command["tail_overlap_s"] = max(
            0, command["end_ms"] / 1000 - max(tail_start, command["start_ms"] / 1000)
        )
    bounds = []
    if model["critical_path_s"] is not None:
        for count in sorted({4, 8, *([jobs, 2 * jobs] if jobs else [])}):
            bounds.append(
                {
                    "jobs": count,
                    "lower_bound_s": max(model["critical_path_s"], work / count),
                }
            )
    return {
        "schema_version": 1,
        "elapsed_s": elapsed,
        "work_s": work,
        "average_jobs": work / elapsed if elapsed else 0,
        "peak_jobs": peak,
        "configured_jobs": jobs,
        "tail_start_s": tail_start,
        "tail_s": elapsed - tail_start,
        "tail_threshold": threshold,
        "commands": commands,
        "segments": segments,
        "model": model,
        "bounds": bounds,
    }
