# Operating PR comparison reports

These instructions operate the public showcase workflows or a fork of them.
To add a report to your own project’s existing job, see [CI integration](../guides/continuous-integration.md).

Use **Actions → PR Build Report → Run workflow** on the default branch. Inputs:

| Input | Default | Meaning |
| --- | --- | --- |
| `repository` | `scipy/scipy` | `scipy`, `numpy`, or a public `owner/repository` |
| `pr` | required | Pull request number in that repository |
| `architecture` | `aarch64` | Native `aarch64` or `x86_64` runner |
| `baseline` | enabled | Build the merge-base; when disabled, reuse a recent published development build |

For example, from an authenticated GitHub CLI:

```bash
gh workflow run pr-reports.yml -R build-anatomy/build-anatomy \
  -f repository=scipy -f pr=26979 -f architecture=aarch64 -F baseline=true
```

Only people with repository write access can dispatch the workflow. It accepts
public **Meson-Python** projects; it is not a generic runner for every Python
build backend. SciPy and NumPy profiles select their declared `openblas32` and
`openblas64` dependency groups respectively. Other Meson-Python projects use
`build-system.requires`, an optional `build` dependency group, and backend build
requirements. Extra system dependencies or special wheel preparation need an
adapter in `src/build_anatomy/ci/wheel.py`; project CI hooks are not run.
The SciPy/NumPy profiles require their modern dependency-group configuration.

The controller resolves immutable head and merge-base commits before building.
It builds base, then head, on the same runner in separate, fresh containers using
pinned manylinux_2_28 images and CPython 3.13. Meson receives `buildtype=release`,
`optimization=3`, and `debug=false`; inherited optimization/debug flags and
compiler caches are disabled. Ninja keeps its default parallelism. Submodules
are checked out recursively at their recorded revisions. Wheels are repaired
with auditwheel, so the wheel metric measures the resulting distributable file.
This reproduces the release compilation profile, not every detail of each
project's release CI (for example, its frozen dependency lock or post-build hooks).

With `baseline=false`, only the PR head is built. The controller snapshots the
latest published development report for that repository and architecture if it
was resolved within the preceding **seven days**. The report identifies the
branch (usually `main`), commit, date, and build environments: this is an
approximate comparison against a separate run, not the PR's merge-base. The
regular development reports currently use conda-forge Python/compilers, while
PR reports use manylinux, so differences cannot be attributed solely to the PR.
Wheel sizes are shown without a percentage change when one is repaired and the
other is not. The snapshot is retained in `comparison.json`; subsequent `main`
builds do not change it. If no suitable baseline exists, the page explains why
and shows head measurements only, without starting an extra build.
Locally or for custom domains, use `--reports-url` (or `REPORT_SITE_URL`) to
override the default GitHub Pages site URL.

Compiler capture wraps the actual wheel backend inside the container. Reports
are generated before build files are removed so measurements can be matched to
outputs. Both builds record dependency versions, compiler versions, CPU and
container limits, release-flag checks, raw resource records, and Ninja/Meson
metadata. A dependency difference is highlighted in the comparison. Deliberate
per-target optimization overrides are recorded in the metadata.

The landing page links complete reports and Perfetto traces, and compares
per-target **duration, CPU time, and peak process RSS**, extension cumulative
times and sizes, and repaired wheel size. Added/removed targets remain distinct;
missing measurements are not zero. Compiler CPU excludes unmeasured generators
and other build overhead. RSS is a per-process high-water mark within a command,
not the sum of overlapping processes. A single pair of builds is useful for
large changes; small differences need repeated runs. Failed builds retain logs
and any partial report, but do not produce a misleading performance comparison.
The Targets table includes targets taking at least **one second in either
build**, sorted by the larger duration first. Extension modules are sorted by
their larger cumulative time. Comparisons against cached development reports
ignore only the CPython version tag when matching paths; hovering shows both
original paths. All raw targets remain available in the JSON and full reports.

### Hosting and downloads

Both **Build Reports** and **PR Build Report** have a `deploy` job with an explicit
`needs` dependency on their build jobs. They call the reusable **Publish Reports**
workflow within the same workflow run; there is no separate `workflow_run`
trigger. Configure this repository's Pages source as **GitHub Actions** once.
The publisher reconstructs the site from retained artifacts, keeping the latest
release/dev reports for each package and up to ten recent PR reports, under:

```text
prs/OWNER/REPOSITORY/PR/RUN_ID-ATTEMPT/ARCHITECTURE/
```

The existing package build workflow uses the same publisher, so neither kind of
report overwrites the other. Publication is serialized and bounded below the
Pages size limit. Reports disappear from the catalog after their underlying
artifacts expire and the next publication runs. The publisher checks the
originating repository, default branch, event, and workflow for every artifact;
it extracts static files and never executes artifact scripts or PR code.
The build jobs have read-only permissions; only the dependent deployment job
can deploy. Deployment runs only for default-branch scheduled catalog or manual builds, including
partial build failures, and is skipped for pull-request validation and cancelled
runs. The publisher accepts completed historical runs and the explicitly supplied
current run, whose build jobs have finished but whose deployment is still active.

Each manual run uploads two artifacts with 90-day retention:

- `pr-report-RUN_ID-ATTEMPT-ARCH`: browsable comparison and full report sites.
  Download, extract, and open `index.html`; sorting works offline.
- `pr-data-RUN_ID-ATTEMPT-ARCH`: wheels, dependency lists, logs, resource records,
  Meson metadata, and machine-readable comparison results. Object files, source
  trees, and build virtual environments are deliberately omitted.

Artifact downloads work even if Pages has not been configured or deployment
fails. The workflow run is linked from the comparison page. To run the same
controller locally on a matching Linux architecture with Docker installed:

```bash
pixi run build
pixi run python -m build_anatomy.ci.pr --repository numpy --pr NUMBER \
  --architecture aarch64 --output /absolute/path/to/new-report-directory
```

An optional `GH_TOKEN` avoids the anonymous GitHub API rate limit. It is used by
the host resolver and is not passed into the build containers. Build stdout is
saved in each revision's `container.log`; the raw artifact preserves it on failure.
