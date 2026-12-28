# Python wheels with scikit-build-core

These examples use development main; [install it first](../getting-started/installation.md).
For Meson wheels, see the [meson-python guide](meson-python.md).

Build a local checkout through its declared PEP 517 backend, then render the
retained Ninja tree and wheel. The `--python` interpreter builds the wheel;
the interpreter running build-anatomy analyzes it. Install compilers and
native dependencies in the wheel environment first.

Without `--python`, the wheel builder uses the analyzer's interpreter. Under uvx
that is normally an isolated tool environment without pip. Supply pip to that
tool, or select a prepared Python containing pip explicitly:

```bash
uvx --with pip --from git+https://github.com/build-anatomy/build-anatomy build-anatomy build . --profile meson-python \
  --build-dir build-meson --output-dir report-meson

uvx --from git+https://github.com/build-anatomy/build-anatomy build-anatomy build . --profile scikit-build-core \
  --python .venv/bin/python --build-dir build-cmake --output-dir report-cmake
```

Use a new build/report directory for each run. These examples still require the
project's compilers and native libraries. On Windows use `.venv\Scripts\python.exe`.
Adding `--with pip` does not install pip into a separate `--python` environment.
The selected interpreter is checked before build directories are created; the
tool never installs pip or switches to a different interpreter automatically.
For a local unreleased wheel, add `--from /absolute/path/build_anatomy-....whl`
before `build-anatomy` in the uvx command.

```bash
build-anatomy build /path/to/source \
  --profile scikit-build-core --python /path/to/build-env/bin/python \
  --build-dir /tmp/wheel-build --output-dir /tmp/wheel-run \
  --capture --cc cc --cxx c++ \
  --setup-arg=-DMY_FEATURE=ON
```

Use the compiler names from your build environment. The wheel interpreter’s bin
directory is prepended to the build subprocess PATH; the report interpreter keeps
its own environment.
For a single environment, install both build dependencies and report tools there
and omit `--python`.

The wheel is saved in `/tmp/wheel-run/wheels/`, and the site in
`/tmp/wheel-run/report/site/`. `--setup-arg=-DNAME=VALUE` becomes a CMake definition
for scikit-build-core, or a Meson setup argument for meson-python. CMake wheel
builds use single-configuration Ninja and Release; Meson wheels use release/O3
without debug information. Actual per-source flags remain visible. Ninja uses
its default parallelism unless `--jobs` is supplied. Caches are disabled.
Build isolation is the default; `--no-isolation` is useful for offline builds
with the backend and all its build requirements already installed in the selected
wheel interpreter.

```bash
build-anatomy report /tmp/wheel-build --profile scikit-build-core \
  --wheel /tmp/wheel-run/wheels/package-version-tags.whl \
  --resources /tmp/wheel-run/resources -o /tmp/wheel-replay
```

Automatic analysis recognizes saved packaging evidence and ABI-tagged modules;
use explicit `--profile cmake` for a native view of the same tree. A supplied
wheel enables Package Size. Extensions join by full build/install paths, never
basename; untagged modules require exported Python initializer evidence.
The archive includes install manifests and saved symbol evidence, so moved
archives retain attribution without the original binaries or tools. Normalized archives retain accepted CPU/RSS associations after cleanup. Fresh
raw imports still require signature checks; see [portable archives](portable-archives.md).
