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

## Release and development reports

**Build Reports** rebuilds all six projects in two channels on every run: twelve
independent jobs, each with a fresh build directory and compiler capture. The
`release` channel resolves the latest stable, non-yanked source release on PyPI
and pins its sdist URL/hash. The `dev` channel resolves the upstream default
branch (currently `main` for all six projects) to an immutable Git commit and
builds directly from that checkout, including submodules. Neither channel uses
a prebuilt package wheel or cached compilation results.

Both channels use the same locked conda-forge compiler/Python environment,
`-O3` with debug disabled, and default Ninja parallelism. These package wheels
use pip's isolated build dependencies and are not auditwheel-repaired; the
separate PR workflow uses its manylinux wheel profiles. Exact source versions,
commits, compiler settings, and isolated dependency versions accompany each
report in `report-manifest.json` and `metrics.json`.

Pages keeps the latest successful report independently at `PACKAGE/release/`
and `PACKAGE/dev/`, with both links on each project card. A failed build does
not replace the last successful report. Original `PACKAGE/` bookmarks point to
the available release (or development report if no release exists). Older
unversioned artifacts remain accessible during the transition. Artifacts have
90-day retention; rerunning **Build Reports** refreshes all twelve reports.

### Comparing release and development

When both versioned reports contain measurements, the publisher adds a
**Compare release & dev** link to the project card. The comparison puts versions,
source revisions, overall measurements, and extension sizes side by side.

The target table includes targets taking **at least 5 seconds in either build**,
initially ordered by the **largest absolute percentage change in duration**.
Both speedups and slowdowns therefore appear near the top. Added, removed, and
renamed targets are listed separately, with no invented zero baseline. Missing
measurements and zero baselines have no percentage change.

Changes of **20% or more** in duration, compiler CPU, or peak RSS are highlighted
for review. These are attention flags, not statistical significance tests: each
version has only one measurement, on separate runners. Flags require matching
workflow run/attempt and recorded build environments; stale reports or changed
compiler/Python/CPU settings still show their measurements but disable flags.
Differences in isolated build dependencies are called out as another possible
source of change. Repeat important measurements before drawing conclusions.

The publisher accepts `--minimum-duration SECONDS` and
`--change-threshold PERCENT` to customize the defaults. Every comparison includes
`comparison.json` with the joined rows, percentage changes, flags, and build
context, for further analysis or future automated checks. No CI failure is
triggered by a flag.

## Comparing a pull request in CI

Use **Actions → PR Build Report → Run workflow** on the default branch. Inputs:

| Input | Default | Meaning |
| --- | --- | --- |
| `repository` | `scipy/scipy` | `scipy`, `numpy`, or a public `owner/repository` |
| `pr` | required | Pull request number in that repository |
| `architecture` | `aarch64` | Native `aarch64` or `x86_64` runner |
| `baseline` | enabled | Build the merge-base; when disabled, reuse a recent published development build |

For example, from an authenticated GitHub CLI:

```bash
gh workflow run pr-reports.yml -R rgommers/ninja-buildalyzer \
  -f repository=scipy -f pr=26979 -f architecture=aarch64 -F baseline=true
```

Only people with repository write access can dispatch the workflow. It accepts
public **Meson-Python** projects; it is not a generic runner for every Python
build backend. SciPy and NumPy profiles select their declared `openblas32` and
`openblas64` dependency groups respectively. Other Meson-Python projects use
`build-system.requires`, an optional `build` dependency group, and backend build
requirements. Extra system dependencies or special wheel preparation need an
adapter in `src/ninja_buildalyzer/ci/wheel.py`; project CI hooks are not run.
The SciPy/NumPy profiles require their modern dependency-group configuration.

The controller resolves immutable head and merge-base commits before building.
It builds base, then head, on the same runner in separate, fresh containers using
pinned manylinux_2_28 images and CPython 3.13. Meson receives `buildtype=release`,
`optimization=3`, and `debug=false`; inherited optimization/debug flags and
compiler caches are disabled. Ninja keeps its default parallelism. Submodules
are checked out recursively at their recorded revisions. Wheels are repaired
with auditwheel, so the wheel metric measures the resulting distributable file.
This reproduces the release compilation profile, not every detail of each
project's release CI (for example, its frozen dependency lock or post-build hooks).

