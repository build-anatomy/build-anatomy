# Timing and parallelism

Which work actually holds up completion? Start with the final tail and the
dependency chain, not just the longest compilation.

<figure class="manual-figure">
  <object class="diagram-wide" data="../../assets/diagrams/critical-path.svg" type="image/svg+xml" aria-label="Illustrative critical path and elapsed time"><a href="../assets/diagrams/critical-path.svg">Illustrative critical path and elapsed time</a></object>
  <object class="diagram-narrow" data="../../assets/diagrams/critical-path-narrow.svg" type="image/svg+xml" aria-label="Illustrative critical path and elapsed time"><a href="../assets/diagrams/critical-path-narrow.svg">Illustrative critical path and elapsed time</a></object>
  <figcaption>Illustrative two-worker schedule: the dashed outline identifies right → combine. Elapsed time is 4 s; summed command work is 6 s. These values are not compiler CPU measurements. <a href="../assets/diagrams/critical-path.svg">Open full-size diagram</a>.</figcaption>
</figure>

The **Critical path & parallelism** page combines two distinct analyses:

- **Observed scheduling:** elapsed time, total command-seconds, average/peak
  concurrent Ninja jobs, an interactive activity chart, and an end-of-build tail.
- **Dependency model:** the longest weighted path, membership in any critical
  path, earliest/latest modeled starts, and scheduling slack. Multi-output
  commands count once; phony aliases retain ordering without adding work.

The chart highlights one model-critical path at its *observed* execution times.
Hover or use the keyboard-accessible time slider to inspect active jobs; select
a path segment to find its command metrics. A shortlist combines that path with
long commands, tail contributors and large observed start gaps. The complete
command metrics and activity intervals are retained in `parallelism.json`.

## Record the worker limit

Ninja logs do not record the configured parallelism. If the measured invocation
used an explicit limit, annotate the report without changing the build:

```bash
build-anatomy report /path/to/builddir --ninja-jobs 8
```

Explicit `-j` options from a directly captured Ninja command are also recognized.
Otherwise the configured limit is shown as unknown; neither CPU count nor
observed peak jobs is substituted. `--ninja-jobs 0` denotes unlimited jobs.
The tail is the final uninterrupted interval at or below half the configured
limit, or half the observed peak when no finite limit is known (rounded down,
minimum one job).

## Understand the model

The dependency-only bound holds measured command durations fixed. It includes
explicit, implicit, order-only, available dyndep and compiler-discovered
dependencies; validations do not order their requesting command. Unmeasured
prerequisites have zero model duration.
Pools are reported separately and do not become dependency edges. Jobserver
limits, CPU/memory contention and internally threaded tools are not simulated.
Worker-count bounds use `max(critical path, total work / job slots)`; they are
not predicted runtimes. Noncritical work can still matter in a worker-limited
build, and tied critical paths can limit gains from optimizing one command.

## Keep dependency evidence

Reports collect compiler-discovered dependencies with `ninja -t deps` (no build
commands are run). Keep Ninja on `PATH`, or set `NINJA` to its executable path.
Generate the report before cleaning objects: Ninja marks records for missing
outputs as stale. CI captures this information immediately after the build and
retains `compiler-deps.json` in the downloadable data artifact. Live analysis reads the dependency database; producers may retain the snapshot
for replay. A snapshot is reused after object cleanup only
when its build log and manifests still match. Only generated-file dependencies
add command edges; all headers remain recorded in the snapshot. The report
warns about missing or stale records for commands relevant to this build, and
about standalone `depfile` rules without `deps` (not exposed by `ninja -t deps`).

Observed start gaps measure time after *known* prerequisites finished. They
are neither model slack nor necessarily avoidable scheduling delays; overlapping
gaps must not be summed. Use a fresh build log: invocation selection is heuristic,
and compacted logs can mix runs. Cycles, repeated outputs and dependency timing
contradictions suppress model metrics while retaining observed concurrency.
Partial/failed logs describe only completed commands, not the remaining work.

## Work, wall time and compiler CPU

Summed command duration can exceed elapsed time because commands overlap.
Average concurrent jobs is total command-seconds divided by the observed span.
Compiler CPU is separately captured user plus system time, not elapsed time and
not necessarily one core per Ninja job. A multithreaded linker can use many cores.

The Summary timeline links a `trace.json` download for [Perfetto](https://ui.perfetto.dev/).
The SVG preview is a convenient overview; use the trace for detailed inspection.
Summary bars identify metrics (time, memory, size), not warning thresholds.
Sort columns by clicking their headings; missing values stay last.

See it in the [native report]({{native_example}}). Start with a long tail or a
serial generator, then verify whether an optimization changes observed elapsed
time. A critical path alone cannot predict the benefit of doubling cores.
