# Header dependencies and PR impact

Why does changing one header rebuild so much of the project?

## A rebuild-exposure example

Suppose a header reaches two compilation commands lasting 30 s and 20 s.
Its associated work is 50 command-seconds. Another header reaching the same two
commands does not make the component total 100 s: the component counts their
union once. A downstream link may also need to rerun.

!!! info "Rebuild exposure is not header parsing time"

    Those 50 command-seconds cover the whole affected compilations. They do not
    measure how much time the compiler spent reading this header. That requires
    compiler instrumentation.

The **Header dependencies** overview summarizes components, separated into external
dependencies, subprojects/vendored libraries, project directories, and the system
toolchain. Each component links to its own page with searchable, sortable headers
and affected compilation units. CPython and toolchain header lists are initially
collapsed. Reports work offline; `header-exposure.json` contains all records.

Recognized libraries (including Pythran and UNU.RAN) get named groups. For project
code, shallow source directories provide an initial grouping without assuming
semantic ownership. Automatic groups with fewer than five headers, and otherwise
unrecognized headers, go into **Other**. Counts and costs include all of them.

Customize these groups with [build_anatomy.toml](../reference/configuration.md).

This is **rebuild exposure**, not time spent processing a header. Every affected
command contributes its whole measured cost; actual header processing cost would
require compiler instrumentation. Group totals for Boost, Eigen, pybind11,
nanobind, NumPy's C API and recognized vendored libraries use the union of affected
commands, so multiple headers do not multiply a dependency's work. Groups still
overlap with one another and must not be added together. Classification is based
on paths, not package-manager metadata.

The invalidation model follows explicit, implicit and discovered inputs, including
paths through generated files and shared libraries. Order-only dependencies and
validations do not invalidate outputs. A generator leaving an output unchanged
can stop downstream rebuilding with Ninja's `restat`; associated durations are
not predictions of elapsed rebuild time. Units are native object or precompiled
header commands. Multi-output commands count once; separate compilations of the
same source count separately. See **Build diagnostics** for their flag differences,
including SIMD variants.

No new build step or instrumentation is required for fan-out and duration. Keep
`.ninja_deps` and the built outputs available when first generating the report,
or retain the matching `compiler-deps.json` snapshot captured by CI. Missing,
stale and unsupported standalone depfile records are explicitly marked partial;
CPU subtotals show measurement coverage. Discovered input lists are transitive,
so they do not reveal which header directly included another.

PR comparisons also show newly observed and removed header-to-compilation edges
when both reports have this feature. Older cached baselines need regenerating.
These are observations, not proof of PR causality: source/output renaming and
changes to dependencies or the build environment can also change the counts.

## PR impact and focused comparisons

PR comparisons capture the exact merge-base-to-head Git file diff and use the
recorded build graphs from **both revisions** to select affected commands and
extensions. Deleted generators, removed targets and renamed files remain visible.
The focused view ranks commands by absolute measured CPU-time change (falling
back to duration when CPU is unavailable), shows absolute and percentage changes,
and provides changed-file evidence for each selected row. Change columns sort by
magnitude, so improvements and regressions are both easy to find. Whole-build
metrics remain visible; the complete target tables are expandable below them.

Every report exports `impact-index.json`: repository-relative source inputs,
commands with all their outputs, and command dependencies. It includes valid
compiler-discovered headers and available Ninja dyndeps, follows generators,
archives and links, and excludes order-only edges and validations. Multi-output
commands count once. The index is also retained in CI metrics so a cached main
baseline can be queried for any later PR without another build. `impact.json` in
the comparison records the selection, changed-file evidence and coverage notes.

Build configuration is a separate kind of evidence. A changed Meson definition
selects the targets defined there, their prerequisites and consumers as possible
effects. This scope is approximate: Meson variables can affect other directories.
Unscoped build configuration changes conservatively select the entire graph.
An edit to any build definition does **not** automatically propagate through
Meson's regeneration rule to every command. Missing include records, source roots
or old indexes are reported; unavailable comparisons keep the complete view.

This mapping is a foundation for test selection, **not a test selector**. Files
without a recorded native-build consumer are listed, not declared unaffected.
Python imports, runtime data, tests and module-to-test dependencies require
additional models. Even a selected target's timing change can be noise or an
environment effect; the selection explains relevance, not causality.

Next: inspect [repeated compilations](diagnostics.md) or
[customize component grouping](../reference/configuration.md).
