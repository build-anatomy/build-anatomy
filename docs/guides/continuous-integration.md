# Add reports to your CI

Generate the report **after compilation and before cleanup in the same job**.
Use the existing build directory; there is no need to compile again or give the
job Pages permissions. Upload `build-report/site/` as a workflow artifact.

The [complete GitHub Actions example](../assets/report-workflow.yml) configures a
CMake/Ninja project, builds it once and runs these additional steps:

```yaml
- name: Install report tool
  run: python -m pip install build-anatomy==0.1.0
- name: Report existing build
  run: build-anatomy report build -o build-report --no-graph
- uses: actions/upload-artifact@v7.0.2
  with:
    name: build-report
    path: build-report/site/
    retention-days: 7
```

This example pins the published release and uses a normal Python environment so
its Zensical executable is on PATH. It disables diagrams to avoid requiring dot.
Pin reviewed action versions or hashes according to your repository policy.
For current archive features, use a reviewed development commit until the next
release; see [Installation](../getting-started/installation.md).

Keep your project's compiler, libraries, CMake/Meson and Ninja setup. The example
assumes the Ubuntu runner supplies CMake, Ninja and a C++ toolchain; extra native
libraries are project-specific. For Meson, retain `meson-info/`. For CMake, make
File API queries before configuring, as the full example does. A Ninja log alone
still produces timing analysis.

## Optional richer measurements

Enable [capture](compiler-resources.md) before configuring a fresh Linux build
and pass `--resources` to `report`. Capture cannot recover CPU/RSS from an already
completed compilation. Supply `--wheel` for wheel size analysis. With development
main, save a [normalized archive](portable-archives.md) before cleanup if you need
later reanalysis; a static HTML artifact alone cannot replace that archive.

Read-only repository permissions are enough. Keep credentials out of build
commands and report metadata. Review reports and evidence before sharing: source
paths, compiler definitions, internal target names and logs can be sensitive.
Set an explicit retention period appropriate for your project.

For partial failed builds, decide whether to run the report step with an `if:`
condition and retain diagnostics. Missing measurements do not establish success.
This example uploads only successful reports and does not publish to Pages.

Operating the twelve-project catalog or the manual PR comparison service is a
separate task: see [showcase operations](../operations/showcase.md) and
[PR report operations](../operations/pr-reports.md).
