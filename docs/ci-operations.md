# CI operation and ownership

The regular **CI** suite remains independent of the public showcase. **Real
Builds** adds four pinned release integrations on PR open/update/reopen and main
pushes, including fork PRs under normal GitHub approval policies. The existing
security and PyPI release workflows keep their own triggers. No showcase jobs
run on ordinary pushes, PRs or version tags.

## Refreshing the public site

**Build Reports** refreshes release/dev together weekly (Tuesday, 04:23 UTC), or
on a default-branch manual dispatch. The channels share a runner per project to
avoid CPU-model differences: 24 builds in 12 matrix jobs. Full refreshes queue;
the shared publisher serializes catalog and manual PR-report deployments without
cancelling an active publication. Each slot falls back to its latest retained
successful report after a partial failure.

Use the Actions UI on `main`, or:

```bash
# Build all twelve projects, both channels, then assemble and publish.
gh workflow run build-reports.yml --ref main
# Build only native projects, retaining Python and PR reports.
gh workflow run build-reports.yml --ref main -f native_demos=true
# Reassemble validated retained HTML, without any upstream compilation.
gh workflow run build-reports.yml --ref main -f assemble_only=true
```

`native_demos` and `assemble_only` are mutually exclusive. Assembly-only requires
valid retained release and dev reports for every active showcase project; if an
artifact expired or a slot was never built, run a full refresh first. A failed
assembly never uploads a replacement Pages artifact. Ordinary full/native-only
builds still allow partial catalogs and warn about missing slots. Reports older
than 14 days warn in the log and publication summary. The job summary and
`publication-summary.json` distinguish current-run reports from retained ones;
build job summaries show both channel outcomes and available stage durations.

**Assembly is not rendering.** It copies existing report HTML, regenerates the
landing page and release/dev comparisons, and retains PR sites and deep links.
It cannot apply new per-report templates, navbar assets or charts to old HTML.
Use a full refresh for those changes. The assembly reader never configures or
compiles an upstream project.

Reports and build evidence retain 90 days. Existing repository artifacts were
checked on 2026-12-28 and have 90-day expiry dates. No retention limits were
changed. Repository rulesets were empty; the GitHub integration could not read
classic branch protection. Verify that **Build Reports** is not a required check
before merging this trigger change. New checks are **Real Builds**' four named
project/profile matrix entries; existing core check names are unchanged.

## Replay inventory

| Artifact | Evidence available | Limitations |
| --- | --- | --- |
| `native-PROJECT-CHANNEL-report` | Rendered site, `summary.json` and `comparison-details.json`, validated identity | HTML reuse only; no build graph or raw capture |
| `native-PROJECT-CHANNEL-data` | `run/data/build` with Ninja log/manifests, Meson introspection or CMake File API replies, compiler dependency snapshot; capture records, metadata, logs, metrics | No original source, objects or installed binaries; output sizes cannot all be recomputed |
| `PACKAGE-CHANNEL-report` | Rendered site, metrics and validated identity | HTML reuse only |
| `PACKAGE-CHANNEL-resources` | `data/build`, `data/resources`, built wheel, dependency records, packaging/symbol evidence, logs and metrics; top-level resource and diagnostic copies | Same absence of source/objects; extension output file sizes need saved metrics or wheel attribution |
| `smoke-PROJECT-RUN-ATTEMPT` | At most 8 MiB of text diagnostic tails on failure, seven days | Deliberately not replayable; never accepted by the publisher |

Python resource uploads now explicitly include hidden files. Previously the
upload action could exclude `.ninja_log` and `.cmake/api` despite their inclusion
in the local archive. Native uploads already included them. Older Python
artifacts cannot be assumed replayable; never compensate by silently building.

Offline native Meson and Python scikit-build-core integration tests now copy the
uploaded data layout, remove the original build/run, and reanalyze **and render**
from the relocated metadata, capture and (for Python) wheel. They verify command
and extension identities, Ninja timing, wheel sizes and retained raw capture.
CPU/RSS replay is explicitly **not** complete: `attach_resources()` checks original
output paths and live file signatures to reject stale measurements. With those
objects removed, records remain present but unmatched. The tests assert that
limitation; saved `summary.json` and `comparison-details.json` still contains the original CPU/RSS results. Native CMake and
meson-python also retain their existing reader/driver tests. Archived readers
use saved dependency/symbol evidence and never configure the project.

Legacy raw catalog replay remains limited: raw CPU/RSS needs an archive-aware identity
and signature design; saved metrics retain output sizes that cannot be re-derived
after objects are removed; old artifacts may lack hidden metadata;
and retained diagnostic trees vary by generation. Portable normalized archives avoid these raw-replay limitations: save before
cleanup, then validate/analyze/render with `--run`. See [portable data](data-model.md).
No privileged replay controller or implicit recompilation is added.

## Measuring the rollout

The plan's baseline is 48.35 summed runner-minutes for a complete showcase plus
publication, and 3.82 minutes for the unchanged core suite. The provisional
four-smoke target is 2.7–2.9 runner-minutes, or about 6.5–6.8 including core CI.
These are job-time totals, not workflow latency or billed minutes.

