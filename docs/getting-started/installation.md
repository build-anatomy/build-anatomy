---
hide:
  - toc
---

# Installation

Build Anatomy is available on [PyPI](https://pypi.org/project/build-anatomy/) and
requires **Python 3.11 or newer**. The quickest way to try it is with
[uvx](https://docs.astral.sh/uv/guides/tools/), without a repository checkout or
permanent installation. Choose your preferred tool below.

=== "uvx"

    Run the command in an isolated environment:

    ```bash
    uvx build-anatomy --help
    ```

    For repeated use, install the command on your PATH:

    ```bash
    uv tool install build-anatomy
    ```

=== "Pixi"

    In a [Pixi workspace](https://pixi.sh/), add Python and the PyPI package:

    ```bash
    pixi add "python>=3.11"
    pixi add --pypi build-anatomy
    pixi run build-anatomy --help
    ```

    To start a new workspace first, run `pixi init build-analysis`, then
    `cd build-analysis`.

=== "pipx"

    Install an isolated command with [pipx](https://pipx.pypa.io/):

    ```bash
    pipx install build-anatomy
    build-anatomy --help
    ```

=== "pip"

    In an activated Python virtual environment:

    ```bash
    python -m pip install build-anatomy
    build-anatomy --help
    ```

=== "Conda"

    Create a Conda environment, then install Build Anatomy from PyPI:

    ```bash
    conda create -n build-analysis -c conda-forge "python>=3.11" pip
    conda activate build-analysis
    python -m pip install build-anatomy
    build-anatomy --help
    ```

Continue with the [quickstart](quickstart.md) to analyze a build and generate
an HTML report. With uvx, prefix commands with `uvx`; in a Pixi workspace, use
`pixi run`.

## Install from GitHub

To try unreleased changes, install the default branch (requires Git):

```bash
uv tool install --force \
  --from git+https://github.com/build-anatomy/build-anatomy build-anatomy
```

Append `@COMMIT` to the Git URL to select a specific revision. To edit the source
and run tests, see [Contributing](../development/contributing.md).

## Prerequisites depend on the task

| Task | Additional tools |
| --- | --- |
| Inspect or compare local wheels/snapshots | None; no build tools, installation or network needed |
| Read a log or replay a normalized archive | None; no compiler or pip is invoked |
| Render HTML | Zensical, installed as a Python dependency |
| Render dependency diagrams | Optional Graphviz `dot` on PATH |
| Discover live compiler dependencies | Ninja on PATH (or set `NINJA` to its executable) |
| Configure/build native sources | Meson or CMake, Ninja, compilers and the project's native libraries |
| Build a Python wheel | The same native prerequisites, plus pip in the **selected build interpreter** |
| Capture compiler CPU and RSS | Linux, with explicitly selected compiler commands |
| Export experimental Parquet projections | The optional `build-anatomy[parquet]` extra |

Report diagrams are automatic when `dot` is available. `--include-graph`
requires it; `--no-graph` skips diagrams. `graph --format dot` exports graph source
without Graphviz. No diagram setting disables dependency analysis.

Installing Build Anatomy supplies the analyzer and its Python dependencies.
Your project's compilers, BLAS and other native libraries must be installed
separately when you want to measure a new build.
