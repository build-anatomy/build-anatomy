# Native Meson builds

An existing native build uses the same report command, without configuring,
rebuilding or installing the project:

```bash
build-anatomy report /path/to/meson-build
# Explicit selection for ambiguous projects:
build-anatomy report /path/to/meson-build --profile meson
build-anatomy report /path/to/python-build --profile meson-python
```

Automatic detection uses Python ABI filenames, installation destinations and
supplied wheel evidence. An installed `.so` alone is not proof of a Python
extension. Explicit `meson` mode keeps all modules native; explicit
`meson-python` also permits legacy untagged extension filenames. Profile and build
system are separate: neither override configures Meson or runs a Python backend.

Read [Targets and settings](../analysis/targets-and-settings.md) to interpret
shared work and output size.

### Configure, capture and report in one command

To configure and build a project as well as analyze it, install Meson or CMake,
Ninja and a suitable compiler in your build environment. Then run:

```bash
build-anatomy build /path/to/source \
  --profile meson --build-dir /tmp/probe-build --output-dir /tmp/probe-run \
  --capture --cc cc --cxx c++
# Open /tmp/probe-run/report/site/index.html
```

Both directories must be new. For CMake, use separate build and run directories.
The default is a release build, with Ninja's default parallelism. Repeat
`--setup-arg=-Dname=value` for setup options and `--target NAME` to select targets;
`--jobs N` is optional, with zero meaning unlimited. Compiler commands may be
prefixed or absolute paths, including conda-forge compiler names. Capture requires
explicit `--cc`/`--cxx`/`--fc` or the corresponding `CC`/`CXX`/`FC` environment
variables. It covers both setup and compilation; the generated native file gives
captured compiler selections precedence over user native files. Cross-file compiler
capture is currently unsupported. Omit `--capture` for timing-only builds,
including on macOS.

Normal build output is streamed and retained in `setup.log` and `compile.log`.
The run directory also holds provenance, optional resources, the report and a
`data/build` snapshot for reanalysis. This snapshot includes nested Ninja manifests,
Meson introspection or CMake File API replies and cache, compilation commands
and discovered dependencies; object files
are excluded. Failures preserve logs and failed-build metadata without successful
report metrics. Captured resource records retain their original provenance;
`summary.json` and `comparison-details.json` preserves the measured results even after build cleanup.
