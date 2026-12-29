# Generate your first report

## Inspect an existing build

Use a directory containing `.ninja_log`. Retaining `build.ninja` and its included
manifests adds dependency analysis; `meson-info/` or CMake File API replies add
configured targets and compiler settings. Analysis does not configure or compile.

Summarize a log with uvx:

```bash
uvx build-anatomy analyze build/.ninja_log
```

After [installation](installation.md), use fresh output names for reports and
archives. Prefix these commands with `uvx` if you have not installed the command
persistently, or with `pixi run` in a Pixi workspace:

```bash
build-anatomy analyze build/.ninja_log
build-anatomy report build/ -o build-report
build-anatomy save --build-dir build/ --output saved-run
build-anatomy validate saved-run
build-anatomy report --run saved-run -o replay-report
```

Open **`build-report/site/index.html`**. The replay is at
**`replay-report/site/index.html`**. For a local HTTP preview, add `--serve` to
`report`; Ctrl-C stops the server. No production redirect is needed.

A log alone provides command durations and a timeline, but not a dependency
model or configured targets. CPU/RSS cannot be reconstructed from timing logs.
Save before cleaning outputs to retain sizes and valid dependency observations.
The normalized archive can then be moved and replayed without the original tree.

!!! info "Report directories versus managed build directories"

    `report -o OUTPUT` writes the HTML under `OUTPUT/site/`.
    `build --output-dir RUN` also manages logs and evidence, so its HTML lives
    under `RUN/report/site/`. Neither path is the directory containing object files.

## No build directory yet?

This small Ninja project writes two independent files, then combines them. It
uses Python and Ninja, with **no compiler, native libraries or upstream sources**.
Download [build.ninja](../assets/example/build.ninja) and
[work.py](../assets/example/work.py) into a new directory named `example-build`.
Both files are shipped with this manual; they also live in `docs/assets/example/`
in the source checkout. In that directory, run:

```bash
ninja
```

`python` must name your Python interpreter on PATH. If your system uses
`python3`, change `python = python` in `build.ninja` to `python = python3`.
Then, from its parent directory:

```bash
build-anatomy report example-build -o example-report
build-anatomy save --build-dir example-build --output example-run
build-anatomy validate example-run
build-anatomy report --run example-run -o example-replay
```

Open `example-report/site/index.html` and follow
[Understanding reports](understanding-reports.md). These are actual measurements
of the example commands, not representative compiler benchmarks. A clean rerun
requires `ninja -t clean` and removal or archival of `.ninja_log` first: Ninja
logs accumulate invocations.
