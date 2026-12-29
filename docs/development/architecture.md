# Architecture

The local CLI and both Python CI controllers share a pipeline: read inputs,
construct a snapshot, analyze, serialize metrics, and optionally render a site.
Metrics do not require Zensical or Graphviz execution. Configuration is resolved
by callers; CI does not start loading configuration from analyzed checkouts.

The Meson and CMake readers own saved semantic metadata; Ninja owns commands, scheduling and
invalidation. Header exposure and PR impact exclude order-only invalidation edges,
while inclusive work and critical-path analysis retain scheduling prerequisites.
Python extension attribution and wheel analysis are optional layers.
`drivers.wheel.build_wheel` is shared by the local CLI and Python catalog.
Packaging is independent of build-system detection: `cmake` stays native, while
`scikit-build-core` adds Python attribution using exact install rules and wheel
membership. Native MODULE libraries alone are not extension evidence.


<figure class="manual-figure">
  <object class="diagram-wide" data="../../assets/diagrams/architecture.svg" type="image/svg+xml" aria-label="Collection, archive replay, analysis and consumers"><a href="../assets/diagrams/architecture.svg">Collection, archive replay, analysis and consumers</a></object>
  <object class="diagram-narrow" data="../../assets/diagrams/architecture-narrow.svg" type="image/svg+xml" aria-label="Collection, archive replay, analysis and consumers"><a href="../assets/diagrams/architecture-narrow.svg">Collection, archive replay, analysis and consumers</a></object>
  <figcaption>Readers collect observations; drivers run builds. Saved and live observations reach the same analysis. Parquet projects archive records directly. <a href="../assets/diagrams/architecture.svg">Open full-size diagram</a>.</figcaption>
</figure>

## Ownership

The core owns build-system readers, drivers, capture, normalized archives,
analysis, the manual and real integration checks. The showcase owns project
recipes, release/dev selection, PR jobs and final catalog assembly.
