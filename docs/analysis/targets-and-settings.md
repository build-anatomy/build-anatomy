# Targets and compiler settings

Which target is worth optimizing when several targets share a library?

## A shared-library example

Suppose a shared prerequisite has 30 s of measured work and two consumers each
have 10 s of their own. Each consumer shows 40 s **Including prerequisites**,
but the distinct measured work is 50 s, not 80 s. Inspect own work and the shared
prerequisite before attributing the build cost to either consumer.

These are illustrative command durations, not predicted elapsed-time savings.
Check the [critical path](timing-and-parallelism.md) to understand overlap.

## Own work and prerequisite work

**Build targets** lists libraries, executables, modules and generated outputs.
**Own work** excludes prerequisite targets. **Including prerequisites** counts the
union of measured commands in the target's Ninja closure, including ordering
prerequisites. Shared work appears under multiple consumers: never sum inclusive
rows. Unbuilt prerequisites add no measured work to an incremental report.

Output size always covers the target's own build-tree outputs, not installed
package size. Unknown sizes remain unknown after cleanup unless saved first.
Object libraries retain their objects and shared work, not a fictional archive.
Python **Extension modules** adds exact packaging attribution; native MODULE
libraries alone are insufficient evidence of Python extensions.

## Compiler and linker settings

Each native-target and extension-module page includes its compiler and linker settings from
`meson-info/intro-targets.json`, the saved equivalent of `meson introspect
--targets`. Meson's Ninja backend groups sources by language and parameter
list; the report preserves these groups, including source-specific variants.
It does not substitute global build options or reconstruct Ninja commands.

Code-generation flags are shown first. Definitions, diagnostics, include paths,
source lists and complete ordered parameters are expandable. Linked build
targets have separate sections so a library's flags are not mistaken for its
consumer's flags. Each page exports a `.settings.json` file. No extra Meson
invocation is needed; retain the `meson-info` directory with the build artifacts.
These are configured parameters, with paths normalized by Meson where applicable;
implicit compiler defaults and external prebuilt-library settings are not inferred.

For CMake, File API compile/link/archive fragments and actual
`compile_commands.json` invocations remain distinct. Include paths and definitions
are shown separately. Neither captures implicit compiler defaults.

See it in the [native Ninja report]({{native_example}}) or [SciPy report]({{python_example}}).

## Binary contents

With optional [Bloaty capture](../guides/binary-sizes.md), target pages link to
measured ELF sections. Build outputs and packaged wheel members have separate
views because stripping and repair can change their contents.
