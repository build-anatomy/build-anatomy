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
pixi run -e native-build native-smoke      # Test a native Meson build
pixi run -e native-build cmake-smoke       # Test a native CMake build
pixi run -e wheel-smoke scikit-build-smoke  # Test Python wheel builds
```

Browser tests can use an existing Chromium installation by setting
`BUILD_ANATOMY_CHROMIUM=/absolute/path/to/chromium` instead of downloading one.

Type coverage and deferred modules are documented in [docs/typechecking.md](typechecking.md).
The distribution task exports exactly one wheel and one sdist to a fresh `dist/`
only after validation succeeds. For another run, choose a fresh directory with
`pixi run dist --outdir /path/to/new-output`. It uses isolated build environments,
then installs each archive in a clean virtual environment outside the checkout.
See [docs/releasing.md](releasing.md) for the release process and first-release setup.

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
