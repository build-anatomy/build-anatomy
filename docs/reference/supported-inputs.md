# Supported inputs and platforms

| Input/profile | Supported scope |
| --- | --- |
| Generic Ninja | Logs, manifests, timing and dependency analysis |
| Native Meson | Saved introspection, configured targets, flags, native drivers |
| Native CMake | Single-configuration **Ninja**, File API metadata, native drivers |
| meson-python | Meson metadata plus Python extension and wheel attribution |
| scikit-build-core | CMake metadata plus exact install/export evidence and wheel attribution |

CMake's Ninja Multi-Config, Make, Xcode and Visual Studio generators are unsupported.
Cargo is not a supported build profile. Python requires 3.11 or newer.

Timing analysis and archive replay are portable. Compiler CPU/RSS capture uses
Linux `wait4()` and is Linux-only. Live builds require an appropriate local
compiler and native dependencies; capture does not rewrite cross-compilation
toolchain files. Unsupported or incomplete observations are reported as such.

Managed native builds use release settings and Ninja. Wheel builds use pip and
the chosen backend. The [manual PR workflow](../operations/pr-reports.md) is
narrower: public meson-python projects on native Linux aarch64/x86-64 runners.
That workflow restriction is not a limitation of local scikit-build-core reports.
