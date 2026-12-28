# Portable data implementation

The core v1 contract is versioned independently of the Python release. JSON Schemas
are packaged resources; codecs are explicit Python dataclasses, not generated
classes. Stable core records reject unknown fields. Backend extension keys have
`namespace/version` identities; unknown extension payloads never supply core
measurements implicitly.

## Ownership mapping

| Existing input | New owner |
| --- | --- |
| Driver/CI source, platform and verified flags | BuildRun context |
| Ninja log rows, captured CPU/RSS and accepted matches | Executions and resource observations |
| Meson/CMake introspection and install rules | Configured targets and artifact relationships |
| Filesystem stat, ZIP directory and symbol probes | Artifact observations, collected before cleanup |
| Report totals, header exposure, impact and critical path | BuildAnalysis |
| Titles, URLs, slugs, SVG and output directory | Presentation |
| Artifact trust, GitHub branches and retention | CI publisher |

A run ID identifies a measurement attempt, independently of its source and
configuration. A reread or rerender does not create another attempt. The analyzer
machine, executing build machine and output machine are separate: Meson's build
machine executes the build, its host runs the output; GNU target additionally
matters for toolchain-producing cross builds. Unknown output context is not
filled from the analyzer platform.

Durations use integer nanoseconds with their original clock/resolution;
bytes are integers, unknown quantities null, and UTC timestamps are absolute.
Public context is an allowlist, not a copy of raw compiler commands or environment.

## Verification record

1. Context schemas/codecs and safe baseline verification: model and package writer
   regression tests; ordinary unit and type checks. Installed-schema coverage is
   checked by the distribution inventory suite.

Stage 2 verification: normalized execution IDs preserve multi-output commands
and repeated executions; accepted resource associations survive deleted outputs,
while raw reimports still reject stale signatures. Nested timing scopes do not
inflate totals, and missing measurements remain null. Focused capture/model tests,
full suite (627 passed, 15 skipped), lint, formatting and type checks passed.

Stage 3 introduces schema-validated configured targets and artifacts. Build-output
sizes, ZIP compressed member bytes, unpacked member bytes and actual wheel bytes
are separate observations. Build outputs sharing an inode carry an alias ID;
per-target totals deduplicate aliases. Transformations require exact install
metadata. Unknown mappings stay unknown; matching basenames are insufficient.
Artifact extensions can carry stage-specific analyses such as Bloaty sections
(file and VM bytes); the test payload is synthetic and invokes no external tool.
Native and Python projections accept saved sizes. Tests cover original sizes after
cleanup, aliases, duplicate basenames, missing outputs, exact installs and stripped
wheel members. Focused tests (30), lint, formatting and type checks passed.

Portable archive workflow (stage 4):

```sh
build-anatomy save --build-dir BUILD --resources RESOURCES --wheel PACKAGE.whl --output RUN
build-anatomy validate RUN
build-anatomy analyze --run RUN
build-anatomy graph --run RUN --format dot
build-anatomy report --run RUN -o REPORT
```

`--resources` and `--wheel` are optional. Save before cleaning outputs. Python
callers use `pipeline.read_inputs()`, `storage.archive.save(snapshot.run, path)`,
`pipeline.read_run(path)`, `pipeline.analyze()` and `pipeline.render()`.

An archive contains `run.json`, `summary.json`, five compressed record collections
(actions, resources, dependencies, targets, artifacts) and `extensions.jsonl.gz`.
The latter stores versioned parsed backend observations, compiler settings,
discovered headers and optional binary inspection results. It contains no binaries.
The inventory records schemas, encodings, counts and SHA256 digests. The canonical
observation fingerprint excludes derived summaries and archive compression.
Archives are private: compiler arguments and recorded roots can contain sensitive
paths. Public comparison exports are separate. Optional `evidence/` and `analyses/`
are not consulted by core validation or replay. Embedded compiler time traces
require optional original evidence; the Ninja executor timeline does not.

