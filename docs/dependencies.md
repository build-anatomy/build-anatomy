# Lightweight installs and isolated execution

This series keeps Pixi for development and tests installed wheels with uv, using
Python 3.11 in the distribution environment. The optional Arrow projection stays
separate. No command installs missing tools or build dependencies automatically.

## Step 1: isolated reports

Zensical build and serve use the analyzer interpreter with isolated module
resolution. Graph rendering is automatic when dot is available; explicitly
requesting graphs requires it, and disabling graphs does not probe it. Extension
pages follow the same policy while retaining their compiler and dependency data.

Validation: 660 unit tests passed (16 skipped); lint and type checking passed.
Distribution checks exercise Python 3.11 wheel/sdist installs and both isolated
uv tool execution and persistent tool shims, without dependency scripts on PATH.
Zensical 0.1.7 is covered in Pixi and the current PyPI resolution by installed tests.

Adding uv to the dist environment required zstd 1.6 and corresponding libtiff,
libdeflate and linker package changes on Linux; other environments were retained.

## Step 2: SVG timelines

The generated timeline is now `timeline.svg`, embedded as an SVG object so hover
labels work without scripts. The chart has its own high-contrast background,
responsive coordinates, separate process/thread lanes and deterministic colors.
Trace JSON remains complete and downloadable. The experimental Python helper
`generate_timeline_image` now writes SVG and no longer accepts Matplotlib-specific
`figsize`, `dpi` or `colormap` arguments. Graph PNG export is unaffected.
Obsolete generated timeline files are removed on rerender, including empty traces.
Matplotlib is removed from runtime and default Pixi dependencies.

Validation: 662 unit tests passed (16 skipped), lint/type checks and clean
Python 3.11 distribution/uv checks passed. Browser checks are included for SVG
hover titles and responsive widths; browser runtime verification follows below.

## Step 3: lightweight CLI startup

Click now handles output and styling, preserving literal brackets in user paths.
Command-specific imports are deferred until dispatch; help and version avoid the
analysis, rendering, schema and optional Parquet stacks. Rich is removed from
runtime and default Pixi dependencies.

Validation: 664 unit tests passed (16 skipped), lint/type checks and Python 3.11
wheel/sdist/isolated uv checks passed. Fresh-process import-blocking tests cover
help/version without imposing timing thresholds.

## Step 4: Action records throughout analysis

Ninja parsing now returns `list[Action]`, with execution IDs assigned in log order,
all outputs retained together and nanosecond values carrying millisecond source
resolution. Cumulative work unions execution IDs, preserving repeated output names
and excluding child scopes. Replay uses saved actions directly; matching the
configured graph uses indexes instead of repeatedly scanning all executions.
Accepted CPU/RSS observations also supply optional SVG/Perfetto hover details.

The experimental Python helpers previously taking DataFrames now take actions
(`log_df` becomes `actions`); `action_frame` is removed. CLI and archive schemas
are unchanged. pandas is removed; the base analyzer no longer needs NumPy.

Validation: 665 unit tests passed (16 skipped), lint/type checks and Python 3.11
distribution/uv checks passed. Offline Meson (5), CMake (13) and both wheel backend
checks (12) passed. Parquet export/readback passed for five existing archives.
SciPy, FreeType, Ninja, PyWavelets and PyZMQ archives retained identical comparison
metrics and trace events. Full analysis results, including critical paths and
resource totals, matched allowing set ordering and floating-point summation
roundoff across the Python 3.11 baseline and Python 3.15 development interpreters.

On the same Python 3.15 environment, a 20,000-command synthetic log took 0.64 →
0.09 s, with process peak RSS 91 → 34 MiB. Saved SciPy analysis took 1.71 → 1.35 s
and 188 → 134 MiB. These are single informational runs, including startup; no
upstream projects were rebuilt. Installed-user measurements follow below.

## Step 5: wheel interpreter diagnostics

Wheel builds preflight the selected Python and its pip before creating build
or report directories. Explicit virtualenv paths are retained without resolving
interpreter symlinks. Missing pip, a broken pip and an unexecutable interpreter
have distinct messages. The default is the analyzer interpreter, usually an
isolated tool environment under uvx; it can receive pip with `uvx --with pip`.
A separate `--python` must already contain pip. Nothing is installed implicitly.

Validation: 672 unit tests passed (16 skipped); formatting, lint, type checking,
workflow lint, and clean Python 3.11 wheel/sdist/uv tests passed. Type checking
retains three pre-existing warnings. Both wheel backends passed 18 offline
checks, including missing/broken pip, paths with spaces, a decoy PATH pip,
invalid options, resource capture and archive replay. Installed uv tools also
built and rendered local fixtures using both documented approaches: meson-python
with `--with pip` and default isolation, and scikit-build-core with a separately
selected prepared Python and `--no-isolation`.

Browser runtime verification is still outstanding: Chromium's download host
repeatedly timed out, including with a longer timeout; no system browser was
available. Browser tests collect successfully, including narrow/wide SVG checks.
SVG XML, escaping (including embedded Perfetto JSON), interval/layout structure,
hover data, dense traces and generated HTML/assets are covered by passing tests.
No live publication, new upstream build or workflow matrix change was performed.

## Installed-user measurements

Baseline `a016c4a` versus the completed series, on Linux aarch64 with a four-core
quota and 8 GiB limit, Python 3.11.18 and uv 0.14.0. Both resolved Zensical 0.1.8.
[Raw measurements and package versions](benchmarks/dependencies.json) record the
method and the separate Python 3.15 analysis measurements above.

| Metric | Before | After |
| --- | ---: | ---: |
| Direct runtime dependencies | 8 | 5 |
| Installed distributions, including Build Anatomy | 34 | 20 |
| `site-packages` after equivalent exercises | 266.7 MB | 55.6 MB |
| Cold install, fresh dedicated cache | 21.6 s | 16.9 s |
| CLI `--help`, median of 7 | 0.387 s | 0.049 s |
| CLI `analyze`, median of 7 | 0.365 s | 0.051 s |
| Warm uv tool `--help`, median of 7 | 0.338 s | 0.046 s |
| Small report, no diagrams | 1.79 s | 0.76 s |

Sizes are logical file bytes, including bytecode, rather than filesystem block
usage. The raw fresh-environment totals also count interpreter symlink targets;
`site-packages` gives the more useful dependency footprint. The cold install and
report numbers are single runs; startup uses medians. Network variability and
machine load limit generalization. Download bytes were not measured reliably.

The five direct requirements are Click, packaging, Graphviz's Python binding,
Zensical and jsonschema. Of the 14 transitive distributions in this resolution,
nine support Zensical/Markdown/templates and five support JSON Schema validation.
Zensical and its UI assets account for most of the remaining installed bytes.
Optional PyArrow stays separate. Other Python versions/platforms can resolve a
different dependency set.

The five saved pre-refactor archives also produced identical full numerical
analysis on the same Python 3.11 interpreter, beyond the comparison/trace checks
above. Set-valued graph serialization was compared independent of ordering.
