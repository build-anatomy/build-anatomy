# Operating PR comparison reports

These instructions operate the public showcase workflows or a fork of them.
To add a report to your own project’s existing job, see [CI integration](../guides/continuous-integration.md).

Use **Actions → PR Build Report → Run workflow** on the default branch. Inputs:

| Input | Default | Meaning |
| --- | --- | --- |
| `repository` | `scipy/scipy` | `scipy`, `numpy`, or a public `owner/repository` |
| `pr` | required | Pull request number in that repository |
| `architecture` | `aarch64` | Native `aarch64` or `x86_64` runner |
| `baseline` | enabled | Build the target branch tip; when disabled, reuse a recent published development build |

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

The controller fetches the target branch tip and PR head directly from Git.
It uses GitHub's synthetic merge only when its two parents match those pinned
revisions. GitHub's PR API and merge ref can lag behind the target branch;
otherwise the controller creates a local merge, labelled in the report. Closed
PRs and merge conflicts stop before building. A head that moves during resolution
is retried up to three times. The exact target-tip to merge diff drives attribution.
Both revisions are retained locally and checked out independently, so a later
force push cannot change the comparison.
It builds the target tip, then target + PR, on the same runner in separate, fresh containers using
pinned manylinux_2_28 images and CPython 3.13. Meson receives `buildtype=release`,
`optimization=3`, and `debug=false`; inherited optimization/debug flags and
compiler caches are disabled. Ninja keeps its default parallelism. Submodules
are checked out recursively at their recorded revisions. Wheels are repaired
with auditwheel, so the wheel metric measures the resulting distributable file.
This reproduces the release compilation profile, not every detail of each
project's release CI (for example, its frozen dependency lock or post-build hooks).

With `baseline=false`, only the tested PR merge is built. The controller snapshots the
latest published development report for that repository and architecture if it
was resolved within the preceding **seven days**. The report identifies the
branch (usually `main`), commit, date, and build environments: this is an
approximate comparison against a separate run, not a fresh target-tip comparison. The
regular development reports currently use conda-forge Python/compilers, while
PR reports use manylinux, so differences cannot be attributed solely to the PR.
Wheel sizes are shown without a percentage change when one is repaired and the
other is not. The snapshot is retained in `comparison.json`; subsequent `main`
builds do not change it. The cached branch must match the PR target branch.
Target-level PR attribution is suppressed unless the captured diff describes
exactly the cached and candidate revisions. Older reports remain explicitly
labelled as merge-base versus raw head comparisons. If no suitable baseline exists, the page explains why
and shows candidate measurements only, without starting an extra build.
Locally or for custom domains, use `--reports-url` (or `REPORT_SITE_URL`) to
override the default GitHub Pages site URL.

Compiler capture wraps the actual wheel backend inside the container. Reports
are generated before build files are removed so measurements can be matched to
outputs. Both builds record dependency versions, compiler versions, CPU and
container limits, release-flag checks, raw resource records, and Ninja/Meson
metadata. A dependency difference is highlighted in the comparison. Deliberate
per-target optimization overrides are recorded in the metadata.

The comparison links complete reports and Perfetto traces. Findings and target
tables consistently use **measured compiler/linker CPU time**, alongside peak
process RSS and output size. Overall build elapsed time has a separate summary
card: it measures how long the build took, while CPU measures compilation work.
Missing CPU measurements stay unavailable; partial totals are labelled and
never filled in with command elapsed times. Coverage counts compiler/linker
commands; generators and archive tools are outside the launcher's scope and
labelled **Not instrumented**, rather than missing compiler measurements.
Unfamiliar command types retain unknown coverage. Compiler CPU excludes
generators and other build overhead. RSS is a per-process high-water mark within
a command, not the sum of overlapping processes. A single pair of builds is
useful for large changes; small differences need repeated runs. Failed builds
retain logs and any partial report, but do not produce a misleading performance
comparison.
The summary starts with whole-build measurements and up to three evidence-backed
findings, ranked by absolute size, CPU or RSS change before rounding. Findings
omit CPU changes below one second, size changes below 1 KiB and RSS changes below
1 MiB; these are display thresholds, not statistical significance tests.
The target table defaults to evidence-backed
rows, with **All targets**, search and sorting by absolute change available.
Expand a target for both values and a sortable breakdown of its contributing
commands. Those commands are already included in the target total, so they do
not appear as independent top-level contributions. Shared prerequisites may
appear under several targets; do not sum target totals. Commands without a
recorded parent remain separate rows. Older reports with incomplete membership
data explicitly label partial or unavailable breakdowns. Full paths and
dependency evidence are available inside each target's details.
Positive and negative changes are printed explicitly as well as shown in bars.
Output identities are used for matching; ambiguous pairs are reported rather
than joined by basename. Cached development comparisons ignore only the CPython
version component when matching output paths, preserving both original paths in
the details and rejecting ambiguous matches. This does not restore PR attribution
for a different revision pair. All measurements remain in the JSON and full reports.

