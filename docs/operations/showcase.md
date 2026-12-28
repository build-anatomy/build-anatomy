# Operating the public showcase

The catalog has four rows: **Native · Meson** (Git, Cairo, HarfBuzz),
**Native · CMake** (Ninja, libjpeg-turbo, Catch2), **Python · meson-python**
(NumPy, SciPy, scikit-learn), and **Python · scikit-build-core** (PyZMQ, ONNX, RapidFuzz). Each project
has separate release and development reports, plus a comparison when both
reports contain compatible measurements. Native comparisons
show command duration, compiler CPU and peak RSS; wheel and extension-module
metrics apply only to Python projects.

**Build Reports** runs 24 fresh Linux ARM64 builds every Tuesday at 04:23 UTC
and on full manual dispatches. Release and dev share one runner per project
(12 jobs). Select **native_demos** for a native-only refresh (six jobs, 12 builds).
Ordinary main pushes and pull requests do not compile the showcase or deploy Pages.
A main push therefore does **not** update the public site. To force a refresh,
open **Actions → Build Reports → Run workflow**, select the default branch and
leave **native_demos** unchecked, or run:

```bash
gh workflow run build-reports.yml --ref main
```

For landing-page and comparison changes, select **assemble_only** (or pass
`-f assemble_only=true`) to reuse validated retained HTML without compiling.
It cannot update individual report templates or charts. Both channels of every
active project must already be retained; otherwise run a full refresh first.
Do not combine it with **native_demos**.

Overlapping refreshes queue rather than interrupt a publication. Report and data
artifacts retain their 90-day lifetime; missing slots and reports older than two
weeks produce publication warnings. The offline fixtures remain in regular CI. Publication waits for both matrices and
retains each project's latest successful artifacts, including after partial
failures or native-only refreshes. The separate PR comparison workflow remains
**meson-python only**.

Native reports publish at `native/{project}/{release,dev}/`; Python URLs remain
`{package}/{release,dev}/`. FreeType, Matplotlib, PyWavelets and scikit-image are
paused and hidden from the showcase, but their recipes and retained report URLs
remain available. Native
report artifacts contain the static site and compact measurements. The separate
`native-{project}-{channel}-data` artifact contains logs, source/build metadata and
raw measurement evidence, including on failure.

