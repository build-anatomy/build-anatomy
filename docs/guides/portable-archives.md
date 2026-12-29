# Portable archives

Save observations while the build outputs, compiler records and dependency
information are still available.

<figure class="manual-figure">
  <object class="diagram-wide" data="../../assets/diagrams/archives.svg" type="image/svg+xml" aria-label="What survives cleanup and what an archive cannot restore"><a href="../assets/diagrams/archives.svg">What survives cleanup and what an archive cannot restore</a></object>
  <object class="diagram-narrow" data="../../assets/diagrams/archives-narrow.svg" type="image/svg+xml" aria-label="What survives cleanup and what an archive cannot restore"><a href="../assets/diagrams/archives-narrow.svg">What survives cleanup and what an archive cannot restore</a></object>
  <figcaption>Save observations before deleting outputs. Replay needs no compiler; it cannot recover binaries or measurements that were never recorded. <a href="../assets/diagrams/archives.svg">Open full-size diagram</a>.</figcaption>
</figure>

## Save, validate and replay

```bash
build-anatomy save --build-dir build --output saved-run
# Optional inputs: --resources resources --wheel dist/package.whl
build-anatomy validate saved-run
build-anatomy analyze --run saved-run
build-anatomy graph --run saved-run --format dot -o saved-dependencies
build-anatomy report --run saved-run -o saved-report
```

The archive destination must be new. Move the entire directory together. After
saving, the original source/build directories and wheel may be removed; replay
uses saved observations and does not execute build tools or archive commands.
Graphviz is only needed if rendering diagrams, and Zensical for rendering HTML.

`--run` cannot be combined with live inputs such as a build directory, wheel,
resource records, profile override or `--ninja-jobs`. `report --run` can change
presentation with `--title`, `--site-url`, graph policy and an explicit `--config`.

## What survives cleanup?

The normalized archive retains run identity, command durations, accepted compiler
measurements, configured targets, observed artifact sizes and dependency records.
It contains no source tree, object files or built binaries. It cannot recover an
observation absent at capture or attribute unobserved repair/stripping steps.

Copied **raw** logs and introspection files are different: fresh resource matching
checks output signatures and may reject records after cleanup. Normalized replay
preserves already accepted associations. Reimporting raw files creates a new
measurement attempt; loading a saved run preserves its identity.

Validation checks packaged schemas, versions, inventory hashes, record counts
and references offline. Unknown format versions and corrupt archives fail rather
than becoming misleading reports. See the [data model](../reference/data-model.md)
and [output inventory](../reference/output-files.md).

!!! warning "Review before sharing"

    Archives can contain compiler arguments, source paths and project settings.
    They are private evidence, not automatically safe public downloads. Even
    HTML reports can expose target names and compiler definitions. Review both.

## Check the result

Open `saved-report/site/index.html`. CPU and memory remain unknown if the
original run did not capture them; archive replay does not estimate missing data.
If validation rejects a missing file or checksum mismatch, restore the complete
archive from its original copy. Do not edit checksums to make an incomplete run
appear valid.

Next: [understand the saved measurements](../getting-started/understanding-reports.md)
or inspect the [archive data model](../reference/data-model.md).
