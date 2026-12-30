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


def measurement_records(metrics):
    """Separate uninstrumented build steps from missing compiler measurements.

    A generated .cpp is an output of a generator; compiling it is a separate
    action producing .cpp.o. Classify by recorded rules, never by the filename.
    Unknown/custom backends remain unknown instead of assuming full coverage.
    """
    rules = {}
    for command in (metrics.get("impact_index") or {}).get("commands", []):
        for output in command["outputs"]:
            rules.setdefault(output, set()).add(command["rule"])

    def kind(record):
        if (
            record.get("cpu_s") is not None
            or record.get("peak_process_rss_bytes") is not None
        ):
            return "compiler"
        candidates = {
            rule
            for o in record.get("outputs", [record["name"]])
            for rule in rules.get(o, [])
        }
        if len(candidates) != 1:
            return "unknown"
        rule = candidates.pop()
        # These Meson/CMake steps don't run through the CC/CXX/FC launcher.
        if (
            rule
            in {
                "CUSTOM_COMMAND",
                "CUSTOM_COMMAND_DEP",
                "CUSTOM_COMMAND_DEPFILE",
                "STATIC_LINKER",
                "SHSYM",
                "cython_COMPILER",
            }
            or "_STATIC_LIBRARY_LINKER" in rule
        ):
            return "other"
        if (
            re.search(r"_(COMPILER|LINKER)(?:_|$)", rule)
            or "_LIBRARY_LINKER" in rule
            or "_EXECUTABLE_LINKER" in rule
        ):
            return "compiler"
        return "unknown"

    return [dict(r, capture_kind=kind(r)) for r in metrics.get("targets", [])]


def capture_coverage(members, measured, count, scope):
    excluded = sum(r["capture_kind"] == "other" for r in members or [])
    unknown = (
        count
        - len(members or [])
        + sum(r["capture_kind"] == "unknown" for r in members or [])
        if count is not None
        else None
    )
    return dict(
        measured=measured,
        commands=count - excluded if count is not None else None,
        excluded=excluded,
        unknown=unknown,
        scope=scope,
    )


def target_resources(metrics):
    """Resolve measured work and its commands using exact output identities.

    Native aggregates are authoritative, including order-only prerequisites.
    New payloads retain the corresponding measurement indices. Older payloads
    can recover a breakdown from the impact graph, which excludes order-only
    edges; that breakdown must not be presented as complete unless it accounts
    for the native aggregate. Neither path substitutes Ninja durations for CPU.
    """
    native = {}
    for target in metrics.get("native_targets", []):
        for output in target["outputs"]:
            native.setdefault(output, []).append(target)
    commands = (metrics.get("impact_index") or {}).get("commands", [])
    owners = {}
    for i, command in enumerate(commands):
        for output in command["outputs"]:
            owners.setdefault(output, []).append(i)
    measurements = measurement_records(metrics)
    measured_owners = {}
    for i, record in enumerate(measurements):
        for output in record.get("outputs") or [record["name"]]:
            measured_owners.setdefault(output, set()).add(i)

    def graph_members(outputs):
        if any(len(owners.get(o, [])) != 1 for o in outputs):
            return None, None
        todo = [owners[o][0] for o in outputs]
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
                return None, None
            records.update(candidates)
        return sorted(records), count

    def resolve(outputs):
        matches = {id(t): t for o in outputs for t in native.get(o, [])}
        target = next(iter(matches.values())) if len(matches) == 1 else None
        indices, count = None, None
        scope = "Unavailable"
        if target is not None and "inclusive_commands" in target:
            # These indices address metrics.targets in this same saved payload,
            # not graph node numbers or indices in the other revision.
            saved = target["inclusive_commands"]
            if all(isinstance(i, int) and 0 <= i < len(measurements) for i in saved):
                indices = sorted(set(saved))
                count = len(indices)
                scope = "Target and prerequisites"
        elif len(matches) <= 1:
            indices, count = graph_members(outputs)
            if indices is not None:
                scope = "Recorded dependency commands"
        members = [measurements[i] for i in indices] if indices is not None else None
        cpu = [r["cpu_s"] for r in members or [] if r.get("cpu_s") is not None]
        rss = [
            r["peak_process_rss_bytes"]
            for r in members or []
            if r.get("peak_process_rss_bytes") is not None
        ]
        totals = dict(
            cpu_s=sum(cpu) if cpu else None,
            peak_process_rss_bytes=max(rss, default=None),
            cpu_measured=len(cpu) if members is not None else None,
            rss_measured=len(rss) if members is not None else None,
            commands=count,
        )
        if target is not None:
            totals = target.get("inclusive", {})
            scope = "Target and prerequisites"
        return dict(
            cpu=totals.get("cpu_s"),
            rss=totals.get("peak_process_rss_bytes"),
            cpu_coverage=capture_coverage(
                members,
                totals.get("cpu_measured"),
                totals.get("commands"),
                scope,
            ),
            rss_coverage=capture_coverage(
                members,
                totals.get("rss_measured"),
                totals.get("commands"),
                scope,
            ),
            members=members,
            breakdown_complete=(
                members is not None and len(members) == totals.get("commands")
            ),
        )

    return resolve


def command_record(r):
    return dict(
        outputs=r.get("outputs") or [r["name"]],
        name=r["name"],
        cpu=r.get("cpu_s"),
        size=r.get("size_bytes"),
        rss=r.get("peak_process_rss_bytes"),
        cpu_coverage=capture_coverage(
            [r],
            int(r.get("cpu_s") is not None),
            1,
            "Single command",
        ),
        rss_coverage=capture_coverage(
            [r],
            int(r.get("peak_process_rss_bytes") is not None),
            1,
            "Single command",
        ),
        kind="Command",
    )


