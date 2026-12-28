"""Read job timestamps for selected runs; never dispatch workflows or download artifacts.

Summed runner time includes overlapping jobs. Elapsed job span is the interval
between the first job starting and the last job ending, not billable minutes.
Cancelled jobs count their actual timestamps; skipped jobs contribute no time.
"""

from __future__ import annotations

import argparse
from datetime import datetime
import json
from pathlib import Path

from build_anatomy.ci.github import GitHub, repository_name


def measure(run: dict, jobs: list[dict]) -> dict:
    rows = []
    starts, ends = [], []
    for job in jobs:
        start, end = job.get("started_at"), job.get("completed_at")
        if job.get("conclusion") == "skipped" or not start or not end:
            continue
        start, end = (
            datetime.fromisoformat(v.replace("Z", "+00:00")) for v in (start, end)
        )
        elapsed = (end - start).total_seconds()
        if elapsed < 0:
            raise ValueError("Job completed before it started")
        starts.append(start)
        ends.append(end)
        rows.append(
            {
                "name": job["name"],
                "conclusion": job.get("conclusion"),
                "seconds": elapsed,
            }
        )
    return {
        "run_id": run["id"],
        "event": run["event"],
        "workflow": run["name"],
        "status": run["status"],
        "conclusion": run.get("conclusion"),
        "summed_runner_minutes": sum(r["seconds"] for r in rows) / 60,
        "elapsed_job_span_minutes": (max(ends) - min(starts)).total_seconds() / 60
        if starts
        else 0,
        "jobs": rows,
    }


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--repository", type=repository_name, default="build-anatomy/build-anatomy"
    )
    parser.add_argument(
        "--run",
        type=int,
        action="append",
        required=True,
        help="Repeat for each run ID; use completed runs for cost comparisons",
    )
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    client = GitHub(args.repository)
    results = []
    for run_id in args.run:
        if run_id <= 0:
            raise ValueError("Run IDs must be positive")
        run = client.repo_get(f"actions/runs/{run_id}")
        # Include retries so their runner time is not silently discarded.
        jobs = list(
            client.pages(
                f"actions/runs/{run_id}/jobs?filter=all", "jobs", max_pages=100
            )
        )
        results.append(measure(run, jobs))
    args.output.write_text(json.dumps(results, indent=2) + "\n")
    print("Run | Event | Summed runner min | Elapsed job span min | Result")
    print("--- | --- | ---: | ---: | ---")
    for row in results:
        print(
            f"{row['run_id']} | {row['event']} | {row['summed_runner_minutes']:.1f} | {row['elapsed_job_span_minutes']:.1f} | {row['conclusion'] or row['status']}"
        )


if __name__ == "__main__":
    main()
