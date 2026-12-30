# CLI reference

This inventory documents **<!-- DOCS_VERSION -->**, generated from the checkout's
commands. Development versions may include unreleased options. Run
`build-anatomy COMMAND --help` to inspect the version you have installed.

## Find the command

| What do you want to do? | Command | Guide |
| --- | --- | --- |
| Read timings in the terminal | `analyze` | [Existing builds](../guides/existing-builds.md) |
| Inspect a wheel or saved snapshot | `wheel inspect` | [Wheel analysis](../guides/wheel-analysis.md) |
| Compare two wheels or snapshots | `wheel compare` | [Wheel analysis](../guides/wheel-analysis.md) |
| Generate HTML | `report` | [Quickstart](../getting-started/quickstart.md) |
| Configure, compile and report | `build` | [Choose a backend](../guides/existing-builds.md#existing-directory-or-fresh-build) |
| Measure compiler CPU and RSS | `capture` | [Compiler resources](../guides/compiler-resources.md) |
| Export a dependency graph | `graph` | [Existing builds](../guides/existing-builds.md) |
| Keep observations after cleanup | `save` | [Portable archives](../guides/portable-archives.md) |
| Check a saved archive | `validate` | [Portable archives](../guides/portable-archives.md) |

## Common tasks

Read an existing log and generate a report:

```bash
build-anatomy analyze build/.ninja_log
build-anatomy report build/ -o build-report
```

Configure and measure a fresh native Meson build:

```bash
build-anatomy build . --profile meson --build-dir new-build --output-dir new-run
```

Export graph source without requiring Graphviz:

```bash
build-anatomy graph --build-dir build --format dot -o dependencies
```

Save observations before cleanup, validate them and render them again:

```bash
build-anatomy save --build-dir build --output saved-run
build-anatomy validate saved-run
build-anatomy report --run saved-run -o replay-report
```

For capture, follow the [fresh-build setup](../guides/compiler-resources.md):
wrapping an already configured build may leave its original compiler commands
in place. Prefix these examples with `uvx` for one-off use, or `pixi run` inside
a workspace.

## Choosing inputs and outputs

`analyze` accepts a log path or `--build-dir`; if both are supplied, the build
directory's log takes precedence. `report` accepts a build directory. Commands
that accept `--run` require it to be exclusive of live build inputs.
`report --run` also rejects wheel, resources, profile and job inputs; it uses the
saved observations. An explicit `--config` can override saved header grouping.

Managed `build` requires new build and output directories. Native profiles accept
`--target`; wheel profiles accept `--python` and `--no-isolation`. See each command's
help below for its defaults and complete options. Titles, site URLs and graph
rendering can change during replay without changing the measurement identity.

<!-- CLI_HELP -->

## Optional ELF evidence

`build`, `report` and `save` accept `--bloaty` and `--bloaty-symbols N`.
Wheel inspection adds `--bloaty-in` and `--bloaty-out`; wheel comparison accepts
`--baseline-bloaty`, `--candidate-bloaty` and a separate `--bloaty-out` delta export.
See [binary sizes](../guides/binary-sizes.md) for live capture and offline replay.
