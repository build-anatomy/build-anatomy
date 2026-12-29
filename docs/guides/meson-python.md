# Python wheels with meson-python

Build a local source checkout through its declared PEP 517 backend. Install its
compilers, Meson, Ninja and native libraries first. The interpreter running Build
Anatomy may differ from the interpreter building the wheel.

Choose a prepared wheel interpreter containing pip:

```bash
build-anatomy build . --profile meson-python --python .venv/bin/python \
  --build-dir build-meson --output-dir run-meson
```

Open **`run-meson/report/site/index.html`**; the wheel is in
**`run-meson/wheels/`**. Both directories must be new.

## Wheel interpreter options

Under uvx, the default build interpreter is the isolated tool Python, which may
lack pip. Supply pip to that environment instead:

```bash
uvx --with pip build-anatomy build . --profile meson-python \
  --build-dir build-meson --output-dir run-meson
```

If pip is reported missing, check the interpreter named by `--python`.
Adding `--with pip` does **not** add pip to a separate `--python` interpreter.
The selected interpreter is checked before build directories are created; the
tool never silently switches interpreters or installs pip for you. On Windows,
the venv executable is normally `.venv\Scripts\python.exe`.

## Settings and outputs

Build and output directories must be new. Defaults are release/O3 without debug
information, disabled compiler caches, build isolation and Ninja's default job
limit. Repeat `--setup-arg=-Dname=value` for Meson setup options. `--jobs N` is
optional. `--target` is for native profiles, not wheel builds.

Use `--no-isolation` only with the backend and all its build requirements already
installed in the selected Python. For Linux compiler measurements, add
`--capture --cc cc --cxx c++` (and `--fc gfortran` when needed). The command names
must match your toolchain. See [compiler capture](compiler-resources.md).

The wheel is in `run-meson/wheels/`; open `run-meson/report/site/index.html`.
The wheel is **not repaired** by this command. To measure a repaired wheel later,
pass that exact file to `report`:

```bash
build-anatomy report build-meson --profile meson-python \
  --wheel dist/package-version-tags.whl --resources run-meson/resources \
  -o repaired-report
```

Omit `--resources` if capture was disabled. Extension attribution uses full
build/install paths and wheel membership, not matching basenames. Read
[Package Size](../analysis/wheel-size.md) for the distinction between archive,
unpacked and build-tree bytes. [Save an archive](portable-archives.md) before
cleaning the build.
