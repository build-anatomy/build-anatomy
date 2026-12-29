# Project recipes and release selection

Use this page to maintain the builds behind the public catalog. To refresh or
publish existing recipes, start with [Refresh the public showcase](showcase.md).

## The catalog

| Build type | Projects |
| --- | --- |
| Native · Meson | Git, Cairo, HarfBuzz |
| Native · CMake | Ninja, libjpeg-turbo, Catch2 |
| Python · meson-python | NumPy, SciPy, scikit-learn |
| Python · scikit-build-core | PyZMQ, ONNX, RapidFuzz |

Each project has release and development reports, plus a comparison when both
have compatible measurements. [Open the live cards]({{home}}) for the available
snapshots. FreeType, Matplotlib, PyWavelets and scikit-image have retained recipes
and URLs but are paused and hidden from the catalog.

## Native recipes

Native source snapshots are pinned in
[`native_projects.toml`](https://github.com/build-anatomy/build-anatomy/blob/main/src/build_anatomy/ci/native_projects.toml). They are
samples of release tags and default branches, not automatically updated upstream
heads. Cards show source dates; comparison pages label report-generation dates
separately. Both channels share setup options:

??? info "Git build switches"

    Git keeps its executables, static libraries and generated headers. Rust,
      tests, documentation, GUI tools and optional integrations are disabled.

??? info "Cairo build switches"

    Cairo retains Pixman, PNG, image, PDF and SVG support. Display/font backends,
      tests, benchmarks and documentation are disabled.

??? info "HarfBuzz build switches"

    HarfBuzz builds its core and subset libraries without optional integrations,
      utilities, tests or documentation.

??? info "FreeType build switches"

    FreeType builds with Pixi's PNG/zlib, generated headers and no HarfBuzz, Brotli,
      bzip2 or tests. Its `zlib=system` option selects Pixi's library;
      `zlib=external` would instead build a source subproject.

??? info "Ninja build switches"

    Ninja builds its executable and object libraries, with re2c provided by Pixi.
      GoogleTest downloads are avoided by disabling `BUILD_TESTING`. Ninja the
      **project being measured** is distinct from the installed Ninja **executor**.

??? info "libjpeg-turbo build switches"

    libjpeg-turbo retains shared/static libraries, tools, upstream test defaults,
      precision variants and SIMD. ARM64 builds use NEON; x86 builds may need NASM.

??? info "Catch2 build switches"

    Catch2 matches the `basic-tests` preset and builds Catch2, Catch2Main and SelfTest;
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

??? info "PyZMQ build switches"

    PyZMQ uses external conda-forge ZeroMQ/libsodium and its Cython backend;
      bundling is prohibited.

??? info "ONNX build switches"

    ONNX uses external Protobuf/protoc and Abseil, with Python/native Protobuf
      compatibility checked. ONNX ML stays enabled; tests, unity builds and custom
      Protobuf builds are disabled.

??? info "RapidFuzz build switches"

    RapidFuzz must build compiled extensions. Dev submodules are checked; generated
      Cython sources in a release sdist are recorded separately from checkout inputs.

To add a Python project, add its repository in `ci/packages.py`, profile and
explicit dependency settings/checks in `ci/python_recipes.py`, and display entry
in `ci/landing.py`. Select its locked environment in the existing workflow
matrix. Test both channels before adding it to an active showcase group.

## Release selection


**Build Reports** refreshes the [twelve-project showcase]({{home}})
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
the available release (or development report if no release exists). Artifacts have
90-day retention; a full **Build Reports** run refreshes all twenty-four reports.

