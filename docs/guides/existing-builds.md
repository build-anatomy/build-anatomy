# Inspect an existing build

Start here if another tool already ran Ninja. Reports never configure, compile
or install the project:

```bash
build-anatomy analyze build/.ninja_log
build-anatomy report build -o build-report
```

Open `build-report/site/index.html`. For graph source only:

```bash
build-anatomy graph --build-dir build --format dot -o dependencies
```

## Existing directory or fresh build?

An existing directory can be analyzed immediately. To configure and measure a
new build, use the guide matching your project's backend:

| Project | Fresh-build profile | Guide |
| --- | --- | --- |
| Native Meson | `meson` | [Meson](meson.md) |
| Native CMake with Ninja | `cmake` | [CMake](cmake.md) |
| Python wheel with Meson | `meson-python` | [meson-python](meson-python.md) |
| Python wheel with CMake | `scikit-build-core` | [scikit-build-core](scikit-build-core.md) |

A fresh build requires the project's toolchain. Reading an existing build does
not. If the report says no Ninja inputs were found, point it at the **build**
directory rather than the source checkout, and check that cleanup has not
removed the log and manifests.

## Keep the evidence you need

| Available inputs | Analysis enabled |
| --- | --- |
| `.ninja_log` | Command durations, observed concurrency and timeline |
| `build.ninja` and included manifests | Dependencies, modeled critical path, graph |
| `meson-info/` | Meson targets, settings and installation metadata |
| `.cmake/api/v1/reply/`, `CMakeCache.txt` | CMake targets, toolchains and settings |
| `compile_commands.json` | Detailed compile invocations and repeated-source diagnostics |
| `.ninja_deps` and original outputs, or a matching dependency snapshot | Transitive headers and generated-input ordering |
| Capture records and unchanged outputs | Compiler CPU/RSS association |
| Supplied wheel | Package Size and wheel diagnostics |

Keep nested Ninja manifests. Partial inputs produce partial analysis and coverage
notes, not fabricated measurements. A CMake build without File API replies still
has Ninja analysis; see [preparing its query](cmake.md). No CMake invocation is
performed while reading it.

## Choose a profile only when needed

`--profile auto` detects Meson or CMake and available Python packaging evidence.
Use `--profile meson` or `--profile cmake` for an explicitly native view; use
`meson-python` or `scikit-build-core` for wheel-oriented analysis. A native `.so`
is not, by itself, evidence of a Python extension. Supply `--wheel` explicitly
when measuring a wheel produced outside a managed build.

## Clean versus incremental measurements

Ninja appends to `.ninja_log`. Build Anatomy infers the latest invocation from
falling completion timestamps. Ninja log compaction can erase those boundaries;
a compacted log can describe a mixture of executions. For reliable clean-build
measurements, archive or remove the old log **before** a clean build.

Incremental reports describe the commands actually completed. Unbuilt targets
and failed commands do not acquire estimated duration. Full-build costs cannot
be inferred from a small incremental build. Record the invocation and settings
alongside any result you intend to compare.

Generate or [save the report inputs](portable-archives.md) before cleaning objects.
Replaying a normalized archive differs from rereading copied raw evidence: the
archive retains accepted observations and sizes even after original files vanish.
