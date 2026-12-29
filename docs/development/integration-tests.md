# Real-build integration checks

**Real Builds** runs four pinned upstream releases on every PR to main (including
forks), every main push, and manual dispatch: FreeType/Meson, Ninja/CMake,
PyWavelets/meson-python and PyZMQ/scikit-build-core. These checks complement the
fast offline fixtures in **CI**. They compile fresh sources, capture compiler
resources, and validate local HTML/JSON reports and size attribution. They never
publish Pages or upload built wheels. A failing matrix entry does not cancel its
siblings; newer PR revisions cancel superseded Real Builds runs.

The core-owned pins and minimal settings live in
[`tools/real-builds.toml`](https://github.com/build-anatomy/build-anatomy/blob/main/tools/real-builds.toml), independently of the twelve-project
showcase. Git tag checkouts must match the pinned commit; sdist bytes must match
the recorded SHA256 before extraction. No compiler outputs or upstream wheels
are cached. Pixi locks tools and native libraries; pip still resolves isolated
Python build dependencies from PyPI, so these are integration checks rather than
reproducible performance baselines. FreeType disables optional downloads; Ninja
disables GoogleTest; PyZMQ requires the installed ZeroMQ instead of bundling it.

Run individual checks on Linux (use fresh output directories):

```bash
pixi run build
pixi run -e native-build build
pixi run -e native-build real-build --project freetype --output /tmp/smoke-freetype
pixi run -e native-build real-build --project ninja --output /tmp/smoke-ninja
pixi run -e build-deps "$PWD/.pixi/envs/default/bin/python" tools/real_builds.py \
  --project pywavelets --output /tmp/smoke-pywavelets \
  --python "$PWD/.pixi/envs/build-deps/bin/python"
pixi run -e cmake-wheel "$PWD/.pixi/envs/default/bin/python" tools/real_builds.py \
  --project pyzmq --output /tmp/smoke-pyzmq \
  --python "$PWD/.pixi/envs/cmake-wheel/bin/python"
```

Use `--cc` and `--cxx` to select compilers explicitly; CI passes
`aarch64-conda-linux-gnu-cc` and `aarch64-conda-linux-gnu-c++`.
Each run writes `smoke.json` with stage timings and the local report path.
On failure, only bounded logs/metadata from `diagnostics/` are uploaded, as
`smoke-PROJECT-RUN-ATTEMPT`, with seven-day retention. For a transient network or
runner failure, use **Re-run failed jobs**; a local retry needs a new output path.
Update pins by checking the upstream tag's peeled SHA or the version-specific
PyPI JSON sdist URL/hash, inspecting backend and secondary-download changes, and
rerunning all four checks. Do not copy the showcase's moving release resolver.

## Optional ELF analysis

Ninja and PyWavelets collect Bloaty sections and assert successful executable and
wheel-member evidence respectively, including portable replay. FreeType and
PyZMQ remain uninstrumented controls in this workflow. The analyzer uses a
separate Pixi environment so its native dependencies do not affect wheel builds.

The local, network-free fixture gate covers the real adapter, standalone wheel
replay, and all four supported build profiles:

```bash
pixi run -e bloaty-smoke bloaty-smoke
```

This task requires Linux for its ELF compiler fixtures. Ordinary unit tests use
captured CSV and simulated failures, without requiring the executable. The
separate PyZMQ **showcase** collects sections for release and development; see
[binary analysis in CI](../guides/binary-sizes.md#use-in-ci).