Writes stage into a new directory before rename; existing destinations are never
overwritten. Validation uses packaged schemas offline, rejects unknown versions,
checks reciprocal resource associations and graph/artifact references, and guards
JSONL decompression (64 MiB per line, 512 MiB per collection). It never executes
archive commands or follows inventory symlinks. Partial runs retain null timings,
sizes and CPU values. Importing raw evidence again is a new import attempt; saving
and loading an existing normalized run preserves its identity.

Stage 4 verification: existing FreeType, Ninja, PyWavelets and PyZMQ builds passed
semantic replay with original-file access denied, covering metrics, headers,
parallelism, diagnostics and wheel attribution. Archive sizes for these small
builds were 29,611; 49,927; 26,392; and 16,218 bytes, respectively (before the final
fingerprint implementation; equal-length digests do not change these sizes).
Offline native Meson/CMake and scikit-build-core fixtures also delete their build
outputs and compare saved observations. No additional upstream build was run.
Tests exercise corrupt checksums, truncated records, versions, counts, references,
run identity, partial data and failed atomic writes.


Stage 5 separates domain `BuildAnalysis` from the presentation adapter. Use
`pipeline.derive(snapshot)` without HTML; `pipeline.analyze(snapshot)` adapts those
results for the existing report API. Analysis carries its definition version,
input run ID and observation fingerprint, without creating a measurement attempt.

The public contract is now a bounded `summary.json` and separately versioned
`comparison-details.json`. The summary binds details by run ID, source revision
and digest. Context is allowlisted; detailed raw compiler commands and private
absolute paths are excluded. There is no old-format reader, converter, fallback
URL or dual writer. Existing specialized report exports remain available.

After merge, maintainers should manually run the full showcase refresh once,
then check all 24 release/dev slots (12 projects) and their comparison links.
Retained older HTML is display-only until refreshed. Missing comparison data
suppresses release/dev comparisons; cached PR baselines report an explicit
unavailable reason and show head-only measurements. Malformed or mismatched new
pairs are rejected. The workflow trust gates, seven-day baseline limit, verified
release flags, architecture/profile checks and same-workflow comparison rules
remain in force. Assembly-only and partial refreshes remain compilation-free.
No hosted refresh or live publication was performed during implementation.


Stage 6 adds versioned comparison policies, conservative matching and the optional
Parquet projection. The experiment and its reproducible command/results are in
[history-experiment.md](history-experiment.md). Unknown compilation variants are
unmatched, not assumed equal. Capture signatures and accepted-match evidence stay
in resource observations; parsed backend payloads are validated offline too.
A captured build-command interval, when available, supplies end-to-end duration
with its own clock/scope, separately from executor elapsed time. Source-resolution
dates are never substituted for a measurement timestamp.

Final verification across the series: unit suite, lint, formatting and Pyrefly;
optional Arrow round trips; native Meson/CMake and scikit-build-core build/replay
smokes; 34 browser tests; actionlint and offline zizmor; clean Python 3.11 wheel
and sdist installs. Distribution checks validate installed schemas without Arrow,
then save, delete the original fixture, validate, analyze and render its archive.
The four existing real upstream builds passed semantic replay with original access
denied. Existing local SciPy data was included in the projection experiment;
no SciPy build, hosted CI run or publication was triggered.

Raw archives retain their signature-checking limitations. Normalized replay keeps
observed sizes/associations, but cannot recover a size or timing absent at capture.
Nested compiler time traces and unobserved stripping/repair transformations remain
optional evidence rather than inferred measurements. The maintainer's one-time
24-slot showcase refresh and hosted trusted-publisher exercise remain rollout work.

Final archive footprints with capture evidence: FreeType 31,544 bytes; Ninja
51,727; PyWavelets 27,716; PyZMQ 16,765; existing local SciPy 953,463. These are
normalized observations, not wheels or raw evidence. A local replay example is
`tmp/data-model-example/site/index.html`; its input is
`tmp/history-input-final/freetype`. Experiment artifacts are in
`tmp/history-experiment-complete/`.
