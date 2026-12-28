# Native CMake builds

**Ninja** is the supported generator. **Ninja Multi-Config** is not supported,
nor are Make, Xcode or Visual Studio. Auto detection also recognizes CMake.

```bash
build-anatomy build /path/to/source \
  --profile cmake --build-dir /tmp/cmake-build --output-dir /tmp/cmake-run \
  --capture --cc cc --cxx c++
build-anatomy report /tmp/cmake-build --profile cmake -o /tmp/cmake-replay
```

CMake defaults to `Release` and exports `compile_commands.json`. Repeat
`--setup-arg=-DNAME[:TYPE]=VALUE` for cache settings. Generator, directories,
toolchain files and compiler/launcher overrides are rejected; select compilers
with `--cc`, `--cxx`, `--fc` or their environment variables instead.

Managed builds prepare empty `codemodel-v2`, `cache-v2` and `toolchains-v1` files
in `.cmake/api/v1/query/client-build-anatomy/` **before** configuration. To
include metadata in a future independently managed build, create those query
files before its next configure. No CMake invocation or query creation occurs
during analysis. Existing trees without replies still provide Ninja timing,
graph, resource and dependency analysis, with a metadata coverage note.
Analysis reads only the current reply generation and accepts other File API clients.
Keep `.cmake/api/v1/reply/`, `CMakeCache.txt`, nested Ninja manifests and the log
for offline replay. Raw cache files stay in the data archive, never the public
site; only relevant cache fields are exported.

Capture uses executable compiler wrappers for GCC/Clang discovery, compilation
and linking, including paths with spaces. Configuration probes do not count as
build commands. Archive tools, assembly and external generators may be unmeasured;
CPU/RSS coverage stays explicit. Timing-only mode works without wrappers. Replay
without resource inputs preserves command/target attribution, with CPU and RSS
unknown. Reading a build does not rewrite it or save a new dependency snapshot.

CMake target pages keep ordered File API compile/link/archive **fragments**,
include paths and definitions separate from actual `compile_commands.json`
invocations. Neither represents implicit compiler defaults. Object libraries
retain their individual objects and shared work; they are not fictional archives.
Native module libraries are not assumed to be Python extension modules.
