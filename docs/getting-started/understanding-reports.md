# Understanding reports

Start with the question you want the build to answer.

| Question | Report page | What to inspect |
| --- | --- | --- |
| Which commands are expensive? | Command timings | Duration; CPU and peak RSS when captured |
| What keeps the build running? | Critical path & parallelism | Final tail, dependency model and observed activity |
| Where is work shared? | Build targets | Own work versus Including prerequisites |
| What makes the wheel large? | Package Size | Large binaries, tests, Python code and data |
| What would a header change rebuild? | Header dependencies | Affected commands and coverage |
| Is work repeated unnecessarily? | Build diagnostics | Consumers, compiler settings and evidence |

Use the [quickstart's file-generation example](quickstart.md#no-build-directory-yet)
to explore a real report with three measured commands. Exact times vary with
your machine. The example's `build.ninja` and `work.py` are its complete provenance.

<figure class="manual-figure">
  <object class="diagram-wide" data="../../assets/diagrams/quickstart.svg" type="image/svg+xml" aria-label="Quickstart dependencies beside a two-worker schedule"><a href="../assets/diagrams/quickstart.svg">Quickstart dependencies beside a two-worker schedule</a></object>
  <object class="diagram-narrow" data="../../assets/diagrams/quickstart-narrow.svg" type="image/svg+xml" aria-label="Quickstart dependencies beside a two-worker schedule"><a href="../assets/diagrams/quickstart-narrow.svg">Quickstart dependencies beside a two-worker schedule</a></object>
  <figcaption>Teaching values, not measurements: left takes 2 s, right 3 s, and combine 1 s. The shipped example has these dependencies; your measured durations will differ. <a href="../assets/diagrams/quickstart.svg">Open full-size diagram</a>.</figcaption>
</figure>

## Walk through the small example

1. Open **Command timings**. There are two file-generation commands and one
   combine command. Sort by duration to see which took longest in your run.
   These durations include process startup; they are not Python function timings.
2. Open **Dependencies**. `bundle.txt` depends on `left.txt` and `right.txt`.
   When Graphviz is installed the diagram makes that ordering visible. The two
   inputs can be generated concurrently; the combine step must wait for both.
3. Open **Critical path & parallelism**. Compare the observed activity with the
   dependency model. This tiny build is dominated by startup and scheduling,
   so increasing worker count is not evidence of a useful optimization.

The example has no compiler capture or Meson/CMake target metadata. Missing CPU,
RSS and configured-target pages are expected; they are not zero measurements.

!!! info "Six seconds of work can finish in four seconds"

    In the illustration, left (2 s) and right (3 s) start together. Combine (1 s)
    waits until right finishes at 3 s, then ends at 4 s. Adding command durations
    gives 6 s of work; overlap makes elapsed time shorter.

## Move on to a compiled project

In the [native Ninja report]({{native_example}}), use **Build targets** to compare
libraries and executables. **Own work** excludes prerequisite targets;
**Including prerequisites** counts the union of their commands. Shared work
appears under multiple consumers, so never sum inclusive rows.

In the [SciPy report]({{python_example}}), use **Extension modules** to find large
extensions and **Package Size** to distinguish wheel download bytes from unpacked
contents. **Header dependencies** identifies potential rebuild work, not the time
spent parsing each header. **Build diagnostics** offers findings to investigate,
not proof that an intentional duplicate or development file is a bug.

## Keep the measurements separate

| Measurement | What it answers |
| --- | --- |
| Elapsed time | How long did the selected Ninja execution span last? |
| Summed command duration | How much work overlapped across workers? |
| Compiler CPU | How much measured user/system CPU did captured invocations use? |
| Peak process RSS | Which invocation had the largest individual process peak? |
| Output size | How large were observed build files? |

A ten-second command overlapping other work need not add ten seconds to the
build. RSS is not total machine memory or the sum of an LTO process tree. Missing
measurements remain unknown. Compare equivalent compilers, options and machines;
a single pair of runs cannot establish a small performance improvement.

[Return to the live catalog]({{home}}).

Next: [timing and parallelism](../analysis/timing-and-parallelism.md),
[targets and settings](../analysis/targets-and-settings.md), or
[header exposure](../analysis/headers-and-impact.md).
