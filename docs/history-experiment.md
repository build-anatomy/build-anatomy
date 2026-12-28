# Experimental historical projection

Canonical run archives remain the source of truth. The optional exporter creates
three explicitly typed tables: runs, configured targets and artifacts. Durations
are nullable integer nanoseconds, sizes are nullable integer bytes, and measured
timestamps use UTC. Tables carry projection/schema versions in Arrow metadata.
No raw compiler commands, arbitrary backend blobs or inferred columns are exported.

Install `build-anatomy[parquet]` or use the isolated Pixi environment:

```sh
pixi run -e parquet build
pixi run -e parquet history-experiment --synthetic-repeats 32 \
  --output tmp/history-experiment-complete \
  tmp/history-input-final/freetype tmp/history-input-final/ninja \
  tmp/history-input-final/pywavelets-2 tmp/history-input-final/pyzmq-2 tmp/history-input-final/scipy
```

Choose a fresh output directory for each experiment.

Inputs are normalized archives produced by `build-anatomy save`; no build or
network access occurs. The command writes both Parquet (Zstandard) and compressed
JSONL (gzip level 6) containing **exactly the same projected rows and columns**.
It checks full readback and selected-column query parity, and writes
`benchmark.json` and `query-examples.json`. The latter demonstrates one target's
work history and wheel-member bytes grouped by run, without reading actions.
Synthetic repetitions keep source revisions, vary attempt IDs/timestamps, and
include failed attempts and configuration changes. They are marked synthetic.
Repeated imports of identical run IDs are deduplicated; conflicting observations
under one ID fail. Reanalysis never produces an extra measurement.

One local run on this four-CPU aarch64 container used existing FreeType, Ninja,
PyWavelets, PyZMQ and SciPy builds plus 32 synthetic repetitions (37 runs total).
No new upstream compilation was performed. Results below include encoding/I/O
for writes; selected-column reads include decoding. These are single warm local
measurements, not benchmark distributions or CI thresholds.

| Table | Rows | Parquet bytes | gzip JSONL bytes | Write ms (Parquet / JSONL) | Selected read ms (Parquet / JSONL) |
| --- | ---: | ---: | ---: | ---: | ---: |
| Runs | 37 | 8,002 | 2,012 | 8.7 / 0.8 | 15.8 / 0.4 |
| Targets | 422 | 11,797 | 9,292 | 3.0 / 2.1 | 0.9 / 1.2 |
| Artifacts | 7,067 | 44,197 | 116,036 | 3.8 / 23.2 | 1.9 / 9.7 |

Parquet's overhead dominates the small tables. Repeated synthetic metadata is
unusually compressible, and first-use library costs affect these timings. This
supports an optional experiment, not a mandatory storage migration. Measure a
larger real history before adopting a production layout. Prefer immutable batches
if later retained in Git; partitioning, retention and scheduling belong in the
future consumer repository. A future section table can join on run/artifact IDs
and retain artifact stage; full symbols, actions and Bloaty exports remain out of
scope. BenchX is not a dependency.

# Comparison policies

`comparisons.eligibility()` supports versioned source, toolchain, configuration
and binary-size policies. Each declares its varying axis and required context.
Two unknown values never establish comparability. CPU changes invalidate timing
eligibility but need not invalidate size comparisons. Incomplete resource coverage
or incompatible capture methods suppress CPU/RSS flags explicitly. The existing
showcase policy retains its stricter same-workflow/attempt checks; cached PR
baselines retain their approximate labels and independent freshness/trust gates.

`compare_runs()` returns eligibility, matched, unmatched and ambiguous records.
Target identities include project/subproject, kind, logical name and output
variants. Actions include source inputs, tool/language and a compile-configuration
fingerprint when available. Opaque response-file settings remain unknown. Python
ABI normalization is opt-in. Inclusive target work overlaps and must not be added
across matched targets. Per-run summaries count executions only once.
