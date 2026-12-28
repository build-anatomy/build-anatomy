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
