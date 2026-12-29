# Python wheels with scikit-build-core

Build a wheel and inspect both its native targets and installed contents.
Install the project's CMake/Ninja toolchain and native libraries first. Select
a Python environment containing pip for the wheel build:

```bash
build-anatomy build . --profile scikit-build-core --python .venv/bin/python \
  --build-dir build-cmake --output-dir run-cmake
```

Both directories must be new. Open **`run-cmake/report/site/index.html`**;
the wheel is in **`run-cmake/wheels/`**. This command does not repair the wheel.

## Choose the wheel environment

The selected `--python` interpreter builds the wheel; the analyzer keeps its own
environment. Its bin directory is prepended to the build subprocess PATH.
Without `--python`, the wheel builder uses the analyzer's interpreter.
For Windows, a venv normally uses `.venv\Scripts\python.exe`.

If pip cannot be found, check the selected interpreter first. Under uvx, supply
pip to its isolated environment, or select a prepared Python explicitly. See
[wheel interpreter setup](meson-python.md#wheel-interpreter-options) for both
options. Adding `--with pip` does not install pip into a separate `--python`
environment. The tool checks before creating directories and never switches
interpreters or installs pip automatically.

## Settings and measurements

CMake wheel builds use single-configuration Ninja and `Release`, with compiler
caches disabled. Actual per-source flags remain visible. Ninja keeps its default
parallelism unless `--jobs` is supplied. Repeat `--setup-arg=-DNAME=VALUE` for
CMake definitions. Native `--target` selection is not supported for wheel builds.

On Linux, add `--capture --cc cc --cxx c++` using your compiler names to measure
CPU and peak RSS. See [compiler capture](compiler-resources.md).

??? info "Offline builds and local tool versions"

    Build isolation is the default. Use `--no-isolation` only when the backend
    and all build requirements are installed in the selected wheel interpreter.
    In a single prepared environment, omit `--python`.
    To try a local Build Anatomy wheel with uvx, add
    `--from /absolute/path/build_anatomy-....whl` before `build-anatomy`.

## Reanalyze the retained build

```bash
build-anatomy report build-cmake --profile scikit-build-core \
  --wheel run-cmake/wheels/package-version-tags.whl \
  --resources run-cmake/resources -o wheel-replay
```

Substitute the actual wheel filename; omit `--resources` if capture was disabled.
Auto detection recognizes saved packaging evidence and ABI-tagged modules. Use
`--profile cmake` for a native view of the same tree. A wheel enables Package Size.
Extensions join by full build/install paths, never basenames; untagged modules
require exported Python initializer evidence.

Saved install manifests and symbol evidence preserve attribution without the
original binaries or tools. Normalized archives retain accepted CPU/RSS
associations after cleanup; fresh raw imports still require signature checks.
Next: [save before cleanup](portable-archives.md) or
[interpret wheel size](../analysis/wheel-size.md). For Meson wheels, use the
[meson-python guide](meson-python.md).
