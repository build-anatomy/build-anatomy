# Contributing

To work on Build Anatomy itself, clone the repository and set up the development
environment with [Pixi](https://pixi.sh):

```bash
git clone https://github.com/build-anatomy/build-anatomy.git
cd build-anatomy
pixi install
pixi run build
```

From the checkout, use `pixi run build-anatomy` to run the CLI. The repository
also provides environments for native builds and integration tests:

```bash
pixi run test      # Run test suite
pixi run lint      # Run ruff linter
pixi run format    # Format code with ruff
pixi run format-check  # Check formatting without modifying files
pixi run typecheck     # Check the documented Pyrefly baseline
pixi run dist          # Build and validate wheel/sdist and clean installs on Python 3.11
pixi run -e workflow-lint lint-workflows  # Check workflow syntax and security locally
pixi run -e browser-tests install-browser  # Download Chromium once
pixi run -e browser-tests test-browser     # Test sorting and instant navigation
pixi run -e browser-tests test-accessibility  # Scan representative report states
pixi run -e native-build native-smoke      # Test a native Meson build
pixi run -e native-build cmake-smoke       # Test a native CMake build
pixi run -e wheel-smoke scikit-build-smoke  # Test Python wheel builds
```

The **Real Builds** workflow also checks the manual PR comparison controller on
PRs and pushes to `main`. It builds both sides of a tiny Meson-Python fixture,
including wheel repair, resource capture, ELF analysis and report rendering.
The Git history and PR metadata are local fixtures, so no external PR needs to
stay open. Run it on Linux with Docker and network access to the pinned manylinux
image and PyPI dependencies:

```bash
pixi run -e bloaty pr-build-smoke
```

These smoke reports are diagnostic artifacts, never published showcase reports.

Browser tests can use an existing Chromium installation by setting
`BUILD_ANATOMY_CHROMIUM=/absolute/path/to/chromium` instead of downloading one.

See [report accessibility](accessibility.md) for scan coverage, asset updates and
manual checks. The accessibility task downloads its pinned scanner during setup;
the scans themselves run offline. Ordinary browser tests do not require it.

See [type checking](typechecking.md) for coverage and excluded modules.
The distribution task exports exactly one wheel and one sdist to a fresh `dist/`
only after validation succeeds. For another run, choose a fresh directory with
`pixi run dist --outdir /path/to/new-output`. It uses isolated build environments,
then installs each archive in a clean virtual environment outside the checkout.
See [releasing](releasing.md) for validation and publishing instructions.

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

## Documentation

Run `pixi run docs-build`; open the exported `build/docs-site/` through an HTTP
server, or run `pixi run docs-serve` and visit `http://127.0.0.1:8000/docs/`.
Stop with Ctrl-C. The preview stages a curated tree; restart it after source or
navigation edits. It uses local canonical URLs and never redirects to production.

`zensical-docs.toml` selects the public pages explicitly. Unlisted source notes
are not copied. The builder is independent of report generation and needs no
compiler, credentials or upstream build. Use ordinary relative Markdown links
inside the manual. The small destination map in `tools/docs.py` owns links back
to the catalog and examples. Run `pixi run docs-build --public-root
https://example.test/` to verify a different deployment root.

Document current behavior and limitations. Implementation stages, test counts
and transient verification logs belong in commits or PR descriptions. Do not
publish experimental notes just because they live under `docs/`.

### Writing useful guides

Lead with the reader's action and expected result. Put required prerequisites
before commands; keep optional variants and recipe switches in expandable
sections. Use plain headings, runnable examples and one or two relevant next
steps. Keep required steps, recovery instructions and metric definitions visible.

Use three kinds of short, titled callouts:

!!! tip "Inspect without rebuilding"

    Use `build-anatomy report build/` on a completed build directory.

!!! info "CPU time needs capture"

    A Ninja log records elapsed command durations. Compiler CPU measurements
    require capture during the build.

!!! warning "Save before cleanup"

    Save a run while outputs and dependency records still exist; missing
    observations cannot be reconstructed after cleanup.

Style changes belong in `docs/assets/manual.css`. The manual's small template
overrides preserve Zensical's search, palette and drawer controls. Generated
reports use their own assets. Keep fonts and illustrations local, and verify
light and slate palettes with keyboard navigation at mobile and desktop widths.
Run the manual journeys explicitly (the `test-browser` task covers reports):

```bash
pixi run -e browser-tests pytest tests/test_docs_browser.py
```

### Preview the combined site

`pixi run docs-build` exports a complete static tree at `build/docs-site/`.
Its `docs-build.json` records the source revision, public root and entry point.
The build requires no report collection, GitHub credentials or compiler.

To preview the combined site locally, assemble a catalog at `preview/`, then:

```bash
pixi run docs-build --public-root http://127.0.0.1:8000/
pixi run python -m tools.docs install --site preview \
  --public-root http://127.0.0.1:8000/
python -m http.server 8000 --directory preview
```

Visit `/docs/`. Installation reserves the `docs/` directory, rejects collisions
and symlinks, and checks homepage/manual links before publication. Missing
example reports produce warnings; missing manual pages or assets fail. Docs
are built from the trusted checkout, never from retained reports or PR artifacts.
Reassemble a fresh catalog before installing an updated manual.

### Updating diagrams

Run `pixi run python -m tools.docs_diagrams` to regenerate the checked-in SVGs.
The generator uses only the Python standard library. Wide and narrow variants
share labels and colors, use selectable SVG text, and keep a light canvas in
both themes. Include a plain-text explanation and a full-size link with every
figure. Distinguish illustrative command durations from observed timings and CPU
measurements. The quickstart's teaching schedule is 2 s + 3 s + 1 s of work,
with 4 s elapsed on two workers; it is not a benchmark of the shipped example.
