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
