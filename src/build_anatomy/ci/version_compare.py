"""Compare release and development measurements without treating noise as proof."""

from __future__ import annotations

from html import escape
import json
import math
from pathlib import Path

from build_anatomy.report import target_label
from .compare import copy_assets, page, number, table, metric_table, target_table
from .landing import report_date

FIELDS = [
    ("duration", "Duration (s)", 1),
    ("cpu_s", "CPU (s)", 1),
    ("peak_process_rss_bytes", "Peak RSS (MiB)", 1024**2),
]
CSS = """
.change-increase { color: #854206; background: #fff3e1; font-weight: 650; }
.change-decrease { color: #176650; background: #e9f6f0; font-weight: 650; }
.revision-grid { display: grid; grid-template-columns: repeat(2, minmax(0, 1fr)); gap: 16px; }
.revision { padding: 18px; border: 1px solid #dce4ec; border-radius: 8px; background: #f7faff; min-width: 0; }
.revision h2 { margin: 0; font-size: 19px; }.revision p { overflow-wrap: anywhere; }
.counts { color: #52647e; font-size: 14px; }td:first-child { max-width: 480px; }
.scroll table { table-layout: fixed; min-width: 1000px; }
.scroll th:first-child, .scroll td:first-child { width: 25%; min-width: 0; }
.scroll th { white-space: normal; }.scroll th:not(:first-child) { font-size: 12px; }
@media (max-width: 640px) { .revision-grid { grid-template-columns: 1fr; } }
"""


def value(record: dict, key: str) -> float | None:
    result = record.get(key)
    if (
        isinstance(result, (int, float))
        and not isinstance(result, bool)
        and math.isfinite(result)
        and result >= 0
    ):
        return result
    return None


def relative_change(base: float | None, dev: float | None) -> float | None:
    # Missing and zero baselines do not imply an infinite regression. Retain the
    # actual values, but leave the percentage and its attention flag unknown.
    return (dev / base - 1) * 100 if base not in (0, None) and dev is not None else None


def target_changes(
    base: list[dict],
    dev: list[dict],
    minimum: float = 5,
    threshold: float = 20,
    *,
    flag: bool = True,
) -> tuple[list[dict], list[dict]]:
    if (
        not math.isfinite(minimum)
        or minimum < 0
        or not math.isfinite(threshold)
        or threshold <= 0
    ):
        raise ValueError(
            "Minimum duration must be nonnegative and change threshold positive"
        )
    left, right = ({r["name"]: r for r in records} for records in (base, dev))
    if len(left) != len(base) or len(right) != len(dev):
        raise ValueError("Duplicate target names cannot be compared unambiguously")
    matched, unmatched = [], []
    for name in left.keys() | right.keys():
        a, b = left.get(name, {}), right.get(name, {})
        # Use either side: a target that grows from 2 s to 10 s must not vanish
        # from the report. Compare exact build-relative names, never basenames.
        if max(value(a, "duration") or 0, value(b, "duration") or 0) < minimum:
            continue
        changes = {
            key: relative_change(value(a, key), value(b, key)) for key, _, _ in FIELDS
        }
        flags = [
            key
            for key, change in changes.items()
            if flag and change is not None and abs(change) >= threshold - 1e-10
        ]
        row = {"name": name, "release": a, "dev": b, "changes": changes, "flags": flags}
        if name in left and name in right:
            matched.append(row)
        else:
            row["status"] = "Added" if name in right else "Removed"
            unmatched.append(row)
    # Improvements and regressions both matter. Unknown percentages sort last;
    # signed percent cells remain sortable independently in the browser.
    matched.sort(
        key=lambda r: (
            -(abs(r["changes"]["duration"]))
            if r["changes"]["duration"] is not None
            else math.inf,
            r["name"],
        )
    )
    unmatched.sort(
        key=lambda r: (
            -max(
                value(r["release"], "duration") or 0, value(r["dev"], "duration") or 0
            ),
            r["name"],
        )
    )
    return matched, unmatched


