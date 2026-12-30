"""Pure PR comparison values and rankings, independent of HTML and build tools."""

import re
from collections import Counter
from typing import Any

from ..impact import comparison_impact


def change(before, after):
    if before is None or after is None:
        return dict(base=before, head=after, delta=None, percent=None)
    delta = after - before
    return dict(
        base=before,
        head=after,
        delta=delta,
        percent=100 * delta / before if before else None,
    )


def target_memory(metrics):
    """Resolve target RSS without confusing linker memory with compilation peaks.

    Current reports have native target aggregates. Older reports can recover a
    measured maximum through the saved dependency graph; absent/ambiguous graph
    ownership stays unknown. Multi-output commands contribute only once.
    """
    native = {}
    for target in metrics.get("native_targets", []):
        for output in target["outputs"]:
            native.setdefault(output, []).append(target)
    index = metrics.get("impact_index") or {}
    commands = index.get("commands", [])
    owners = {}
    for i, command in enumerate(commands):
        for output in command["outputs"]:
            owners.setdefault(output, []).append(i)
    measurements = metrics.get("targets", [])
    measured_owners = {}
    for i, record in enumerate(measurements):
        for output in record.get("outputs") or [record["name"]]:
            measured_owners.setdefault(output, set()).add(i)

    def aggregate(total, scope):
        return total.get("peak_process_rss_bytes"), dict(
            measured=total.get("rss_measured"),
            commands=total.get("commands"),
            scope=scope,
        )

    def resolve(output):
        matches = native.get(output, [])
        if len(matches) == 1:
            return aggregate(
                matches[0].get("inclusive", {}), "Target and prerequisites"
            )
        unknown = (None, dict(measured=None, commands=None, scope="Unavailable"))
        if matches or len(owners.get(output, [])) != 1:
            return unknown
        todo = list(owners[output])
        visited, records = set(), set()
        count = 0
        while todo:
            node = todo.pop()
            if node in visited:
                continue
            visited.add(node)
            command = commands[node]
            todo.extend(command["dependencies"])
            if command["rule"] == "phony":
                continue
            count += 1
            candidates = {
                i for o in command["outputs"] for i in measured_owners.get(o, [])
            }
            if len(candidates) > 1 or any(
                len(owners[o]) != 1 for o in command["outputs"]
            ):
                return unknown
            records.update(candidates)
        values = [
            measurements[i]["peak_process_rss_bytes"]
            for i in records
            if measurements[i].get("peak_process_rss_bytes") is not None
        ]
        return max(values, default=None), dict(
            measured=len(values), commands=count, scope="Recorded dependency commands"
        )

    return resolve


def records(metrics: dict) -> list[dict[str, Any]]:
    """Keep whole-output identities; labels and backend IDs are never keys."""
    result: list[dict[str, Any]] = []
    memory = target_memory(metrics)
    extensions = {r["path"] for r in metrics.get("extensions", [])}
    for r in metrics.get("extensions", []):
        rss, coverage = memory(r["path"])
        result.append(
            dict(
                outputs=[r["path"]],
                name=r["name"] if "name" in r else r["path"],
                duration=r.get("cumulative_time"),
                size=r.get("file_size_mb") * 1024**2
                if r.get("file_size_mb") is not None
                else None,
                rss=rss,
                rss_coverage=coverage,
                kind="Extension",
                timing="Cumulative command duration",
            )
        )
    for r in metrics.get("native_targets", []):
        if not r.get("outputs") or set(r["outputs"]) & extensions:
            continue
        result.append(
            dict(
                outputs=r["outputs"],
                name=r["name"],
                duration=r.get("inclusive", {}).get("duration_s"),
                size=r.get("size_bytes"),
                rss=r.get("inclusive", {}).get("peak_process_rss_bytes"),
                rss_coverage=dict(
                    measured=r.get("inclusive", {}).get("rss_measured"),
                    commands=r.get("inclusive", {}).get("commands"),
                    scope="Target and prerequisites",
                ),
                kind="Native target",
                timing="Cumulative command duration",
            )
        )
    final_outputs = {o for row in result for o in row["outputs"]}
    for r in metrics.get("targets", []):
        outputs = r.get("outputs") or [r["name"]]
        if set(outputs) & final_outputs:
            continue
        result.append(
            dict(
                outputs=outputs,
                name=r["name"],
                duration=r.get("duration"),
                size=r.get("size_bytes"),
                rss=r.get("peak_process_rss_bytes"),
                rss_coverage=dict(
                    measured=int(r.get("peak_process_rss_bytes") is not None),
                    commands=1,
                    scope="Single command",
                ),
                kind="Command",
                timing="Command duration",
            )
        )
    return result


