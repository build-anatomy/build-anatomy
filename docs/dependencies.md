# Lightweight installs and isolated execution

This series keeps Pixi for development and tests installed wheels with uv, using
Python 3.11 in the distribution environment. The optional Arrow projection stays
separate. No command installs missing tools or build dependencies automatically.

## Step 1: isolated reports

Zensical build and serve use the analyzer interpreter with isolated module
resolution. Graph rendering is automatic when dot is available; explicitly
requesting graphs requires it, and disabling graphs does not probe it. Extension
pages follow the same policy while retaining their compiler and dependency data.

Validation: 660 unit tests passed (16 skipped); lint and type checking passed.
Distribution checks exercise Python 3.11 wheel/sdist installs and both isolated
uv tool execution and persistent tool shims, without dependency scripts on PATH.
Zensical 0.1.7 is covered in Pixi and the current PyPI resolution by installed tests.

Adding uv to the dist environment required zstd 1.6 and corresponding libtiff,
libdeflate and linker package changes on Linux; other environments were retained.