With `baseline=false`, only the PR head is built. The controller snapshots the
latest published development report for that repository and architecture if it
was resolved within the preceding **seven days**. The report identifies the
branch (usually `main`), commit, date, and build environments: this is an
approximate comparison against a separate run, not the PR's merge-base. The
regular development reports currently use conda-forge Python/compilers, while
PR reports use manylinux, so differences cannot be attributed solely to the PR.
Wheel sizes are shown without a percentage change when one is repaired and the
other is not. The snapshot is retained in `comparison.json`; subsequent `main`
builds do not change it. If no suitable baseline exists, the page explains why
and shows head measurements only, without starting an extra build.
Locally or for custom domains, use `--reports-url` (or `REPORT_SITE_URL`) to
override the default GitHub Pages site URL.

Compiler capture wraps the actual wheel backend inside the container. Reports
are generated before build files are removed so measurements can be matched to
outputs. Both builds record dependency versions, compiler versions, CPU and
container limits, release-flag checks, raw resource records, and Ninja/Meson
metadata. A dependency difference is highlighted in the comparison. Deliberate
per-target optimization overrides are recorded in the metadata.

The landing page links complete reports and Perfetto traces, and compares
per-target **duration, CPU time, and peak process RSS**, extension cumulative
times and sizes, and repaired wheel size. Added/removed targets remain distinct;
missing measurements are not zero. Compiler CPU excludes unmeasured generators
and other build overhead. RSS is a per-process high-water mark within a command,
not the sum of overlapping processes. A single pair of builds is useful for
large changes; small differences need repeated runs. Failed builds retain logs
and any partial report, but do not produce a misleading performance comparison.
The Targets table includes targets taking at least **one second in either
build**, sorted by the larger duration first. Extension modules are sorted by
their larger cumulative time. Comparisons against cached development reports
ignore only the CPython version tag when matching paths; hovering shows both
original paths. All raw targets remain available in the JSON and full reports.

### Hosting and downloads

Both **Build Reports** and **PR Build Report** have a `deploy` job with an explicit
`needs` dependency on their build jobs. They call the reusable **Publish Reports**
workflow within the same workflow run; there is no separate `workflow_run`
trigger. Configure this repository's Pages source as **GitHub Actions** once.
The publisher reconstructs the site from retained artifacts, keeping the latest
release/dev reports for each package and up to ten recent PR reports, under:

```text
prs/OWNER/REPOSITORY/PR/RUN_ID-ATTEMPT/ARCHITECTURE/
```

The existing package build workflow uses the same publisher, so neither kind of
report overwrites the other. Publication is serialized and bounded below the
Pages size limit. Reports disappear from the catalog after their underlying
artifacts expire and the next publication runs. The publisher checks the
originating repository, default branch, event, and workflow for every artifact;
it extracts static files and never executes artifact scripts or PR code.
The build jobs have read-only permissions; only the dependent deployment job
can deploy. Deployment runs only for default-branch push/manual builds, including
partial build failures, and is skipped for pull-request validation and cancelled
runs. The publisher accepts completed historical runs and the explicitly supplied
current run, whose build jobs have finished but whose deployment is still active.

Each manual run uploads two artifacts with 90-day retention:

- `pr-report-RUN_ID-ATTEMPT-ARCH`: browsable comparison and full report sites.
  Download, extract, and open `index.html`; sorting works offline.
- `pr-data-RUN_ID-ATTEMPT-ARCH`: wheels, dependency lists, logs, resource records,
  Meson metadata, and machine-readable comparison results. Object files, source
  trees, and build virtual environments are deliberately omitted.

Artifact downloads work even if Pages has not been configured or deployment
fails. The workflow run is linked from the comparison page. To run the same
controller locally on a matching Linux architecture with Docker installed:

```bash
pixi run build
pixi run python -m ninja_buildalyzer.ci.pr --repository numpy --pr NUMBER \
  --architecture aarch64 --output /absolute/path/to/new-report-directory
```

An optional `GH_TOKEN` avoids the anonymous GitHub API rate limit. It is used by
the host resolver and is not passed into the build containers. Build stdout is
saved in each revision's `container.log`; the raw artifact preserves it on failure.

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
