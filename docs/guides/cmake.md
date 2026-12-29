# Native CMake builds

Build a CMake project with **single-configuration Ninja**, then inspect its
executables, libraries and compiler settings. Install CMake, Ninja, compilers
and the project's native libraries before running the command.

**Ninja Multi-Config**, Make, Xcode and Visual Studio generators are unsupported.
For a completed tree, use [Inspect an existing build](existing-builds.md).

## Configure, build and report

Use separate, new build and run directories:

```bash
build-anatomy build /path/to/source \
  --profile cmake --build-dir /tmp/cmake-build --output-dir /tmp/cmake-run
```

Open **`/tmp/cmake-run/report/site/index.html`**. CMake defaults to `Release`,
exports `compile_commands.json` and uses Ninja's default parallelism. Repeat
`--setup-arg=-DNAME[:TYPE]=VALUE` for cache settings.

For Linux CPU/RSS capture, add `--capture --cc cc --cxx c++`, using your compiler
names. Use `--fc` for Fortran, or the corresponding compiler environment variables.
Generator, directory, toolchain-file and compiler/launcher overrides through
`--setup-arg` are rejected; select compilers with the dedicated options.

## Missing target metadata in an existing build?

Managed builds prepare File API queries before configuration. For a build you
manage yourself, create the query files **before its next configure**:

```bash
mkdir -p build/.cmake/api/v1/query/client-build-anatomy
touch build/.cmake/api/v1/query/client-build-anatomy/codemodel-v2
touch build/.cmake/api/v1/query/client-build-anatomy/cache-v2
touch build/.cmake/api/v1/query/client-build-anatomy/toolchains-v1
```

Run your project's normal CMake configuration and build, then regenerate the
report. Analysis never invokes CMake or creates queries to fill gaps. Without
replies, Ninja timing, graph, resource and dependency analysis remain available,
with an explicit metadata coverage note. Other File API clients are accepted;
only the current reply generation is read.

Keep `.cmake/api/v1/reply/`, `CMakeCache.txt`, nested Ninja manifests and the log.
Raw cache files belong to the evidence archive, not the public site; only relevant
cache fields are exported.

## Read settings and coverage correctly

Target pages distinguish configured File API compile/link/archive **fragments**
from recorded `compile_commands.json` invocations. Include paths and definitions
are separate. Neither captures implicit compiler defaults. Object libraries
retain their individual objects and shared work, not fictional archives;
native module libraries are not assumed to be Python extensions.

Capture wraps GCC/Clang discovery, compilation and linking, including executable
paths with spaces. Configuration probes do not count as build commands. Archive
tools, assembly and external generators can be unmeasured, so CPU/RSS coverage
remains explicit. Timing-only mode needs no wrappers; replay without resource
inputs keeps attribution but leaves CPU/RSS unknown. Reading a build does not
rewrite it or save a new dependency snapshot.

If configuration or compilation fails, inspect the run's `setup.log` and
`compile.log`, correct the toolchain/settings, and retry with fresh directories.
Next: [shared target work](../analysis/targets-and-settings.md) or
[portable archives](portable-archives.md).