### Hosting and downloads

**CI** is the sole Pages publisher, after validation passes on a push to `main`.
The report workflows only upload artifacts. Configure the repository's Pages
source as **GitHub Actions** once. Main CI calls the reusable **Publish Reports**
workflow to rebuild the documentation and assemble the latest retained release/dev
reports and up to ten recent PR reports, under:

```text
prs/OWNER/REPOSITORY/PR/RUN_ID-ATTEMPT/ARCHITECTURE/
```

New PR reports are downloadable immediately. Their public links appear at the
next main deployment. To publish sooner, rerun the latest successful main CI
run, including assembly; retrying only the final Pages deploy job reuses the
previous site artifact. This does not rebuild upstream projects.

The publisher reconstructs the whole site, so documentation and reports do not
overwrite one another. Publication is serialized and bounded below the Pages
size limit. Reports disappear from the catalog after their underlying artifacts
expire and the next publication runs. The publisher verifies repository, default
branch, event and workflow for each artifact and accepts only completed report
runs in this flow. It extracts static files without executing artifact scripts
or PR code. Build jobs have read-only permissions; only main CI's dependent
publication jobs receive Pages permissions. PR validation, manual report jobs
and scheduled report jobs cannot deploy.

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

### Interpreting affected targets

The default selection uses changed source/header dependencies and observed
changes to build outputs, inputs or comparable compiler/linker arguments.
Generated outputs connect their producers to downstream consumers. Immediate
recorded inputs are distinguished from transitive consumers; order-only and
regeneration edges do not establish content influence. A compiler's header
list is transitive include evidence, not an include-tree hierarchy.

Build-definition changes without that evidence remain conservative candidates
under **Possible configuration effects only**. A root `meson.build` edit alone
does not put every compilation in the headline selection. Missing argument or
dependency capture is reported as unknown, not proof that nothing changed.
Arguments are compared in order after normalizing recorded source/build roots;
unresolved response files and differing external paths limit that comparison.
Public evidence contains fingerprints, not raw commands or private flag values.


### Wheel contents and optional ELF attribution

Before cleaning each build, the controller retains a fingerprinted inventory of
the single final wheel used for the size metric. Paired inventories produce a
linked, self-contained wheel comparison. The PR page lists a few large unpacked
member changes; the detail page also provides compressed sizes and directory
and category views. Missing or ambiguous wheels, differing repair stages and
older reports without inventories are explicitly identified.

The manual workflow uses the existing Bloaty Pixi environment to capture ELF
sections once per wheel, after compilation and linking measurements finish.
Local runs opt in with `--bloaty`; ordinary reporting and replay need no Bloaty
installation. Missing tools, partial coverage and incompatible evidence leave
the wheel inventory comparison usable. No binaries are copied into the browsable
site, and publication does not run analyzers.

Expand **What grew?** under a changed native member for up to three grouped
section contributions, with a remainder when needed. These are unpacked ELF
file bytes, not compressed download bytes or runtime memory use. Code/data
categories use conventional section names. The detailed ELF page retains raw
section names and both file and VM changes, including decreases. Added/removed
or unmeasured binaries do not receive invented section deltas. The saved
`comparison.json` includes the validated wheel observations and optional
evidence so the pages can be regenerated after deleting the original wheels.