def records(metrics: dict) -> list[dict[str, Any]]:
    """Logical targets only; commands are attached as their breakdowns later.

    Retain cumulative duration for release/dev comparisons; PR comparisons
    select measured CPU explicitly and never substitute duration for it.
    """
    result: list[dict[str, Any]] = []
    resources = target_resources(metrics)
    extensions = {r["path"] for r in metrics.get("extensions", [])}
    for r in metrics.get("extensions", []):
        result.append(
            dict(
                outputs=[r["path"]],
                name=r.get("name", r["path"]),
                duration=r.get("cumulative_time"),
                size=r["file_size_mb"] * 1024**2
                if r.get("file_size_mb") is not None
                else None,
                kind="Extension",
                **resources([r["path"]]),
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
                kind="Native target",
                **resources(r["outputs"]),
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
        if key == "cpu_s":
            values["coverage"] = {
                s: capture_coverage(
                    measurement_records(metrics[s]),
                    metrics[s].get("measured_targets"),
                    len(metrics[s].get("targets", [])),
                    "Whole build",
                )
                for s in ("base", "head")
            }
        cards.append(dict(key=key, title=title, scale=scale, unit=unit, **values))

    def identity(record):
        # Preserve cached-report matching across CPython versions, but never
        # drop the platform, ABI flags, source name or owning target path.
        return tuple(
            sorted(
                re.sub(r"\.cpython-\d+(?=-)", ".cpython", path) if reused else path
                for path in record["outputs"]
            )
        )

    ambiguous = set()

    def pair_records(by_side):
        rows: list[dict[str, Any]] = []
        counts = [Counter(identity(r) for r in records_) for records_ in by_side]
        maps = [{identity(r): r for r in records_} for records_ in by_side]
        conflicts = {key for c in counts for key, count in c.items() if count > 1}
        ambiguous.update(conflicts)
        for outputs in sorted(set(maps[0]) | set(maps[1])):
            if outputs in conflicts:
                continue
            a, b = [m.get(outputs) for m in maps]
            record = b or a
            assert record is not None
            outputs = tuple(
                sorted(set((a or {}).get("outputs", []) + (b or {}).get("outputs", [])))
            )
            evidence = {
                side: {
                    o: impact.get("sides", {})
                    .get(side, {})
                    .get("outputs", {})
                    .get(o, {})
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
            for field in ("cpu", "rss", "size"):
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
                    status=status,
                    affected=bool(reasons),
                    reasons=reasons,
                    inputs=inputs,
                    evidence=evidence,
                    cpu_coverage={
                        side: (r or {}).get("cpu_coverage")
                        for side, r in (("base", a), ("head", b))
                    },
                    rss_coverage={
                        side: (r or {}).get("rss_coverage")
                        for side, r in (("base", a), ("head", b))
                    },
                    records={"base": a, "head": b},
                    **values,
                )
            )
        rows.sort(key=lambda r: (-abs(r["cpu"]["delta"] or 0), r["outputs"]))
        return rows

    rows = pair_records([records(metrics[side]) for side in ("base", "head")])
    claimed = {side: set() for side in ("base", "head")}
    for row in rows:
        members = []
        for side in ("base", "head"):
            record = row["records"][side]
            commands = (record or {}).get("members")
            members.append([command_record(c) for c in commands or []])
            claimed[side].update(identity(c) for c in members[-1])
        row["children"] = pair_records(members)
        # A missing or partial breakdown is not evidence that a command was
        # added/removed. Keep the known measurement but suppress that delta.
        for child in row["children"]:
            for side in ("base", "head"):
                parent = row["records"][side]
                if (
                    parent is not None
                    and not parent["breakdown_complete"]
                    and child["records"][side] is None
                ):
                    for key in ("cpu", "rss", "size"):
                        child[key].update({side: None, "delta": None, "percent": None})
                    child["status"] = "unpaired"
        row["breakdown_complete"] = {
            s: (row["records"][s] or {}).get("breakdown_complete", True)
            for s in ("base", "head")
        }
        if any(c["affected"] for c in row["children"]) and not row["affected"]:
            row["affected"] = True
            row["reasons"].append("Changed inputs feed a contributing command")

    # Commands with no recorded parent stay visible, including bare Ninja builds.
    # Match first, then suppress a command represented under a target on either
    # side; source moves must not create spurious added/removed top-level work.
    commands = pair_records(
        [
            [command_record(c) for c in measurement_records(metrics[s])]
            for s in ("base", "head")
        ]
    )
    for row in commands:
        if not any(
            row["records"][s] is not None and identity(row["records"][s]) in claimed[s]
            for s in ("base", "head")
        ):
            # The target's own linker output is already represented by its total,
            # even if an old payload lacks the command membership evidence.
            if not any(set(row["outputs"]) & set(t["outputs"]) for t in rows):
                row["children"] = []
                rows.append(row)
    rows.sort(key=lambda r: (-abs(r["cpu"]["delta"] or 0), r["outputs"]))
    findings = []
    candidates = [r for r in rows if r["affected"] and paired]
    modules = [r for r in candidates if r["kind"] in {"Extension", "Native target"}]
    if modules:
        candidates = modules
    # Rank independently in physical units. Do not invent a combined risk score.
    for field in ("size", "rss", "cpu", "size", "rss", "cpu"):
        minimum = {"size": 1024, "rss": 1024**2, "cpu": 1}[field]
        choices = [
            r
            for r in candidates
            if r not in findings and abs(r[field]["delta"] or 0) >= minimum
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