def context(base: dict, dev: dict) -> tuple[bool, list[str]]:
    notes = []
    same_run = (
        base.get("run_id")
        and base.get("run_attempt")
        and str(base["run_id"]) == str(dev.get("run_id"))
        and str(base.get("run_attempt")) == str(dev.get("run_attempt"))
    )
    if not same_run:
        notes.append("These reports come from different workflow runs or attempts.")
    fields = (
        "architecture",
        "system",
        "compilers",
        "setup_args",
        "cpu_count",
        "cpu_model",
        "profile",
    )
    if base.get("profile") in {"cmake", "scikit-build-core"} or dev.get("profile") in {
        "cmake",
        "scikit-build-core",
    }:
        fields += ("generator", "build_system")
    if (
        base.get("profile") == "scikit-build-core"
        or dev.get("profile") == "scikit-build-core"
    ):
        fields += ("tools",)
    if base.get("kind") != "native":
        fields += ("python",)
    a, b = base.get("environment", {}), dev.get("environment", {})
    differences = [
        key for key in fields if not a.get(key) or not b.get(key) or a[key] != b[key]
    ]
    if differences:
        notes.append(
            "Recorded build environments differ or are incomplete: "
            + ", ".join(differences)
            + "."
        )
    if base.get("profile", "meson-python") != dev.get("profile", "meson-python"):
        differences.append("packaging profile")
        notes.append("Packaging profiles differ; these builds are not comparable.")
    comparable = bool(same_run and not differences)
    if not comparable:
        notes.append(
            "Automatic attention flags are disabled; inspect the context before attributing differences to source changes."
        )
    if base.get("dependencies") != dev.get("dependencies"):
        notes.append(
            "Isolated build dependencies differ; measurements may include dependency effects."
        )
    if base.get("external_dependencies") != dev.get("external_dependencies"):
        notes.append(
            "External native dependencies differ; measurements may include dependency effects."
        )
    if base.get("pregenerated_cython") != dev.get("pregenerated_cython"):
        notes.append(
            "Pre-generated Cython sources differ; checkout builds may include generation omitted by a source release."
        )
    return comparable, notes


def review_table(rows: list[dict], *, unmatched: bool = False) -> str:
    rendered = []
    for row in rows:
        status = f" <small>({row['status']})</small>" if unmatched else ""
        cells = ""
        for key, _, scale in FIELDS:
            a, b = value(row["release"], key), value(row["dev"], key)
            change = row["changes"][key]
            css = ""
            if key in row["flags"]:
                css = (
                    ' class="change-increase"'
                    if change > 0
                    else ' class="change-decrease"'
                )
            cells += f"<td>{number(a / scale if a is not None else None, key)}</td><td>{number(b / scale if b is not None else None, key)}</td>"
            cells += f"<td{css}>{'—' if change is None else f'{change:+.1f}%'}</td>"
        rendered.append(f"<tr><td>{target_label(row['name'])}{status}</td>{cells}</tr>")
    return table(
        [
            f"{label}: {revision}"
            for _, label, _ in FIELDS
            for revision in ("Release", "Dev", "Change")
        ],
        rendered,
    )


