# Generate your first report

Turn a completed Ninja build into a local HTML report. You need
[Build Anatomy](installation.md) and a build directory containing `.ninja_log`.
[No build directory yet?](#no-build-directory-yet) Try the small example below.

## Inspect an existing build

```bash
uvx build-anatomy report build/ -o build-report
```

Open **`build-report/site/index.html`**. The report reads the build; it does not
configure or compile the project. Start with **Command timings**, then follow
[Understanding reports](understanding-reports.md).

Keep `build.ninja` and its included manifests for dependency analysis. Retain
`meson-info/` or CMake File API replies for configured targets and compiler
settings. A log alone provides durations and a timeline, with partial coverage
for other analyses. CPU/RSS cannot be reconstructed from timing logs.

!!! tip "A quick terminal summary"

    Run `uvx build-anatomy analyze build/.ninja_log` to inspect timings without
    generating a website.

For an HTTP preview, add `--serve` to `report`; Ctrl-C stops the server. Use fresh
output names for the examples. If you installed the command persistently, omit
`uvx`; in a Pixi workspace, replace it with `pixi run`.

!!! info "Report directories versus managed build directories"

    `report -o OUTPUT` writes the HTML under `OUTPUT/site/`.
    `build --output-dir RUN` also manages logs and evidence, so its HTML lives
    under `RUN/report/site/`. Neither path is the directory containing object files.

## No build directory yet?

This small Ninja project writes `left.txt` and `right.txt` independently, then
combines them into `bundle.txt`. It needs **Python and Ninja**, but no compiler,
native libraries or upstream sources.

Download [build.ninja](../assets/example/build.ninja) and
[work.py](../assets/example/work.py) into a new directory named `example-build`.
In that directory, run:

```bash
ninja
```

`python` must name your Python interpreter on PATH. If your system uses
`python3`, change `python = python` in `build.ninja` to `python = python3`.
Then, from its parent directory:

```bash
uvx build-anatomy report example-build -o example-report
```

Open **`example-report/site/index.html`**. There are three measured commands.
Their durations include process startup and vary by machine; this is a working
example, not a representative compiler benchmark.

If Ninja reports **no work to do**, the outputs already exist. For a clean
measurement, run `ninja -t clean` inside the example directory, archive or remove
its `.ninja_log`, then run `ninja` again. Logs accumulate invocations.

## Optional: save and replay

Save while the original build outputs and dependency records still exist:

```bash
uvx build-anatomy save --build-dir example-build --output example-run
uvx build-anatomy validate example-run
uvx build-anatomy report --run example-run -o example-replay
```

Open **`example-replay/site/index.html`**. The saved observations support replay
even after the original build directory is removed. The archive does not contain
the original binaries or a compiler toolchain.

Next: interpret [timing and parallelism](../analysis/timing-and-parallelism.md),
or learn what [portable archives](../guides/portable-archives.md) retain.
