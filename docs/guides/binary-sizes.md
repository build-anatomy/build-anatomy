# Explain native binary contents

Optional [Bloaty](https://github.com/google/bloaty) analysis adds an **ELF section
analysis** page to build reports. Start from a native target or Python extension
to inspect its executable code, constants, debug information and other sections.
This view supports Linux ELF executables and shared objects and remains usable
after the build directory is removed.

ELF detail is confined to build reports. Standalone wheel HTML focuses on package
and file sizes; it does not display Bloaty results.

## Set up the analyzer

Bloaty is an external executable, not a Python dependency. Add it to the Pixi
workspace in which you run Build Anatomy:

```bash
pixi add bloaty
pixi run build-anatomy report build/ --bloaty -o report
```

For one-off use, install Bloaty separately and put its directory on `PATH`:

```bash
PATH=/path/to/bloaty/bin:$PATH uvx build-anatomy report build/ --bloaty -o report
```

`--bloaty` captures complete section accounting. Build outputs with embedded
debug information also get a bounded source-file breakdown when Bloaty can read
the debug format. Without this option, ordinary commands do not invoke the analyzer. An explicit request requires Bloaty on `PATH`.

## Inspect a real build

Open **ELF section analysis**, or follow **View ELF sections** from a target or
extension page. The overview groups file bytes into code, constants, writable
data, debug information and other content. Each binary has the same composition
bar; the inventory and initial selection prioritize VM size so debug-only bytes
do not dominate. Filtering helps focus on one subsystem.

Select a binary for both file and VM sizes by category. Expand **All ELF sections**
for the underlying names. Categories use conventional section names, not inferred
permissions; unrecognized sections stay in Other alongside metadata, headers and
gaps. The category totals account for all measured bytes.

Start with the file composition: are most bytes code, data or debug information?
For example, large `.debug_info` and `.debug_line` sections may explain why a
local debug build is much larger than its stripped release wheel. A large `.text`
section instead points toward compiled code; optional symbol detail can help
identify which functions or template instantiations contribute to it.

Check the build's actual compiler settings before drawing conclusions. A
`debugoptimized` build is not representative of a stripped wheel. Section sizes
alone do not establish which code is unnecessary or safe to remove.

## Save and replay

```bash
build-anatomy save --build-dir build/ --wheel dist/example.whl \
  --bloaty --output saved-run
build-anatomy report --run saved-run -o replay-report
```

Omit `--wheel` for native projects. For fresh builds, add `--bloaty` to `build`
with any supported profile: Meson, CMake, meson-python or scikit-build-core.
Capture runs after compilation and before the archive is saved. It does not
contribute to compiler timings or RSS. Build outputs and wheel contents remain
separate because stripping and repair can change their contents.

Archived replay needs neither Bloaty nor the binaries and rejects fresh capture.
A cached archive without ELF evidence remains usable but cannot acquire it
without the original live inputs.

## Read the measurements

| Measurement | Meaning |
| --- | --- |
| Section file bytes | Uncompressed bytes attributed within one ELF file, including Bloaty's synthetic header/gap buckets |
| Section VM bytes | Tool-reported virtual-address-space contribution; **not** runtime RSS or an estimate of resident memory |
| Wheel size | Complete compressed ZIP download, including ZIP overhead |
| Unpacked payload | Sum of uncompressed wheel members |
| Compiler peak RSS | Separately captured peak memory of the compiler process |

Section rows reconcile to each measured input's byte length. Never add file and
VM totals, sections/symbols/source-file views, or build outputs and wheel contents. Packaging
may strip or repair a build output, so those two stages are kept separate.

Comparisons match the [wheel inventory's paths](wheel-analysis.md), not basenames.
Added/removed binaries, including renamed hashed libraries, remain distinct.
Section deltas require two complete measurements with matching tool identity,
ELF machine/class and options. A missing section then means zero; missing or
failed analysis never does. Aggregate deltas cover only comparable paired
binaries and are suppressed when selection policies differ.

## Optional symbol detail

Use `--bloaty-symbols 20` instead of `--bloaty` to include up to 20 tool-reported
symbol groups per binary (maximum 100). Sections are always included. Names are
fully demangled and selected by VM size, keeping debug-only buckets from crowding
out loaded code and data; `[Other]` and synthetic buckets account
for remaining bytes. Stripped binaries may have only such buckets. Symbol query
failure does not discard successful sections.

!!! note "Symbol names are private data"

    Symbol names can expose implementation details. Review reports before sharing
    them. A name missing from a top-N list does not establish removal. Symbol
    regression ranking and source-line attribution are not supported.

## Source-file attribution

For build outputs, capture also asks Bloaty for up to 20 compilation units ranked
by VM size when `.debug_info` or `.zdebug_info` is present. This associates binary
bytes with translation units; it is **not** a measurement of compiler time or the
cost of parsing a header. Templates and inlined code may be attributed to the
including translation unit. Other and synthetic buckets preserve unattributed
bytes and units outside the shortlist.

No debug information is required for section composition or symbol-table analysis.
Stripped binaries can still expose exported names, but missing internal symbols
cannot be reconstructed. Source attribution reports its availability separately:
missing debug information or an unsupported DWARF format leaves other results
intact. Some Bloaty builds reject newer DWARF formats; a compatible analyzer or a
build using a supported format (for example GCC's `-gdwarf-4`) is needed for source
attribution. Build Anatomy does not change compiler flags or rebuild inputs.

Source and build roots are replaced with relative labels before saving. Unknown
absolute paths use opaque directory tokens to distinguish same-named external
files without publishing machine roots. Relative source names can still reveal
project structure, so review them before publishing.

Separate debug-file discovery and `--debug-file` inputs are not supported yet.
Source attribution is collected for build outputs, not standalone wheel exports.
All detail is saved in the run archive and remains available during offline replay.

## Coverage and resource limits

Wheel selection includes `.so` files (also versioned libraries and extensions
under tests) and executable entries in `.data/scripts`. Other extensionless
members, objects, static archives, PE and Mach-O files are outside this scope.
A plausible filename is only a candidate: ELF headers must identify an executable
or shared object. Native builds select configured final targets, exclude
intermediate objects and count hard-linked aliases once. Wheel paths count
separately even when their bytes are identical.

Capture is serial and largest-first. Limits apply before and during decompression;
partial reads count against the expanded-byte budget. Configure them in the
current directory's `build_anatomy.toml`, or select a file with `--config`:

```toml
[bloaty]
max_binary_bytes = 268435456     # 256 MiB per binary
max_total_bytes = 1073741824    # 1 GiB expanded input per operation
max_candidates = 256
max_tool_output_bytes = 33554432 # 32 MiB retained tool output; 8 MiB per invocation
timeout_seconds = 30           # per tool invocation
total_timeout_seconds = 300    # overall capture budget
```

These are the defaults. All values must be positive integers. A capture operation shares one budget and one content cache. Unsupported, skipped,
unavailable and failed binaries are shown with reasons; coverage includes both
candidate counts and bytes. Empty selections succeed. Individual failures
preserve ordinary results; if every attempted eligible binary fails, the command
writes requested outputs and then returns a failure status.

Selected members are copied to private temporary files, never installed or
executed. Bloaty is still an external native parser: inspect untrusted wheels in
an isolated, unprivileged environment. Raw tool output, local executable paths
and temporary files are not retained in evidence.

## Use in CI

Keep capture on the build runner, before cleanup; publish the generated HTML,
not binaries for a publisher to analyze. Sections add time, archive space and
HTML size, so measure these before broad rollout. The project enables sections
for the Ninja and PyWavelets integration jobs and the two PyZMQ showcase slots;
other builds remain controls. Public showcases do not collect symbols.
The existing paired showcase summaries do not yet compare ELF evidence across
builds; section deltas can be exported as JSON with the standalone wheel commands.

## Wheel evidence exports

Standalone wheel commands can collect and compare portable JSON evidence for
programmatic use, without adding ELF detail to their HTML reports:

```bash
build-anatomy wheel inspect old.whl --bloaty \
  --json old.json --bloaty-out old.elf.json
build-anatomy wheel inspect new.whl --bloaty \
  --json new.json --bloaty-out new.elf.json
build-anatomy wheel compare old.json new.json \
  --baseline-bloaty old.elf.json --candidate-bloaty new.elf.json \
  --bloaty-out changes.elf.json
```

The comparison needs neither wheels nor Bloaty. Sidecars are bound to exact wheel
SHA-256 digests, member paths and sizes; they are never discovered implicitly.
`--json` retains the ordinary wheel format; `--bloaty-out` is a separate export.
Live comparison with `--bloaty` needs two original wheels and cannot be mixed
with supplied evidence. One-sided evidence records coverage without deltas.
