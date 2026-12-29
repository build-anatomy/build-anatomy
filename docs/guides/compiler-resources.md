# Compiler CPU and memory

On Linux, run a **fresh build** through `capture`, then pass the records directory
to `report`. For example, inside an environment providing the compilers:

```bash
build-anatomy capture --output "$PWD/resources" \
  --cc gcc --cxx g++ --fc gfortran \
  -- python -m pip install . --no-cache-dir -Cbuild-dir="$PWD/builddir" -v
build-anatomy report builddir --resources resources
```

The **Command timings** tables show duration, CPU time, then peak RSS.
Click a column heading to sort all targets by that metric. Missing
measurements show as `—`, with coverage reported explicitly.

## Choose the actual compiler commands

Compiler options accept command strings, including arguments and existing
launchers, for example `--cxx 'ccache g++'`. Omit an option to use the corresponding
`CC`, `CXX`, or `FC` environment variable; unset languages are not instrumented.
Names are resolved on the active `PATH`, so conda-forge's prefixed names work
without special handling. Disable compiler caches when comparing compilation
cost: a cache hit measures retrieval, not compilation. Only explicitly configured
compiler commands are wrapped; generators and direct `ar`/`ld` commands are not.

The launcher is independent of the build environment's Python packages, including
pip build isolation. Activate the compiler environment **before** running capture;
shell expansion of `"$CC"` outside `pixi run` would read the outer environment.

## No CPU or memory in the report?

First check that the report received `--resources` and that the configured build
actually used the wrappers. Meson selects compilers during setup. Existing build
directories keep their old compiler commands, so changing environment variables is insufficient. Capture
can also write `resources/native.ini` with `capture --native-file resources/native.ini`;
if you select compilers through machine files, explicitly pass this file last
with `meson setup --native-file ...`, or
pip's `-Csetup-args=--native-file=/absolute/path/resources/native.ini`. Supply the
desired compiler commands to capture rather than asking it to infer an existing
toolchain. The optional native-file export rejects arguments containing
apostrophes or newlines; use the environment-variable interface in those cases.
Cross-compilation toolchain files are not automatically rewritten.

## What gets recorded

Each capture requires a new records directory. It contains a manifest (compiler
commands, flags, build command and status) and one JSON record per invocation,
including failed commands and configuration probes. Compiler stdout, stderr,
exit codes and termination signals are preserved. Response files are read before
Ninja removes them; GCC/Clang-style `-o` outputs are matched to Ninja targets.
Keep the original build tree when generating the report: output size and mtime
are checked to reject measurements from outputs that have since been rebuilt.
Invocations outside the capture's lifetime are excluded, even if a subsequent
build still uses its launchers. Failed and unmatched records remain available for
inspection but are not assigned to successful Ninja targets.

## Interpret the measurements

Linux `wait4()` supplies user/system CPU time and peak
resident memory, including reaped compiler descendants such as `cc1plus`. Peak
RSS is the largest individual process peak, **not** a simultaneous process-tree
sum; parallel LTO linking can consume more in total. Measurements exclude the
Python launcher's own CPU time and memory. Multi-output commands are counted once.
Capture currently supports Linux; timing-only analysis and reading captured
reports remain available on other platforms.

!!! warning "Peak RSS is not total build memory"

    Two commands with 1 GiB process peaks do not establish a 2 GiB simultaneous
    peak. Their peaks may occur at different times, and parallel child processes
    may consume more in total than the recorded individual high-water mark.

Next: compare [work and elapsed time](../analysis/timing-and-parallelism.md),
or [save the accepted observations](portable-archives.md) before cleaning outputs.
