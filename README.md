# Build Anatomy

Build Anatomy helps you find what makes a build slow, memory-hungry or large.

**[Explore the live reports](https://build-anatomy.github.io/build-anatomy/)** ·
**[Read the documentation](https://build-anatomy.github.io/build-anatomy/docs/)**

> **Experimental:** APIs and output formats may change.

## What you can learn

- Which commands dominate compilation time and per-process memory use.
- Where dependencies limit parallelism or leave a long build tail.
- Which headers expose the most work to recompilation.
- How native binaries and Python extensions contribute to output size.
- What ships in a wheel: large binaries, tests, Python code, data and the remainder.
- Which targets a PR could affect, and how comparable measurements differ.

Reports are static HTML with sortable tables, compiler settings, dependency
diagrams and a timeline you can open in [Perfetto](https://ui.perfetto.dev/).
They work locally and as CI artifacts. You can also save observations for
reanalysis after cleaning the original build directory.

## Supported builds

- Native **Meson** and **CMake** projects using Ninja.
- Python wheels using **meson-python** or **scikit-build-core**.
- Generic **Ninja** logs and manifests for timing and dependency analysis.

CMake's Ninja Multi-Config generator is not supported. Compiler CPU/RSS capture
currently requires Linux; timing analysis and archive replay are portable.

## Quickstart

With Python 3.11+ and [uv](https://docs.astral.sh/uv/), summarize an existing build:

```bash
uvx build-anatomy analyze build/.ninja_log
```

To generate HTML with the published **0.1.0** release, install it in a Python
environment so Zensical's executable is also on PATH:

```bash
python -m pip install build-anatomy==0.1.0
build-anatomy report build/ -o build-report --no-graph
```

Open **`build-report/site/index.html`**. This reads the completed build; it does
not compile again. Omit `--no-graph` when Graphviz's `dot` is available on PATH.
For clean-build comparisons, start from a fresh Ninja log: accumulated or
compacted logs can mix measurements from different invocations.

The manual describes development main, **0.2.0.dev0**. Portable archives,
automatically optional Graphviz and improved isolated-tool rendering are not
in 0.1.0. To try those features:

```bash
uvx --from git+https://github.com/build-anatomy/build-anatomy \
  build-anatomy report build/ -o build-report
```

See the [installation guide](https://build-anatomy.github.io/build-anatomy/docs/getting-started/installation/)
for persistent installations and version choices, or the
[quickstart](https://build-anatomy.github.io/build-anatomy/docs/getting-started/quickstart/)
for an example that needs no compiler.

## Choose a guide

- [Inspect an existing build](https://build-anatomy.github.io/build-anatomy/docs/guides/existing-builds/)
- Build native projects with [Meson](https://build-anatomy.github.io/build-anatomy/docs/guides/meson/)
  or [CMake](https://build-anatomy.github.io/build-anatomy/docs/guides/cmake/)
- Build wheels with [meson-python](https://build-anatomy.github.io/build-anatomy/docs/guides/meson-python/)
  or [scikit-build-core](https://build-anatomy.github.io/build-anatomy/docs/guides/scikit-build-core/)
- [Capture compiler CPU and memory](https://build-anatomy.github.io/build-anatomy/docs/guides/compiler-resources/)
- [Save and replay portable archives](https://build-anatomy.github.io/build-anatomy/docs/guides/portable-archives/)
- [Add reports to CI](https://build-anatomy.github.io/build-anatomy/docs/guides/continuous-integration/)
- [Understand the measurements](https://build-anatomy.github.io/build-anatomy/docs/getting-started/understanding-reports/)
- [Look up CLI options](https://build-anatomy.github.io/build-anatomy/docs/reference/cli/)

Reading logs needs no compiler. Managed builds need the project's native tools
and libraries; wheel builds additionally need pip in the selected build Python.
uvx supplies the analyzer, not your project's toolchain. CPU/RSS requires capture
before compilation and cannot be recovered from a timing log. See
[prerequisites](https://build-anatomy.github.io/build-anatomy/docs/getting-started/installation/#prerequisites-depend-on-the-task).

The [showcase operations guide](https://build-anatomy.github.io/build-anatomy/docs/operations/showcase/)
explains the twelve example projects and refresh workflows. The
[PR report guide](https://build-anatomy.github.io/build-anatomy/docs/operations/pr-reports/)
covers manual comparisons. These are separate from adding analysis to your own CI.

## Contributing

Use [Pixi](https://pixi.sh/) in a source checkout:

```bash
pixi run build
pixi run test
pixi run docs-build
pixi run docs-serve
```

The manual exports to `build/docs-site/`; preview it at
`http://127.0.0.1:8000/docs/`. See
[contributor instructions](https://build-anatomy.github.io/build-anatomy/docs/development/contributing/)
for lint, typing, integration checks and documentation changes.
[Issues and feedback](https://github.com/build-anatomy/build-anatomy/issues) are welcome.

## License and credits

Build Anatomy's original code is [MIT licensed](https://github.com/build-anatomy/build-anatomy/blob/main/LICENSE).
The vendored [ninjatracing](https://github.com/nico/ninjatracing) converter is
Apache-2.0 licensed; vendored [Tablesort](https://github.com/tristen/tablesort) is
MIT licensed. Their license texts ship with the distribution, whose combined
license expression is `MIT AND Apache-2.0`. Reports and this manual use
[Zensical](https://zensical.org/).
