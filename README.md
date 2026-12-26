# ninja-buildalyzer

Build performance analysis tool for Python projects that use
[meson-python](https://meson-python.readthedocs.io/) and contain C/C++/Cython/Fortran
extension modules.

> **Note:** This tool is experimental. APIs and output formats may change.

## What it does

ninja-buildalyzer parses `.ninja_log` and `build.ninja` files from a
Meson/meson-python build directory to provide:

- **Build timing analysis** — identify the slowest compilation targets
- **Dependency graphs** — visualize build target dependencies (SVG/PNG)
- **Build timeline** — see parallel build execution over time
- **MkDocs reports** — generate a static website with all analysis results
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

# Generate a full MkDocs report site
pixi run report /path/to/builddir
```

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
```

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
