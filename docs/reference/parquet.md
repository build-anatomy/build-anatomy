# Experimental Parquet projection

Install `build-anatomy[parquet]` for the optional Arrow dependency. Normal reports
and archive validation do not import Arrow. Canonical archives remain the source
of truth; the projection contains typed runs, configured targets and artifacts.
It excludes raw compiler commands and arbitrary backend blobs.

Durations are nullable nanoseconds, sizes nullable bytes and timestamps UTC.
Tables carry projection/schema versions. Repeated run IDs are deduplicated;
conflicting observations under one ID fail. Reanalysis is not a new measurement.

The source checkout provides a reproducible experiment:

```bash
pixi run -e parquet build
pixi run -e parquet history-experiment --synthetic-repeats 0 \
  --output /tmp/history-output /path/to/saved-run /path/to/another-run
```

Use a new output directory. Inputs are normalized archives; the experiment does
not compile or access the network. It compares Parquet and gzip JSONL with the
same projected rows, checks readback/query parity, and writes `benchmark.json`
and `query-examples.json`. Synthetic repetitions are explicitly labeled.

Parquet has overhead on small tables; benchmark a realistic workload before
adopting it. Partitioning, retention and hosting belong to a future consumer.
There is no historical dashboard. The source-only
[experiment notes](https://github.com/build-anatomy/build-anatomy/blob/main/docs/history-experiment.md)
retain the original measurements and their limitations.