def make_model(metadata, results):
    base, head = (results.get(side, {}) for side in ("base", "head"))
    reused = base.get("origin", {}).get("kind") == "published-dev"
    merged = bool(metadata.get("tested_merge_sha"))
    target = metadata.get("target_ref", "main")
    labels = [
        base.get("origin", {}).get("branch", target) + " (cached)"
        if reused
        else target
        if merged
        else "Merge-base",
        target + " + PR" if merged else "Head",
    ]
    # A successful process without usable measurements is not a zero-cost build.
    available = {
        side: r.get("status") == "success" and bool(r.get("metrics"))
        for side, r in (("base", base), ("head", head))
    }
    paired = all(available.values())
    context = dict(metadata)
    attribution = not reused or (
        metadata.get("diff_base_sha") == base.get("sha")
        and metadata.get("diff_head_sha") == head.get("sha")
    )
    if not attribution:
        context.pop("changed_files", None)
    metrics = {
        side: r.get("metrics", {}) if available[side] else {}
        for side, r in (("base", base), ("head", head))
    }
    impact = comparison_impact(context, metrics["base"], metrics["head"])
    repaired = [
        base.get("metadata", base).get("wheel_repaired"),
        head.get("metadata", head).get("wheel_repaired"),
    ]
    wheel_comparable = (
        paired
        and all(isinstance(v, bool) for v in repaired)
        and repaired[0] == repaired[1]
    )
    warnings = []
    if reused:
        warnings.append(
            "Approximate comparison against a cached development build; it was not rebuilt at the PR target tip. Separate runs can differ in toolchains, dependencies, hardware and intervening commits."
        )
    if not attribution:
        warnings.append(
            "PR attribution is unavailable: the captured diff does not describe the cached baseline and candidate pair."
        )
    if impact["status"] == "unavailable" and attribution and paired:
        warnings.append(
            "Target-level attribution is unavailable for this report; all targets are shown without a claim that the PR affected them."
        )
    if not paired:
        warnings.append(
            "A build or report is missing, failed or incomplete; performance comparisons are omitted. Available measurements and partial reports remain accessible."
        )
    if not wheel_comparable and paired:
        warnings.append(
            "Wheel repair stages differ or are unknown. Wheel sizes are shown separately; package deltas are omitted."
        )
    envs = [r.get("metadata", {}).get("environment", r) for r in (base, head)]
    differences = [
        key
        for key in ("python", "compilers", "setup_args", "cpu_count")
        if envs[0].get(key) is not None
        and envs[1].get(key) is not None
        and envs[0][key] != envs[1][key]
    ]
    if base.get("dependencies") != head.get("dependencies") and paired:
        differences.append("dependencies")
    if differences:
        warnings.append(
            "Recorded build context differs: "
            + ", ".join(differences)
            + ". Inspect provenance before attributing changes solely to the PR."
        )
    cards = []
    for key, title, scale, unit in (
        ("duration", "Ninja elapsed time", 1, "s"),
        ("cpu_s", "Measured compiler/linker CPU", 1, "s"),
        ("peak_process_rss_bytes", "Largest process RSS", 1024**2, "MiB"),
        ("wheel_size_bytes", "Wheel download size", 1_000_000, "MB"),
    ):
        values = change(metrics["base"].get(key), metrics["head"].get(key))
        if not paired or (key == "wheel_size_bytes" and not wheel_comparable):
            values.update(delta=None, percent=None)
        cards.append(dict(key=key, title=title, scale=scale, unit=unit, **values))
    rows: list[dict[str, Any]] = []
    by_side = [records(metrics[side]) for side in ("base", "head")]

    def identity(record):
        # Preserve cached-report matching across CPython versions, but never
        # drop the platform, ABI flags, source name or owning target path.
        return tuple(
            sorted(
                re.sub(r"\.cpython-\d+(?=-)", ".cpython", path) if reused else path
                for path in record["outputs"]
            )
        )

    counts = [Counter(identity(r) for r in records_) for records_ in by_side]
    maps = [{identity(r): r for r in records_} for records_ in by_side]
    ambiguous = {key for c in counts for key, count in c.items() if count > 1}
    for outputs in sorted(set(maps[0]) | set(maps[1])):
        if outputs in ambiguous:
            continue
        a, b = [m.get(outputs) for m in maps]
        record = b or a
        assert record is not None
        outputs = tuple(
            sorted(set((a or {}).get("outputs", []) + (b or {}).get("outputs", [])))
        )
        evidence = {
            side: {
                o: impact.get("sides", {}).get(side, {}).get("outputs", {}).get(o, {})
                for o in outputs
            }
            for side in ("base", "head")
        }
        reasons = sorted(
            {
                reason
                for values in evidence.values()
                for value in values.values()
                for reason in value.get("observed", [])
            }
        )
        inputs = sorted(
            {
                p
                for values in evidence.values()
                for value in values.values()
                for p in value.get("inputs", [])
            }
        )
        if inputs:
            reasons.insert(0, "Changed inputs feed this target")
        status = "added" if a is None else "removed" if b is None else "matched"
        values = {}
        for field in ("duration", "rss", "size"):
            before, after = (
                r.get(field)
                if r is not None
                else 0
                if paired and field != "rss"
                else None
                for r in (a, b)
            )
            values[field] = change(before, after)
            if not paired:
                values[field].update(delta=None, percent=None)
        rows.append(
            dict(
                name=record["name"],
                outputs=list(outputs),
                kind=record["kind"],
                timing=record["timing"],
                status=status,
                affected=bool(reasons),
                reasons=reasons,
                inputs=inputs,
                evidence=evidence,
                rss_coverage={
                    side: (r or {}).get("rss_coverage")
                    for side, r in (("base", a), ("head", b))
                },
                **values,
            )
        )
    rows.sort(key=lambda r: (-abs(r["duration"]["delta"] or 0), r["outputs"]))
    findings = []
    candidates = [r for r in rows if r["affected"] and paired]
    modules = [r for r in candidates if r["kind"] in {"Extension", "Native target"}]
    if modules:
        candidates = modules
    # Rank independently in physical units. Do not invent a combined risk score.
    for field in ("size", "rss", "duration", "size", "rss", "duration"):
        choices = [
            r
            for r in candidates
            if r not in findings
            and abs(r[field]["delta"] or 0) >= (1024**2 if field == "rss" else 1)
        ]
        if choices and len(findings) < 3:
            findings.append(max(choices, key=lambda r: abs(r[field]["delta"])))
    return dict(
        labels=labels,
        paired=paired,
        reused=reused,
        merged=merged,
        attribution=attribution,
        wheel_comparable=wheel_comparable,
        warnings=warnings,
        cards=cards,
        rows=rows,
        findings=findings,
        impact=impact,
        ambiguous=[list(k) for k in sorted(ambiguous)],
        available=available,
        context_differences=differences,
    )
