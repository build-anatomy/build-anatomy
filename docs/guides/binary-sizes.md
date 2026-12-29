# Explain growth inside native binaries

A wheel inventory identifies which extension or bundled library grew. Optional
[Bloaty](https://github.com/google/bloaty) analysis takes the next step: identify
executable code, constants, debug information and other ELF sections responsible
for that change. It supports Linux ELF executables and shared objects, including
standalone wheels from any backend. The report works offline after capture.

## Set up the analyzer

Bloaty is an external executable, not a Python dependency. Add it to the Pixi
workspace in which you run Build Anatomy:

```bash
pixi add bloaty
pixi run build-anatomy wheel inspect example.whl --bloaty --html example.html
```

For one-off use, install Bloaty separately and put its directory on `PATH`:

```bash
PATH=/path/to/bloaty/bin:$PATH uvx build-anatomy wheel inspect example.whl \
  --bloaty --json example.json --bloaty-out example.elf.json --html example.html
```

`--bloaty` captures complete section accounting. Without this option, ordinary
inventory commands do not run the analyzer or read binary payloads. An explicit
request requires Bloaty on `PATH`, even if the input turns out to be pure Python.

## Compare two wheels, then share the evidence

```bash
build-anatomy wheel inspect old.whl --bloaty \
  --json old.json --bloaty-out old.elf.json
build-anatomy wheel inspect new.whl --bloaty \
  --json new.json --bloaty-out new.elf.json
build-anatomy wheel compare old.json new.json \
  --baseline-bloaty old.elf.json --candidate-bloaty new.elf.json \
  --html changes.html --bloaty-out changes.elf.json
```

The last command needs neither wheels nor Bloaty. Share the self-contained HTML,
or the snapshots and sidecars for regeneration. Sidecars are bound to the exact
wheel SHA-256, member paths and sizes. They are never discovered implicitly.
`--json` retains the ordinary wheel format; `--bloaty-out` is a separate export.

For a live comparison, use `wheel compare old.whl new.whl --bloaty --html changes.html`.
Both inputs must be actual wheels. Live capture cannot be mixed with supplied
evidence; one-sided saved evidence shows coverage and inventory without deltas.

### Example: stripping debug information

Compare a wheel built with debug information against the same build packaged
with debug stripping enabled. In **Section changes**, `.debug_info`,
`.debug_line` and related sections should shrink or disappear. Select a binary
to inspect its individual changes; switch to VM size to see that debug data
usually contributes file bytes without a corresponding address-space increase.

A `.bss` increase has the opposite pattern: zero-initialized storage usually has
VM bytes but no file bytes. A wheel recompressed without changing its members
can have a different download size while every section delta remains zero.

## Read the measurements

| Measurement | Meaning |
| --- | --- |
| Section file bytes | Uncompressed bytes attributed within one ELF file, including Bloaty's synthetic header/gap buckets |
| Section VM bytes | Tool-reported virtual-address-space contribution; **not** runtime RSS or an estimate of resident memory |
| Wheel size | Complete compressed ZIP download, including ZIP overhead |
| Unpacked payload | Sum of uncompressed wheel members |
| Compiler peak RSS | Separately captured peak memory of the compiler process |

Section rows reconcile to each measured input's byte length. Never add file and
VM totals, sections and symbols, or build outputs and wheel contents. Packaging
may strip or repair a build output, so those two stages are kept separate.

Comparisons match the [wheel inventory's paths](wheel-analysis.md), not basenames.
Added/removed binaries, including renamed hashed libraries, remain distinct.
Section deltas require two complete measurements with matching tool identity,
ELF machine/class and options. A missing section then means zero; missing or
failed analysis never does. Aggregate deltas cover only comparable paired
binaries and are suppressed when selection policies differ.

## Capture a build before cleaning it

```bash
build-anatomy report build/ --bloaty -o report
build-anatomy save --build-dir build/ --wheel dist/example.whl \
  --bloaty --output saved-run
build-anatomy report --run saved-run -o replay-report
```

For fresh builds, add `--bloaty` to `build` with any supported profile: Meson,
CMake, meson-python or scikit-build-core. Capture runs after compilation and
before the archive is saved. It does not contribute to compiler timings or RSS.
The report's **Binary sizes** page links from target and extension pages.
Archived replay uses stored results automatically and rejects fresh capture.
A cached archive without ELF evidence remains usable but cannot acquire it
without the original live inputs.

## Optional symbol detail

Use `--bloaty-symbols 20` instead of `--bloaty` to include up to 20 tool-reported
symbol groups per binary (maximum 100). Sections are always included. Names are
fully demangled and ranked by file size; `[Other]` and synthetic buckets account
for remaining bytes. Stripped binaries may have only such buckets. Symbol query
failure does not discard successful sections.

!!! note "Symbol names are private data"

    Symbol names can expose implementation details. Review reports before sharing
    them. A name missing from a top-N list does not establish removal. Symbol
    regression ranking, separate debug files and source-line attribution are not
    supported.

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

These are the defaults. All values must be positive integers. A live two-wheel
comparison shares one budget and one content cache. Unsupported, skipped,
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
builds; use standalone wheel comparisons for section deltas.
