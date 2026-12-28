# Portable data implementation

The v1 contract is experimental through the archive/replay stages. JSON Schemas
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

Durations will use integer nanoseconds with their original clock/resolution;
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
