# Explain a wheel size change

Compare two local wheels to find which packages, bundled libraries or files
changed. No source checkout, build tools, wheel installation or network access
is needed. Wheels built for another operating system or architecture work too.

!!! info "Available in the 0.3 development version"

    These commands are newer than the 0.2 release. Use the
    [GitHub installation](../getting-started/installation.md#install-from-github)
    until a release containing them is available. The examples below assume
    `build-anatomy` is installed on PATH.

## Start with the two files

```bash
build-anatomy wheel inspect old.whl --json old.json --html old.html
build-anatomy wheel inspect new.whl --json new.json --html new.html
build-anatomy wheel compare old.json new.json --html comparison.html --json comparison.json
```

Open **`comparison.html`** directly in your browser. This single file includes
its data, styles and scripts; no server or connection is needed. The two
single-wheel reports explain each inventory separately. Keep the wheels' original
filenames if possible: names such as `old.whl` are readable ZIP inputs, but their
distribution, version and compatibility tags are unknown.

Start with **Overview**: the first bar shows the total change, followed by the
category changes that explain it. Distribution metadata is a category, not a
package. Switch between download and unpacked sizes, then choose **Files** for
individual changes or **Directories** to drill into the tree. The file table
includes unchanged and zero-byte files, with search, sorting and pagination.

HTML sizes are rounded to whole kB (1,000 bytes). Sorting and JSON exports retain
exact bytes; small changes can round to zero. **Gross changes before cancellation**
shows the growth and shrinkage of individual files, which can cancel out within
a category or directory.

In a single-wheel report, **Total size** follows the selected metric. The category
table uses a fixed order and includes file counts and their total; ZIP overhead
appears separately for compressed size. The horizontal directory bars support
drill-down and breadcrumbs, with smaller entries grouped to keep the chart compact.
The searchable inventory below always lists individual files.

If an output already exists, choose another name or deliberately remove the old
report first. Inputs, including symlink and hard-link aliases, cannot be
used as outputs. Parent output directories must already exist.

## Obtain matching wheels separately

Downloads are an explicit step outside Build Anatomy. For example, obtain two
released NumPy versions for CPython 3.11 and Linux ARM64:

```bash
python -m pip download --only-binary=:all: --no-deps \
  --platform manylinux_2_17_aarch64 --python-version 3.11 --implementation cp --abi cp311 \
  --dest wheels-old numpy==1.26.4
python -m pip download --only-binary=:all: --no-deps \
  --platform manylinux_2_17_aarch64 --python-version 3.11 --implementation cp --abi cp311 \
  --dest wheels-new numpy==2.0.2
build-anatomy wheel compare wheels-old/*.whl wheels-new/*.whl --html numpy-comparison.html
```

Use separate directories containing exactly one wheel each. The wildcard example
uses a POSIX shell; elsewhere supply the two full filenames. Substitute matching
tags and versions for your project. If pip cannot find a wheel, select a Python
version/platform published by **both** releases rather than building an sdist.

Different distributions, Python/ABI/platform tags or build tags produce visible
qualifications, not a failed comparison. Cross-platform comparisons can be
useful, but they do not isolate the effect of a source change. Filenames are
parsed without consulting the host's supported tags.

## Read the measurements

| Measurement | Meaning |
| --- | --- |
| Download bytes | Entire wheel file, including ZIP overhead |
| Compressed member bytes | Payload sizes declared in the ZIP central directory |
| Unpacked payload bytes | Sum of declared uncompressed file sizes |
| ZIP overhead | Archive bytes minus compressed member payloads; includes headers, directory entries and comments |
| Gross growth / shrinkage | Positive and negative file changes separately, including the overhead change for download bytes |

Unpacked payload is not filesystem usage after installation: installers may
create bytecode, scripts and metadata, and filesystem allocation adds overhead.
The analyzer reads declared sizes; it does not decompress files, check CRCs,
validate wheel compliance or establish whether equal-size contents are identical.
The SHA-256 identifies the whole archive, not individual members.

The baseline and candidate cards show the original wheel filenames, total wheel
size in MB and a **Creation date** derived from the latest valid file modification
date in the ZIP archive. Wheels do not
provide a reliable build date. Their timestamps may come from source files or
be normalized for reproducible builds, so this is not a verified build
or publication date. Older snapshots that did not record it show “unavailable”.

Compression alone can change download size without changing unpacked payload.
Changing a ZIP comment affects overhead alone. Each comparison reconciles both
metrics independently; directory and category views describe the same bytes and
must not be added together. The overhead row is download-only.

!!! tip "Look past the net change"

    Suppose a release removes 12 MB of unpacked tests and adds 9 MB to bundled
    libraries. The net decrease is 3 MB, but the native growth may still deserve
    investigation. These illustrative values say nothing about compressed
    savings: inspect that metric separately.

## Understand grouping and matching

Each file belongs to one primary category. Distribution metadata takes priority,
then tests, bundled libraries, likely extensions, other native files, Python,
stubs, development sources, data and other files. A native test extension is
counted under tests and remains discoverable with **Native files only** in the
inspection report. A metadata license stays with distribution metadata.

Library layouts such as `package.libs`, `.libs` and `.dylibs` are recognized from
paths. Tagged extensions and `.pyd` files are *likely* Python extensions; an
ambiguous bare `.so` is labeled as another native file. These are filename hints,
not binary inspection or evidence of which repair tool was used.

The directory view relocates `.data/purelib` and `.data/platlib` into their logical
package trees, including namespace packages and multiple import roots. Metadata
is grouped under `.dist-info`; other installer destinations under `.data`.
Original archive paths remain in the file table and snapshot.

Comparisons match exact paths first. For the same known distribution, uniquely
corresponding files inside versioned `.dist-info` and `.data` roots can also
match; the table shows both paths. Hashed library renames, ABI suffix changes and
arbitrary moves remain additions/removals. Grouped views help interpret them.
Matching never relies on a basename alone.

Measure the **distributed, repaired wheel** when explaining users' downloads.
A pre-repair wheel may omit libraries later bundled by auditwheel, delocate or
another packaging step. Test bytes are not automatically removable savings:
tests can be part of a project's supported downstream workflow.

## Keep snapshots in CI

Run inspection after wheel creation or repair, before cleanup:

```bash
build-anatomy wheel inspect dist/package.whl --json wheel-snapshot.json --html wheel-report.html
```

Replace `dist/package.whl` with the original filename. Upload the JSON and HTML
using your CI's artifact step. The snapshot retains every path and integer byte
count, identity and archive digest, without host paths or timestamps. After the
wheel is deleted, it still supports inspection and comparison:

```bash
build-anatomy wheel inspect wheel-snapshot.json
build-anatomy wheel compare baseline.json wheel-snapshot.json --json -
```

`--json -` reserves stdout for JSON and sends warnings/errors to stderr.
`--top N` limits displayed rankings, never the saved inventory. A successful
comparison exits zero even if sizes grow; apply your own policy to the exported
deltas if you need a CI gate.

Snapshot and comparison schemas are distinct from build archives and
`wheel-size.json`. Unsupported schema or classification versions fail explicitly.
A snapshot preserves size observations, not binary contents for a later symbol
analyzer. Keep the original wheel separately if you will need those contents.

Next: [CLI options](../reference/cli.md#wheel) or the
[wheel-size page in build reports](../analysis/wheel-size.md).

## Look inside a native build

For ELF sections and optional symbol detail, use the
[ELF section analysis page in a build report](binary-sizes.md). Standalone wheel
HTML stays focused on package and file sizes. Wheel commands can also export
portable Bloaty evidence as JSON for programmatic analysis.
