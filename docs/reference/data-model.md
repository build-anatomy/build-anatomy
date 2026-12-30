# Data model and schemas

The v1 data contract is versioned independently of the Python package. Core
records are explicit Python dataclasses validated by packaged JSON Schemas.
Unknown core fields/versions are rejected. Backend extension keys have
`namespace/version` identities; unknown extensions remain opaque and never
silently become core measurements.

## Ownership and identity

| Observation or result | Owner |
| --- | --- |
| Source, platform, configuration and measurement context | BuildRun |
| Ninja executions and accepted compiler associations | Actions and resources |
| Explicit, implicit, discovered and ordering inputs | Dependencies |
| Meson/CMake configuration and install rules | Targets |
| Filesystem/ZIP sizes and exact relationships | Artifacts |
| Totals, header exposure, impact and critical path | BuildAnalysis |
| Titles, URLs, slugs, SVG and layout | Presentation |
| GitHub artifact trust and retention | Publisher |

A run ID identifies a measurement attempt, independently of source/configuration.
Loading and rerendering preserves it. A new raw import is another attempt.
Analyzer machine, build machine and output machine are distinct; unknown output
context is never filled from the analyzer's platform.

Durations use integer nanoseconds with their original clock and resolution;
bytes use integers, unknown quantities are null, and absolute timestamps are UTC.
An action represents one execution with all its outputs. Resource data preserves
scope and accepted-match evidence; nested timing scopes do not inflate totals.
Artifact aliases prevent duplicate physical files from inflating target totals.
Build-tree, wheel-compressed and unpacked bytes remain separate observations.

## Archive layout

A normalized archive contains `run.json`, `summary.json`, compressed record
collections for actions/resources/dependencies/targets/artifacts, and
`extensions.jsonl.gz`. Extensions retain parsed backend metadata, compiler
settings and dependency observations. The archive contains no built binaries.
The inventory records schemas, encodings, counts and SHA256 digests.

Writes stage into a new directory before rename; existing destinations are never
overwritten. Validation checks schemas, checksums, references and reciprocal
resource associations offline, rejects inventory symlinks, and bounds JSONL
records to 64 MiB per line and 512 MiB per collection. It never executes stored
commands. Optional `evidence/` and `analyses/` are not consulted by core replay.
The observation fingerprint excludes derived summaries and compression choices.

## Public comparison data

Public exports are a bounded `summary.json` plus separately versioned
`comparison-details.json`. The summary binds details by run ID, source revision
and digest. Context is allowlisted; raw compiler arguments and private absolute
paths are not copied wholesale. Both files are required for comparisons.
HTML/settings downloads still deserve a privacy review before publication.

Use `pipeline.read_inputs()` to collect, `storage.archive.save()` to save,
`pipeline.read_run()` to load, `pipeline.derive()` for domain analysis, and
`pipeline.analyze()`/`render()` for presentation. Readers never configure projects.

## Schema sources

Browse the [versioned v1 schemas](https://github.com/build-anatomy/build-anatomy/tree/main/src/build_anatomy/schemas/v1)
and [models](https://github.com/build-anatomy/build-anatomy/tree/main/src/build_anatomy/model).
Schemas ship with the installed package and validation does not fetch remote
references. No public schema-hosting endpoint is promised.

The optional [Parquet projection](parquet.md) is an experiment over normalized
archives, not a hosted history service or a replacement for canonical records.

## Optional ELF evidence

[Bloaty capture](../guides/binary-sizes.md) adds versioned artifact extensions:
`build-anatomy.bloaty.sections/1` and, when requested,
`build-anatomy.bloaty.symbols/1`. Build outputs also retain
`build-anatomy.bloaty.compileunits/1` for source-file attribution or its unavailability.
Results include tool identity, normalized options,
input digest/length, ELF class/machine, status and integer file/VM rows.
Enrichment changes archive checksums but preserves the run ID and core observation
digest. Unknown extension versions remain opaque.

Standalone wheels use separate `build-anatomy.wheel-bloaty` sidecars bound to the
wheel digest and exact inventory. The `build-anatomy.wheel-bloaty-comparison`
export retains source snapshots/evidence and validated section deltas. Both have
schema version 1. Ordinary wheel snapshots and public cross-build comparison
payloads do not embed these optional results.