Native source snapshots are pinned in
[`native_projects.toml`](https://github.com/build-anatomy/build-anatomy/blob/main/src/build_anatomy/ci/native_projects.toml). They are
samples of release tags and default branches, not automatically updated upstream
heads. Cards show source dates; comparison pages label report-generation dates
separately. Both channels share setup options:

- Git keeps its executables, static libraries and generated headers. Rust,
  tests, documentation, GUI tools and optional integrations are disabled.
- Cairo retains Pixman, PNG, image, PDF and SVG support. Display/font backends,
  tests, benchmarks and documentation are disabled.
- HarfBuzz builds its core and subset libraries without optional integrations,
  utilities, tests or documentation.
- FreeType builds with Pixi's PNG/zlib, generated headers and no HarfBuzz, Brotli,
  bzip2 or tests. Its `zlib=system` option selects Pixi's library;
  `zlib=external` would instead build a source subproject.

- Ninja builds its executable and object libraries, with re2c provided by Pixi.
  GoogleTest downloads are avoided by disabling `BUILD_TESTING`. Ninja the
  **project being measured** is distinct from the installed Ninja **executor**.
- libjpeg-turbo retains shared/static libraries, tools, upstream test defaults,
  precision variants and SIMD. ARM64 builds use NEON; x86 builds may need NASM.
- Catch2 matches the `basic-tests` preset and builds Catch2, Catch2Main and SelfTest;
  it does not run the upstream tests. Examples, benchmarks and extra tests are off.

All builds use release settings, explicit compilers, compiler resource capture,
Ninja's default parallelism and no compiler cache. Meson uses
`--wrap-mode=nodownload`; CMake recipes avoid options that download dependencies. External libraries and tools are locked in the
`native-build` Pixi environment, separately from Python wheel dependencies.

```bash
pixi run -e native-build python -m build_anatomy.ci.native \
  --project freetype --channel release --output /tmp/freetype-report \
  --cc cc --cxx c++
```

Omitting `--channel` selects the pinned development snapshot. `--source PATH`
uses an existing clean checkout offline; its SHA and source date must match the
recipe, and a release checkout must also contain the matching tag. Set
`--site-url` when preparing a report for a nested deployment URL.

To refresh pins, fetch the upstream stable tag and default branch into a scratch
checkout. Record the full peeled commit SHA (`git rev-parse TAG^{commit}`), source
commit date (`git show -s --format=%cI SHA`), release tag date
(`git for-each-ref --format='%(taggerdate:iso-strict)' refs/tags/TAG`), branch name
and source version (or the GitHub release publication date for a lightweight
tag). Verify setup options at **both** revisions, update the pins
and options together, and build both channels. Update native dependencies with
Pixi and commit `pixi.lock` when needed. Never replace a failed fetch with a
moving branch or an unverified archive. Cairo's canonical fetch URL is
`https://gitlab.freedesktop.org/cairo/cairo.git`; a clean checkout supplied through
`--source` is useful when that host is unavailable locally.

## Python recipes

The Python catalog resolves latest stable non-yanked PyPI source releases with
SHA-256 and development branches to exact Git commits (including recursive
submodules). All six Python projects produce **unrepaired** wheels; these are
build measurements, not portable manylinux distributions. The separate
`cmake-wheel` Pixi environment is locked to CPython 3.13 for both channels:

- PyZMQ uses external conda-forge ZeroMQ/libsodium and its Cython backend;
  bundling is prohibited.
- ONNX uses external Protobuf/protoc and Abseil, with Python/native Protobuf
  compatibility checked. ONNX ML stays enabled; tests, unity builds and custom
  Protobuf builds are disabled.
- RapidFuzz must build compiled extensions. Dev submodules are checked; generated
  Cython sources in a release sdist are recorded separately from checkout inputs.

To add a Python project, add its repository in `ci/packages.py`, profile and
explicit dependency settings/checks in `ci/python_recipes.py`, and display entry
in `ci/landing.py`. Select its locked environment in the existing workflow
matrix. Test both channels before adding it to an active showcase group.

## Release selection


**Build Reports** refreshes the [twelve-project showcase](#operating-the-public-showcase)
in two channels. Each of the twelve jobs builds release and development
sequentially on the same runner, using separate fresh build directories and
compiler capture. This keeps each comparison on the same CPU model even when
GitHub assigns different hardware to jobs with the same runner label.
Native projects use checked-in release/dev pins.

For the three meson-python projects, `release` resolves the latest stable,
non-yanked source release on PyPI and pins its sdist URL/hash. `dev` resolves the
upstream default branch to an immutable Git commit and builds that checkout,
including submodules. Neither channel uses a prebuilt wheel or cached compilation.

Both channels use the same locked conda-forge compiler/Python environment,
`-O3` with debug disabled, and default Ninja parallelism. These package wheels
use pip's isolated build dependencies and are not auditwheel-repaired; the
separate PR workflow uses its manylinux wheel profiles. Exact source versions,
commits, compiler settings, and isolated dependency versions accompany each
report in `report-manifest.json` and `summary.json` and `comparison-details.json`.

Pages keeps the latest successful report independently at `PACKAGE/release/`
and `PACKAGE/dev/`, with both links on each project card. A failed build does
not replace the last successful report. Original `PACKAGE/` bookmarks point to
the available release (or development report if no release exists). Older
unversioned artifacts remain accessible during the transition. Artifacts have
90-day retention; a full **Build Reports** run refreshes all twenty-four reports.

## Retained evidence and trust

Reports and data artifacts have 90-day retention. Artifact storage is separate
from Git history: the workflows do not commit generated reports to a branch.
The publisher reconstructs the site from trusted default-branch workflow runs,
checks repository/event/workflow identity, rejects unsafe archives and publishes
static files without executing artifact code. Detailed PR hosting and retention
rules are in [PR operations](pr-reports.md#hosting-and-downloads).

Native `native-PROJECT-CHANNEL-report` and Python `PACKAGE-CHANNEL-report`
artifacts contain HTML and public comparison data. Native `*-data` and Python
`*-resources` artifacts contain logs, saved metadata and measurement evidence;
Python evidence can include the built wheel. Original source/object trees are
not retained. Hidden Ninja logs and CMake replies are included. Older raw
artifacts may be incomplete; use normalized archives for reliable offline replay.
Four core **Real Builds** checks upload only bounded seven-day failure diagnostics;
those artifacts are never eligible for publication.

## Ownership

The core owns build-system readers, drivers, capture, normalized archives,
analysis, the manual and four real integration checks. Showcase-specific recipes,
release/dev selection, PR jobs and final catalog assembly are kept separate so
they can move later. No hosted history, custom domain or new project routes are
currently configured.

## Documentation and rollout

The shared publisher builds the manual from its trusted source checkout after
catalog assembly and installs it at `docs/index.html`. Both catalog and PR
publications include it, with no second Pages deployment or upstream build.
The [publisher interface](https://github.com/build-anatomy/build-anatomy/blob/main/docs/ci-operations.md#documentation-publisher-interface)
describes its static tree, base URL input and independent staging procedure.

After merging documentation changes, dispatch **Build Reports** on main with
`assemble_only=true` if all release/dev artifacts are retained. Otherwise use a
full refresh; do not bypass the complete-catalog guard. Check the manual index,
a deep guide, search and example links, then verify the manual survives the next
manual PR-comparison publication. No repository settings change is required.
Deploy the documentation before releasing metadata that links to it.
