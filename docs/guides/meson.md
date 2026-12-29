# Native Meson builds

Build a native Meson project and open a report of its targets, dependencies and
compiler settings. Install Meson, Ninja, a suitable compiler and the project's
native libraries in your build environment first.

Already have a completed build? Use
[Inspect an existing build](existing-builds.md); no configuration is needed.

## Configure, build and report

Choose new build and run directories:

```bash
build-anatomy build /path/to/source \
  --profile meson --build-dir /tmp/probe-build --output-dir /tmp/probe-run
```

Open **`/tmp/probe-run/report/site/index.html`**. The default is a release build
with Ninja's default parallelism. Repeat `--setup-arg=-Dname=value` for Meson
options and `--target NAME` to select targets. `--jobs N` is optional; zero means
unlimited jobs.

## Add CPU and memory measurements

On Linux, add `--capture --cc cc --cxx c++`, plus `--fc gfortran` if needed.
Use your actual compiler names or absolute paths; conda-forge's prefixed names
are supported. The corresponding `CC`, `CXX` and `FC` environment variables are
also accepted. Omit capture for timing-only builds, including on macOS.

Capture covers setup and compilation. Its generated native file gives captured
compiler selections precedence over user native files. Cross-file compiler
capture is unsupported; see [compiler capture](compiler-resources.md).

!!! warning "Configure a fresh tree for capture"

    An existing Meson build retains its configured compiler commands. Changing
    environment variables alone does not instrument it. Use a new build tree.

## Check the result or a failure

Build output streams to the terminal and is retained in `setup.log` and
`compile.log`. If configuration or compilation fails, read those logs in the run
directory. Failed-build metadata is retained without successful report metrics;
fix the toolchain or project settings and retry with new directories.

The run directory contains provenance, optional resources, the report and a
`data/build` snapshot. The snapshot retains nested Ninja manifests, Meson
introspection, compilation commands and discovered dependencies, but excludes
object files. Public summary and comparison data retain measured results;
[save a normalized archive](portable-archives.md) for portable reanalysis.

??? info "Selecting a native or Python view of an existing tree"

    Auto detection uses Python ABI filenames, installation destinations and
    supplied wheel evidence. An installed `.so` alone does not prove that a
    file is a Python extension. Explicit `--profile meson` keeps modules native;
    `--profile meson-python` also permits legacy untagged extension filenames.
    Neither override configures Meson or runs a Python backend.

Next: inspect [targets and settings](../analysis/targets-and-settings.md), or
[build a Python wheel](meson-python.md).
