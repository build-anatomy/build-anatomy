---
hide:
  - toc
---

# Understand your build

Find what makes a build slow, memory-hungry or large. Start with a completed
Ninja build and turn its measurements into an explorable report.

<div class="manual-start" markdown="1">

## Generate your first report

```bash
uvx build-anatomy report build/ -o build-report
```

Open **`build-report/site/index.html`**. This reads your build; it does not compile
it again. [Follow the quickstart](getting-started/quickstart.md) for what to keep
in the build directory and what the report can tell you.

[No build directory yet?](getting-started/quickstart.md#no-build-directory-yet)
Try the small file-generation example—no compiler needed.

</div>

<div class="manual-routes" markdown="1">

<div markdown="1">

### Measure a fresh build

Choose native Meson or CMake, or a Python wheel backend. Capture CPU and memory
while the compiler runs.

[Choose a build guide](guides/existing-builds.md)

</div>
<div markdown="1">

### Understand a report

Find expensive work, follow dependencies and distinguish missing measurements
from zeroes.

[Read your measurements](getting-started/understanding-reports.md)

</div>
<div markdown="1">

### Add to CI

Analyze the build your job already performs, then upload a report before cleanup.

[Add to your CI](guides/continuous-integration.md)

</div>
</div>


<figure class="manual-figure">
  <object class="diagram-wide" data="assets/diagrams/quickstart.svg" type="image/svg+xml" aria-label="A small build with two independent inputs"><a href="assets/diagrams/quickstart.svg">A small build with two independent inputs</a></object>
  <object class="diagram-narrow" data="assets/diagrams/quickstart-narrow.svg" type="image/svg+xml" aria-label="A small build with two independent inputs"><a href="assets/diagrams/quickstart-narrow.svg">A small build with two independent inputs</a></object>
  <figcaption>Two workers can prepare independent inputs at once. The combine step waits for both. Timings are illustrative; try the quickstart to measure your own run. <a href="assets/diagrams/quickstart.svg">Open full-size diagram</a>.</figcaption>
</figure>

## Explore a real build

Compare native executables and libraries in the [Ninja report]({{native_example}}),
or explore Python extensions and wheel contents in the [SciPy report]({{python_example}}).
The [live catalog]({{home}}) covers twelve projects and four build backends.

## Find a specific answer

- [Installation](getting-started/installation.md): uvx, Pixi, pipx, pip or Conda.
- [CLI reference](reference/cli.md): find a command or option.
- [Troubleshooting](reference/troubleshooting.md): a symptom, a check and a fix.
- [Operate this showcase](operations/showcase.md): refresh measurements and publish retained reports.

Build Anatomy is experimental; CLI options and data formats may change.
