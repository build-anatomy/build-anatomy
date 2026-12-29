# Installation

Build Anatomy requires **Python 3.11 or newer**. For an existing build, start with
[uv](https://docs.astral.sh/uv/):

```bash
uvx build-anatomy analyze build/.ninja_log
```

For repeated use, install the command persistently:

```bash
uv tool install build-anatomy
# Or, in a Python environment:
python -m pip install build-anatomy
```

## Release and development versions

The published release is **0.2.0**. This manual describes development main,
**0.3.0.dev0**. In particular, portable archives (`save`, `validate`, `--run`),
optional Graphviz and interpreter-bound report rendering require development main.
Do not use the release for those examples. Install main with:

```bash
uv tool install --force --from git+https://github.com/build-anatomy/build-anatomy build-anatomy
build-anatomy --version
```

For one-off development commands use:

```bash
uvx --from git+https://github.com/build-anatomy/build-anatomy build-anatomy --help
```

Git is needed for either source installation. Main moves; pin a commit in the Git
URL (`...build-anatomy@COMMIT`) for repeatable CI. On the next release, install
that release instead of main. Report generation with 0.1.0 also needs Graphviz
and the `zensical` executable on PATH; using a prepared pip environment avoids
isolated-tool PATH limitations in that version.

## Prerequisites depend on the task

| Task | Additional tools |
| --- | --- |
| Read a log or replay a normalized archive | None; no compiler or pip is invoked |
| Render HTML | Zensical, installed as a Python dependency |
| Render dependency diagrams | Optional Graphviz `dot` on PATH |
| Discover live compiler dependencies | Ninja on PATH (or set `NINJA` to its executable) |
| Configure/build native sources | Meson or CMake, Ninja, compilers and the project's native libraries |
| Build a Python wheel | The same native prerequisites, plus pip in the **selected build interpreter** |
| Capture compiler CPU and RSS | Linux, with explicitly selected compiler commands |
| Export experimental Parquet projections | The optional `build-anatomy[parquet]` extra |

On main, report diagrams are automatic when `dot` is available. `--include-graph`
requires it; `--no-graph` skips diagrams. `graph --format dot` exports graph source
without Graphviz. No diagram setting disables dependency analysis.

uvx installs the analysis tool, not your project's toolchain, BLAS or other
system libraries. Pixi is used to develop Build Anatomy itself; it is not required
to use the tool. Continue to the [quickstart](quickstart.md).
