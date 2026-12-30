# Report configuration

Use the `[headers]` section of **`build_anatomy.toml`** to customize how the
report groups header dependencies:

```toml
[headers]
min_headers = 5

[[headers.groups]]
name = "KDTree"
patterns = ["source:scipy/spatial/ckdtree/*", "build:scipy/spatial/ckdtree/*"]

[[headers.groups]]
name = "Other spatial code"
patterns = ["source:scipy/spatial/*", "build:scipy/spatial/*"]
```

`report` automatically reads `build_anatomy.toml` from the current working
directory, if present. An explicit `--config` file replaces that default:

```bash
build-anatomy report /path/to/builddir
build-anatomy report /path/to/builddir --config /path/to/build_anatomy.toml
```

Only the current directory is searched, not parent directories, the home directory,
or the analyzed source tree. Unknown sections/options and malformed configuration
produce an error; they are not silently ignored.

Patterns match stable header identities from the JSON export: `source:` paths are
relative to Meson's source root; `build:` paths include generated headers. `*` also
matches directory separators. Rules are applied in order, and the first match wins.
Explicit groups are kept even below the minimum size. An optional `category` can be
`project` (default), `external`, `subproject`, or `system`. Grouping affects presentation only;
per-header identities and PR dependency comparisons remain unchanged.

See [header exposure](../analysis/headers-and-impact.md) for what these groups measure.

## Optional binary analysis

The `[bloaty]` section controls positive integer byte, candidate and time budgets.
See [coverage and resource limits](../guides/binary-sizes.md#coverage-and-resource-limits)
for defaults. Configuration alone never enables capture; use `--bloaty` or
`--bloaty-symbols N`.
