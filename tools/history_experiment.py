"""Experimental local projection benchmark; never builds or fetches a project."""

from __future__ import annotations

import argparse
from copy import deepcopy
from datetime import datetime, timedelta, timezone
import json
from pathlib import Path
import tempfile

from build_anatomy.history import export
from build_anatomy.model import new_id
from build_anatomy.storage.archive import load, save


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("archives", nargs="+", type=Path)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument(
        "--synthetic-repeats",
        type=int,
        default=0,
        help="Additional, explicitly synthetic attempts based on the first four inputs",
    )
    args = parser.parse_args()
    if args.synthetic_repeats < 0:
        parser.error("Synthetic repeat count must be nonnegative")
    runs = [load(p) for p in args.archives[:4]]
    with tempfile.TemporaryDirectory(prefix="build-anatomy-history-") as temp:
        archives = list(args.archives)
        for index in range(args.synthetic_repeats):
            run = deepcopy(runs[index % len(runs)])
            run.id = new_id()
            run.measured_at = (
                datetime(2026, 1, 1, tzinfo=timezone.utc) + timedelta(days=index)
            ).isoformat()
            run.provenance.method = "synthetic"
            run.provenance.ci = {}
            if index % 7 == 0:
                run.status = "failed"
            if index % 5 == 0:
                run.configuration.verified["optimization"] = "0"
            archives.append(save(run, Path(temp) / str(index)))
        result = export(archives, args.output)
    result["synthetic_runs"] = args.synthetic_repeats
    (args.output / "benchmark.json").write_text(json.dumps(result, indent=2) + "\n")
    # Examples: one target's work history and installed member bytes per attempt.
    import pyarrow.parquet as pq

    target_rows = pq.read_table(
        args.output / "targets.parquet",
        columns=["run_id", "matching_key", "direct_work_ns"],
    ).to_pylist()
    first = next(
        (r["matching_key"] for r in target_rows if r["direct_work_ns"] is not None),
        None,
    )
    sizes = {}
    for row in pq.read_table(
        args.output / "artifacts.parquet", columns=["run_id", "stage", "file_bytes"]
    ).to_pylist():
        if row["stage"] == "wheel-member" and row["file_bytes"] is not None:
            sizes[row["run_id"]] = sizes.get(row["run_id"], 0) + row["file_bytes"]
    (args.output / "query-examples.json").write_text(
        json.dumps(
            dict(
                target_series=[r for r in target_rows if r["matching_key"] == first],
                installed_bytes=sizes,
            ),
            indent=2,
        )
        + "\n"
    )
    print(json.dumps(result, indent=2))


if __name__ == "__main__":
    main()
