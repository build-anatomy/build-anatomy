# Output files

| Output | Location and purpose |
| --- | --- |
| Report website | `report -o OUTPUT` → `OUTPUT/site/index.html` |
| Report source/config | `OUTPUT/docs/` and `OUTPUT/zensical.toml` |
| Managed build website | `build --output-dir RUN` → `RUN/report/site/index.html` |
| Managed wheel | `RUN/wheels/` for Python profiles |
| Managed logs/evidence | `RUN/`, including build metadata, logs and optional `resources/` |
| Portable archive | The new directory passed to `save --output` |

The report's downloads depend on available inputs: `trace.json` (Perfetto),
`timeline.svg`, `parallelism.json`, `header-exposure.json`, `impact-index.json`,
`native-targets.json`, `diagnostics.json`, `wheel-size.json` and per-target
`.settings.json` files. Graphviz diagrams are SVG; the `graph` command can also
export DOT, PNG or PDF. The timeline is SVG, not PNG.

CI producers publish the validated `summary.json`/`comparison-details.json` pair
alongside their reports. These bind measurement identity, source revision and a
details digest. `comparison.json` describes a comparison of such reports.
`report-manifest.json` identifies a catalog artifact. These files are distinct
from the private [normalized archive](data-model.md); a report directory alone
is not an archive accepted by `validate` or `--run`.

Managed builds also retain raw `data/build` snapshots and packaging evidence.
Raw inputs have different [cleanup limitations](../guides/portable-archives.md)
from normalized archives. Do not mix evidence from different builds or substitute
missing measurements with similarly named files.

Optional [ELF capture](../guides/binary-sizes.md) adds a `binary_sizes.html` report
page and stores evidence inside the normalized archive. Standalone wheel commands
write ELF sidecars or comparison documents only with an explicit `--bloaty-out`.
Raw CSV, temporary extracted binaries and executable paths are not exported.
