# Build diagnostics

Is the build doing unnecessary work or shipping files you did not intend?

## Follow the evidence

If `common.cpp` appears in two 20-second compilations, inspect the consumers
and settings. Identical settings may suggest sharing the compilation; different
ABI or SIMD settings may require both. The 40 command-seconds identify repeated
work, not 40 seconds that a refactor would necessarily save on the clock.

The **Build diagnostics** page checks three common sources of trouble:

- **Repeated compilation:** uses `compile_commands.json` to group the same source
  across distinct output commands. It compares ordered compiler arguments and
  working directories, ignoring only output/dependency destinations. Includes,
  defines and ABI flags remain significant; opaque response-file commands are
  marked unknown. Each finding shows consumers, settings and measured work.
- **Missing generated-file ordering:** compares valid compiler-discovered inputs
  against the declared graph, including transitive paths, phony aliases,
  multi-output producers and available dyndep information. A discovered edge
  cannot satisfy its own declaration check. Missing coverage is shown explicitly.
- **Unexpected installed files:** checks the wheel for objects, static/import
  libraries, debug symbols, build intermediates, development caches and bytecode.
  It also checks candidate duplicate binaries by streaming their contents through
  SHA-256, after filtering on ZIP size and CRC. Nothing is extracted or executed.

Findings are prompts for review, not CI failures. Separate module state, compiler
variants and downstream development files may justify apparent duplication.
Repeated work is measured command time, not predicted elapsed-build savings.
Missing inputs are shown as unavailable or partial checks, never as a clean
result. Tables are sortable, detailed compilation evidence is expandable, and
`diagnostics.json` preserves the full findings in the report artifact.

Next: examine [target settings](targets-and-settings.md) or the
[dependency model](timing-and-parallelism.md) before changing the build.