Local validation on the four-CPU Linux ARM64 container, with installed Pixi
environments and default Ninja parallelism, completed all four checks:

| Project | Source → validated HTML/JSON elapsed |
| --- | ---: |
| FreeType 2.15.0 | 13.2 s |
| Ninja 1.13.2 | 10.8 s |
| PyWavelets 1.10.0 | 17.5 s |
| PyZMQ 27.3.0 | 7.9 s |

The sum is 49.4 seconds. The local runs were sequential; this is **not** a hosted
four-job workflow measurement. It excludes runner startup, environment install,
checkout of Build Anatomy and upload overhead. FreeType's measured compile stage
was 5.2 s; the 30–45 s hosted estimate remains to be verified. No timing threshold
is enforced in CI. Initial wheel checks caught a missing Graphviz tool path,
fixed by using the report environment for rendering; table values are clean
reruns with new upstream build directories.

The two sdist hashes were checked against the version-specific
[PyWavelets PyPI metadata](https://pypi.org/pypi/PyWavelets/1.10.0/json) and
[PyZMQ PyPI metadata](https://pypi.org/pypi/pyzmq/27.3.0/json), then enforced during
download. Inspection of their source and build logs found isolated Python build
dependencies (meson-python/Cython/NumPy, and scikit-build-core/Cython/packaging,
plus their transitive tooling). PyZMQ selected conda-forge ZeroMQ; bundled ZeroMQ
and sodium downloads are disabled and their absence is checked. FreeType uses
PNG/zlib from Pixi with Meson downloads disabled; Ninja disables GoogleTest.
These integration checks intentionally do not pin pip's secondary build tools.

After rollout, record the next five **Real Builds** PR runs, five main pushes,
and first scheduled **Build Reports** run. Include the corresponding core CI
runs to compare total cost, and report each workflow's elapsed span separately.
Fetch job start/end timestamps with the read-only helper:

```bash
pixi run python tools/ci_costs.py --run RUN_ID --run ANOTHER_RUN_ID \
  --output /tmp/ci-costs.json
```

It includes retried jobs and actual cancelled-job time, excludes skipped jobs,
and saves per-job durations so FreeType can be checked directly. Use completed
runs: an active job has no final duration yet. Keep cancelled cohorts separate
when comparing full-run averages. Hosted event delivery, fork approval, cold
caches, artifact upload, scheduled publication and the five-run sample remain
rollout checks; no workflows were dispatched as part of local implementation.

For **M** main pushes and **P** PR runs per week, provisional incremental work
over the unchanged core suite is `2.8 × (M + P) + 48.35` runner-minutes, versus
`48.35 × M` before. Exclude manual runs, adjust for cancellations and replace the
estimates with the measured cohort. Main pushes save catalog compilation;
PR validation deliberately gains coverage and cost.

## Ownership boundary for a later repository split

| Core Build Anatomy | Future showcase repository |
| --- | --- |
| Generic Meson/CMake and wheel drivers, capture | Upstream project lists and version policy |
| Normalized metadata, analysis and report rendering | Refresh workflows and catalog landing-page groups |
| General comparison logic | Retained catalog selection and Pages deployment |
| Four pinned real integrations and offline fixtures | Project-specific recipes and thin CI orchestration |

No modules or repositories move in this cost pass. A later showcase should use a
pinned published Build Anatomy wheel, tested outside the core checkout, with its
own artifact trust boundary. Seed and verify all 24 reports, comparisons, deep
links and partial-failure fallback before cutover. Decide where manual PR
comparisons live before splitting the shared publisher; do not introduce two
writers with incompatible catalogs. Core must remain independent of showcase
configuration. General interfaces missing from a clean wheel installation
should be identified before moving project adapters, not hidden behind a new
plugin API here.

## Validation of this change

Local checks passed: `pixi run lint`, `pixi run format-check`, `pixi run typecheck`
(0 errors, one pre-existing warning), `pixi run test` (614 passed, 15 skipped),
`native-smoke` (5 passed), `cmake-smoke` (13 passed), `scikit-build-smoke` (12 passed),
and browser tests (34 passed with the local Chromium runtime). `pixi run dist
--outdir tmp/cheaper-ci/dist` validated both archives and their clean installs.
All four real integrations passed as detailed above. Actionlint and
`git diff --check` passed.

The new workflow needs official lockfile generation with an authenticated
GitHub CLI. Following the maintainer's preference, generation is left for them:

```bash
gh actions-lock
gh actions-lock --verify
pixi run -e workflow-lint lint-workflows
```

The existing lockfile was not hand-edited. Until generation, offline zizmor and
`gh actions-lock --verify-local` report exactly the three uncovered action refs
in `real-builds.yml` (checkout, setup-pixi, upload-artifact). Do not merge without
resolving that coverage check. No required checks, repositories, branch policies,
Pages deployment, PyPI publication or live workflow dispatch were changed/run.
