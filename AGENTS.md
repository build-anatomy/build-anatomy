# Agent Instructions for Build Anatomy

## Project Overview

Build Anatomy is a build performance analysis tool for Meson/Ninja and CMake/Ninja projects. It parses `.ninja_log` files and `build.ninja` files to provide timing analysis and dependency visualization.

## Development Commands

Use `pixi run` for all development tasks:

- `pixi run build` - Install package in editable mode
- `pixi run test` - Run pytest test suite
- `pixi run lint` - Run ruff linter
- `pixi run dist` - Validate wheel/sdist and clean Python 3.11 installs; requires a fresh output directory
- `pixi run -e native-build cmake-smoke` - Build/replay the offline CMake fixture
- `pixi run -e wheel-smoke scikit-build-smoke` - Build/replay the offline Python wheel fixture
- `pixi run -e native-build native-smoke` - Build the offline native Meson fixture, with and without capture
- `pixi run -e native-build real-build --project freetype --output /tmp/freetype-smoke` - Networked pinned integration check (fresh output required)
- `pixi run format` - Format code with ruff
- `pixi run -e browser-tests install-browser` - Install Chromium for UI tests
- `pixi run -e browser-tests test-browser` - Test report sorting and navigation

## CLI Commands

After building, the CLI is available as `build-anatomy`:

- `pixi run analyze --build-dir <build_dir>` - Analyze build timing from .ninja_log
- `pixi run graph --build-dir <build_dir>` - Generate dependency graph
- `pixi run report <build_dir>` - Generate Zensical website report

## Project Structure

```
src/build_anatomy/
├── cli.py              # Click CLI entry points
├── analyzer.py         # Build log parsing and analysis
├── ninja_parser.py     # build.ninja file parser
├── graph.py            # Graphviz dependency visualization
├── report.py           # Report data model and markdown sections
├── site_generator.py   # Zensical site generation
├── timeline.py         # Standalone SVG timeline visualization
└── tracing.py          # Chrome trace format (trace.json) generation

src/build_anatomy/_vendor/ninjatracing/  # Vendored log converter
```

## Key Conventions

- All source code is in `src/build_anatomy/`
- Tests mirror source structure in `tests/`
- Uses type hints throughout
- Uses `from __future__ import annotations` for forward references
- Report sections are registered via `@register_section` decorator

## Testing

- Run full test suite: `pixi run test`
- Tests use pytest fixtures for sample data
- Test files follow `test_<module>.py` naming

## Dependencies

Managed via pixi.toml. Key dependencies:
- click (CLI)
- graphviz (visualization)
- zensical (report generation)

## Analysis boundaries

- CLI and CI use `pipeline.py` for shared observation collection, analysis and rendering.
- Portable run archives are private. Public comparison consumers use the validated
  `summary.json` / `comparison-details.json` pair; never restore the retired
  monolithic metrics format or infer a new run ID while replaying an archive.
- `buildsystems/` selects saved Meson introspection or CMake File API metadata. Readers must
  never configure, compile or install a project; drivers are separate producers.
- `BuildMetadata` and `BuildPaths` retain recorded roots for archived builds.
  Join outputs by normalized identity, never basename or display name.
- Native target work is a union of measured executions. Inclusive totals overlap;
  header/PR invalidation must still exclude order-only scheduling edges.
- Use `selected_sections` for capability-based navigation and page generation.
  Preserve existing Python metrics and extension URLs when adding native features.
- Native Meson/CMake showcase recipes pin release/dev SHAs, source dates and setup options
  together. They publish under native/{project}/{channel}/ through the same
  trusted artifact publisher as Python reports; raw evidence is never published.
- Keep native and Python catalog selection separate from retained recipe registries.
  Partial refreshes must preserve older successful reports and existing URLs.

- Wheel producers in `drivers/wheel.py` share one pip/backend invocation between CLI
  and catalog. Keep scikit-build-core packaging separate from native CMake metadata.
  Exact File API install rules and saved symbol evidence map Python modules; do not
  infer modules from all MODULE targets or join wheel members by basename.
- Python catalogs select meson-python or scikit-build-core explicitly. The manylinux
  PR comparison workflow remains meson-python-only. Preserve old Meson manifests.

Development checks: `pixi run lint`, `pixi run format-check`, `pixi run typecheck`,
and `pixi run test`. Type coverage and deferred modules are documented in
[docs/development/typechecking.md](docs/development/typechecking.md). Run
`pixi run -e workflow-lint lint-workflows` for actionlint and offline zizmor; CI
also keeps the existing online zizmor audit and annotations.

Release preparation and maintainer-only publishing steps are documented in
[docs/development/releasing.md](docs/development/releasing.md). Never hand-edit the Actions lockfile.

## CI ownership

- `ci.yml` retains deterministic unit, lint, type, distribution, browser and offline
  build/replay checks. Keep its fixtures network-free.
- `real-builds.yml` runs four pinned real upstream builds on PRs/main and manual
  dispatch. `tools/real-builds.toml` is core test data; its helper uses generic
  drivers/pipeline and must remain usable without the showcase catalog.
  It also runs `pr-build-smoke`: a tiny local Git/PR fixture through the real
  manylinux comparison controller. This requires Docker and network access;
  ordinary unit tests skip it unless `--run-pr-build` is supplied.
- `build-reports.yml` builds showcase artifacts weekly or manually;
  `pr-reports.yml` builds manual PR comparison artifacts. Neither deploys.
- Main-push `ci.yml` is the sole Pages publisher after core checks pass. It builds
  docs and assembles retained reports without upstream compilation. PRs only validate.
- Real-build artifacts are failure diagnostics only and must never be accepted
  by the privileged publisher, regardless of their filenames.

CI refresh modes, retained-evidence limitations, ownership boundaries and cost
measurement are documented in [docs/operations/showcase.md](docs/operations/showcase.md).
Assembly-only copies validated HTML; never add implicit upstream compilation.

## Documentation

`pixi run docs-build` builds the curated manual; `pixi run docs-serve` previews
it locally. Sources are selected by `zensical-docs.toml`; unlisted notes are not
published. Keep report rendering independent of `tools/docs.py`. Put durable
user guidance in task-oriented pages, not implementation/verification work logs.
