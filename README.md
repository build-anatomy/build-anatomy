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
- What ships in any wheel, and which files explain changes in download or unpacked size.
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

To generate an HTML report:

```bash
uvx build-anatomy report build/ -o build-report
```

Open **`build-report/site/index.html`**. This reads the completed build; it does
not compile again. Dependency diagrams are included when Graphviz's `dot` is
available on PATH.
For clean-build comparisons, start from a fresh Ninja log: accumulated or
compacted logs can mix measurements from different invocations.

See the [installation guide](https://build-anatomy.github.io/build-anatomy/docs/getting-started/installation/)
for persistent installations and version choices, or the
[quickstart](https://build-anatomy.github.io/build-anatomy/docs/getting-started/quickstart/)
for an example that needs no compiler.

## Inspect or compare wheels

With the 0.3 development version, analyze local wheels from any backend or target
platform without installing them or retaining a build directory:

```bash
build-anatomy wheel inspect dist/package.whl --json snapshot.json --html wheel.html
build-anatomy wheel compare old.whl new.whl --html comparison.html
```

The HTML is a single offline file. JSON snapshots preserve the full inventory
for comparisons after the wheels have been removed. See the
[wheel analysis guide](https://build-anatomy.github.io/build-anatomy/docs/guides/wheel-analysis/)
for installation, matching wheel tags and interpreting changes.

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