def write_version_comparison(
    destination: Path,
    release: dict,
    dev: dict,
    *,
    minimum: float = 5,
    threshold: float = 20,
) -> dict:
    a, b = release["metadata"], dev["metadata"]
    native = a.get("kind") == "native"
    identity = "project" if native else "package"
    if (
        release.get("schema_version") != 1
        or dev.get("schema_version") != 1
        or a.get("kind") not in ("package", "native")
        or b.get("kind") != a.get("kind")
        or a[identity] != b[identity]
        or a.get("channel") != "release"
        or b.get("channel") != "dev"
        or a.get("status") != "success"
        or b.get("status") != "success"
    ):
        raise ValueError(
            "Expected successful release/dev measurements for the same project"
        )
    comparable, notes = context(a, b)
    am, bm = release["metrics"], dev["metrics"]
    matched, unmatched = target_changes(
        am["targets"], bm["targets"], minimum, threshold, flag=comparable
    )
    flagged = sum(bool(r["flags"]) for r in matched)
    summary = {
        "minimum_duration_s": minimum,
        "change_threshold_percent": threshold,
        "flags_enabled": comparable,
        "matched_targets": len(matched),
        "flagged_targets": flagged,
        "unmatched_targets": len(unmatched),
    }
    title = f"{a[identity]} · Release vs development"
    home = "../../../index.html" if native else "../../index.html"
    body = f'<p><a href="{home}">← All projects</a></p><div class="revision-grid">'
    for label, metadata in (("Release", a), ("Development", b)):
        origin = metadata["source"]
        revision = (
            origin.get("tag", metadata["version"])
            if label == "Release"
            else f"{origin['branch']} @ {origin['sha'][:10]}"
        )
        channel = metadata["channel"]
        generated = report_date(metadata.get("generated_at"))
        date_label = "Report generated"
        if not generated:
            generated = report_date(metadata.get("artifact_created_at"))
            date_label = "Report artifact created"
        body += (
            f'<section class="revision"><h2>{label}</h2><p><strong>{escape(revision)}</strong><br>'
            f"{'Source version' if native else 'Wheel version'}: {escape(metadata['version'])}<br>Run {escape(str(metadata['run_id']))}/{escape(str(metadata['run_attempt']))}"
            + (f"<br>{date_label}: {generated}" if generated else "")
            + "</p>"
            f'<a href="../{channel}/index.html">Full report and trace ↗</a></section>'
        )
    body += '</div><p class="note">One build per version, on separate CI runners. These are attention flags, not statistical significance tests. Repeat a measurement before drawing conclusions from small differences.</p>'
    for note in notes:
        body += f'<p class="note warning">{escape(note)}</p>'
    body += "<h2>Overall measurements</h2>" + metric_table(
        am,
        bm,
        [
            ("duration", "Ninja elapsed time (s)", 1),
            ("cpu_s", "Measured compiler CPU (s)", 1),
            (
                "peak_process_rss_bytes",
                "Largest per-command process peak (MiB)",
                1024**2,
            ),
            *(
                []
                if native
                else [("wheel_size_bytes", "Wheel size (MB, before repair)", 1_000_000)]
            ),
        ],
        labels=("Release", "Dev"),
    )
    body += f"<h2>Targets taking at least {minimum:g} seconds</h2><p>Included when either build takes at least {minimum:g} s. Initially ordered by the largest <strong>absolute percentage change in duration</strong>, so speedups and slowdowns both appear near the top. Click a heading to sort by another metric.</p>"
    body += f"<p>Orange marks increases and green marks decreases of at least {threshold:g}% in duration, CPU time, or peak RSS when attention flags are enabled. Missing measurements and zero baselines have no percentage or flag.</p>"
    body += f'<p class="counts">{len(matched)} matched targets · {flagged} flagged for review · {len(unmatched)} added or removed</p>'
    body += (
        review_table(matched)
        if matched
        else "<p>No matched targets meet the duration cutoff.</p>"
    )
    if unmatched:
        body += (
            "<h2>Added or removed targets</h2><p>Exact build-relative paths are matched. Renamed or split targets appear here; absent targets are not treated as zero-cost builds.</p>"
            + review_table(unmatched, unmatched=True)
        )
    if not native:
        body += "<h2>Extension modules</h2><p>File sizes are uncompressed build-tree files. Cumulative durations include shared dependencies; do not sum them across modules.</p>"
        body += target_table(
            am.get("extensions", []),
            bm.get("extensions", []),
            [
                ("cumulative_time", "Cumulative time (s)", 1),
                ("file_size_mb", "File size (MiB)", 1),
            ],
            "path",
            labels=("Release", "Dev"),
        )
    body += '<p>CPU time covers measured compiler/linker invocations only. Peak RSS is a per-process high-water mark, not simultaneous memory use.</p><p><a href="comparison.json">Download comparison data and build context (JSON)</a></p>'
    destination.mkdir(parents=True, exist_ok=True)
    copy_assets(destination)
    (destination / "index.html").write_text(page(title, body, extra_css=CSS))
    (destination / "comparison.json").write_text(
        json.dumps(
            {
                "schema_version": 1,
                "summary": summary,
                "release": release,
                "dev": dev,
                "matched": matched,
                "unmatched": unmatched,
                "notes": notes,
            },
            indent=2,
        )
        + "\n"
    )
    return summary


def publish_comparisons(
    destination: Path, reports: list[dict], *, minimum: float = 5, threshold: float = 20
) -> dict:
    versions = {}
    for report in reports:
        if report["kind"] in ("package", "native") and report.get("channel") in (
            "release",
            "dev",
        ):
            key = (
                f"native/{report['project']}"
                if report["kind"] == "native"
                else report["package"]
            )
            versions.setdefault(key, {})[report["channel"]] = report
    comparisons = {}
    for package, channels in versions.items():
        if set(channels) != {"release", "dev"}:
            continue
        documents = []
        try:
            for channel in ("release", "dev"):
                report = channels[channel]
                document = json.loads(
                    (destination / report["path"] / "metrics.json").read_text()
                )
                metadata = document["metadata"]
                # Never join a new report with stale measurements accidentally
                # left in its artifact. Both identity and revision must match.
                if (
                    any(
                        str(metadata.get(k)) != str(report.get(k))
                        for k in (
                            "project" if report["kind"] == "native" else "package",
                            "kind",
                            "channel",
                            "version",
                            "run_id",
                            "run_attempt",
                        )
                    )
                    or metadata["source"] != report["source"]
                ):
                    raise ValueError("Measurements do not match the published report")
                # Older reports lack a generation timestamp. Keep the artifact
                # date available here with its own label, never as a release date.
                metadata["artifact_created_at"] = report.get("created_at")
                documents.append(document)
            path = f"{package}/compare"
            summary = write_version_comparison(
                destination / path, *documents, minimum=minimum, threshold=threshold
            )
            comparisons[package] = {"path": path, **summary}
        except (ValueError, KeyError, OSError, TypeError) as exc:
            # Old artifacts may not have metrics.json yet. Keep publishing the
            # individual reports; do not offer a broken comparison link.
            print(f"Cannot compare {package}: {exc}")
    return comparisons
