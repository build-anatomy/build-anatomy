# Build Anatomy documentation

Find what makes a build slow, memory-hungry or large. Build Anatomy reads Ninja
logs and available Meson or CMake metadata, then produces a static HTML report.

- **Have a build directory?** [Generate your first report](getting-started/quickstart.md).
- **Need a measured build?** Follow the [Meson](guides/meson.md),
  [CMake](guides/cmake.md) or [wheel](guides/meson-python.md) guide.
- **Adding to CI?** [Analyze the build you already run](guides/continuous-integration.md).
- **Looking for an option?** Use the [CLI reference](reference/cli.md).
- **Need the tools?** [Choose an installation](getting-started/installation.md).
- **Looking at a report?** [Understand its measurements](getting-started/understanding-reports.md).
- **Want examples?** Explore a [Python build]({{python_example}}), a
  [native build]({{native_example}}), or the [live catalog]({{home}}).

These pages document development main (`0.2.0.dev0`). Build Anatomy is experimental;
CLI options and data formats may change. The installation guide distinguishes the
published release from development features.
