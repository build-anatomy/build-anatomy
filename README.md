# ninja-buildalyzer

Build performance analysis tool for Python projects that use
[meson-python](https://meson-python.readthedocs.io/) and contain C/C++/Cython/Fortran
extension modules.

> **Note:** This tool is experimental. APIs and output formats may change.

## What it does

ninja-buildalyzer parses `.ninja_log` and `build.ninja` files from a
Meson/meson-python build directory to provide:

- **Build timing analysis** — identify the slowest compilation targets
- **Compiler resource capture** — opt-in per-target peak RSS and CPU time on Linux
- **Dependency graphs** — visualize build target dependencies (SVG/PNG)
- **Build timeline** — see parallel build execution over time
- **Zensical reports** — generate a static website with sortable analysis tables
- **Chrome trace export** — open build timelines in [Perfetto](https://ui.perfetto.dev/)

Timing summaries and traces select the latest build inferred from decreasing
completion timestamps in the log. Ninja does not record explicit build boundaries,
and log compaction can erase their ordering. For reliable full-build measurements,
archive or remove the old log before starting a clean build.

## Live demo

See example reports at **https://rgommers.github.io/ninja-buildalyzer/**

## Quick start

Install with [pixi](https://pixi.sh):

```bash
git clone https://github.com/rgommers/ninja-buildalyzer.git
cd ninja-buildalyzer
pixi install
pixi run build
```

Analyze a build directory (must contain `.ninja_log` and `build.ninja`):

```bash
# Print build timing analysis
pixi run analyze --build-dir /path/to/builddir

# Generate dependency graphs
pixi run graph --build-dir /path/to/builddir

# Generate a full Zensical report site
pixi run report /path/to/builddir
```

To include the compressed wheel size in the summary, pass the artifact explicitly:

```bash
pixi run report /path/to/builddir --wheel dist/package-version-platform.whl
```

Wheel size uses decimal MB; build output sizes use MiB. The largest build output
includes objects and static archives, which may be larger than any packaged file.

## Measuring compiler memory and CPU time

On Linux, run a **fresh build** through `capture`, then pass the records directory
to `report`. For example, inside an environment providing the compilers:

```bash
ninja-buildalyzer capture --output "$PWD/resources" \
  --cc gcc --cxx g++ --fc gfortran \
  -- python -m pip install . --no-cache-dir -Cbuild-dir="$PWD/builddir" -v
ninja-buildalyzer report builddir --resources resources
```

The **Timing Analysis** tables show duration, CPU time, then peak RSS.
Click a column heading to sort all targets by that metric. Missing
measurements show as `—`, with coverage reported explicitly.

Compiler options accept command strings, including arguments and existing
launchers, for example `--cxx 'ccache g++'`. Omit an option to use the corresponding
`CC`, `CXX`, or `FC` environment variable; unset languages are not instrumented.
Names are resolved on the active `PATH`, so conda-forge's prefixed names work
without special handling. Disable compiler caches when comparing compilation
cost: a cache hit measures retrieval, not compilation. Only explicitly configured
compiler commands are wrapped; generators and direct `ar`/`ld` commands are not.

For this repository's separate Pixi environments, the equivalent is:

```bash
pixi run build
pixi run -e build-deps "$PWD/.pixi/envs/default/bin/ninja-buildalyzer" capture \
  --output "$PWD/resources" --cc cc --cxx c++ --fc gfortran \
  -- python -m pip install scipy --no-binary scipy --no-cache-dir \
     -Cbuild-dir="$PWD/builddir" -v
pixi run report builddir --resources resources
```

The launcher is independent of the build environment's Python packages, including
pip build isolation. Activate the compiler environment **before** running capture;
shell expansion of `"$CC"` outside `pixi run` would read the outer environment.

Meson selects compilers during setup. Existing build directories keep their old
compiler commands, so changing environment variables is insufficient. Capture
can also write `resources/native.ini` with `capture --native-file resources/native.ini`;
if you select compilers through machine files, explicitly pass this file last
with `meson setup --native-file ...`, or
pip's `-Csetup-args=--native-file=/absolute/path/resources/native.ini`. Supply the
desired compiler commands to capture rather than asking it to infer an existing
toolchain. The optional native-file export rejects arguments containing
apostrophes or newlines; use the environment-variable interface in those cases.
Cross-compilation toolchain files are not automatically rewritten.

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

**Metric definitions:** Linux `wait4()` supplies user/system CPU time and peak
resident memory, including reaped compiler descendants such as `cc1plus`. Peak
RSS is the largest individual process peak, **not** a simultaneous process-tree
sum; parallel LTO linking can consume more in total. Measurements exclude the
Python launcher's own CPU time and memory. Multi-output commands are counted once.
Capture currently supports Linux; timing-only analysis and reading captured
reports remain available on other platforms.

## Report site

Reports use [Zensical](https://zensical.org/) and generate a native
`zensical.toml` alongside their Markdown sources. The report command still writes
the finished site to `OUTPUT_DIR/site/`; `--serve` starts Zensical's preview server.
For published reports, pass `--site-url https://example.org/report/` to generate
the sitemap needed for instant navigation. Local reports use ordinary links.
Both local files and hosted reports support sorting by clicking a table heading
(or pressing Enter/Space on a focused heading). Numeric columns sort by value,
and missing measurements stay last in either direction.

Summary cards highlight duration, target and extension counts, and the highest
measured target RSS with its measurement coverage. In-cell bars scale to the
largest value in each column: blue for time, purple for memory, teal for binary
size. These colors identify metrics, not warning thresholds. Explanatory notes
use admonitions, with technical details expandable. Reports keep a light palette
so Graphviz diagrams remain readable, regardless of the system theme.

Timing Analysis contains all targets in one table. Extension modules similarly
combine cumulative build time and binary size in one sortable table, with links
to module details. Tablesort is bundled locally following
[Zensical's integration](https://zensical.org/docs/authoring/data-tables/#sortable-tables),
so table sorting does not need a CDN connection and works after instant navigation.

## Requirements

- Python >= 3.11
- A Meson/Ninja build directory containing `.ninja_log` and `build.ninja`
- The Graphviz `dot` executable for rendering dependency graphs (included in
  the Pixi environment; install Graphviz separately when using pip)

## Development

```bash
pixi run test      # Run test suite
pixi run lint      # Run ruff linter
pixi run format    # Format code with ruff
pixi run -e workflow-lint lint-workflows  # Check workflow syntax and security locally
pixi run -e browser-tests install-browser  # Download Chromium once
pixi run -e browser-tests test-browser     # Test sorting and instant navigation
```

Browser tests can use an existing Chromium installation by setting
`BUILDALYZER_CHROMIUM=/absolute/path/to/chromium` instead of downloading one.

Generate `.github/workflows/actions.lock` to lock GitHub Actions dependencies,
including transitive action dependencies. After changing a workflow's `uses:`
references, regenerate and verify it with the official GitHub CLI extension
(requires a GitHub login):

```bash
gh extension install github/gh-actions-lock  # Once
gh actions-lock
gh actions-lock --verify
```

Commit the generated lockfile together with the workflow changes; do not edit it
by hand. Generate it before pushing: CI requires the lockfile to be present and
current. CI also runs zizmor with PR annotations, following
[NumPy's configuration](https://github.com/numpy/numpy/blob/main/.github/workflows/zizmor.yml).
The local workflow task runs zizmor offline; CI also runs its online audits.

## License

MIT — see [LICENSE](LICENSE).

The vendored [ninjatracing](src/ninja_buildalyzer/_vendor/ninjatracing/) library is licensed under
Apache 2.0.
The vendored [Tablesort](src/ninja_buildalyzer/_vendor/tablesort/) library is licensed under MIT.
