# Troubleshooting and limitations

## My report has no memory measurements

**Check:** Was compiler capture enabled during this build, and did the report
receive `--resources`? Ninja logs contain times, not memory.

**Fix:** Enable [compiler capture](../guides/compiler-resources.md)
before a fresh build. An existing configured tree can retain uncaptured compiler
commands. Unmatched, failed or stale records are not assigned to successful
commands. Review coverage; a dash does not mean zero memory.

## Graphs are missing

**Check:** Can the report process find Graphviz's `dot` executable on PATH?

**Fix:** Install Graphviz for diagrams, or explicitly use `--no-graph`.
`--include-graph` fails if the executable is missing. A broken installed renderer
is an error even in automatic mode. Dependency calculations do not require dot.
Individual **Build targets** pages list prerequisites/consumers and settings;
diagrams are currently on **Dependencies** and extension-module detail pages.

## CMake target metadata is absent

**Check:** Does the retained CMake tree contain `.cmake/api/v1/reply/`?

**Fix:** Create [File API queries](../guides/cmake.md) before your next configure.
Analysis never runs CMake to fill missing replies. Retain the matching reply
files and cache, not unrelated replies from another generation.

## pip is installed, but wheel building cannot find it

**Check:** Which Python builds the wheel? Test pip in that interpreter.

**Fix:** The default under uvx is its isolated
tool interpreter; add `--with pip`. With explicit `--python`, pip must instead be
installed in that interpreter. See [wheel environments](../guides/meson-python.md).

## A comparison is unavailable

**Check:** Read the comparison page's reason before treating a missing flag as
a successful comparison. Both reports need the versioned `summary.json`/`comparison-details.json` pair.
Reports missing these files are display-only and need a full refresh;
assembling HTML cannot regenerate missing observations.

**Fix:** Refresh the missing or incompatible input. Malformed or mismatched
pairs are rejected. A cached PR baseline can also be too
old, use another architecture, or lack required data. Read the page's reason.

## Ninja cannot be found

**Check:** Can the report process run `ninja --version`? Compiler-discovered
headers require `ninja -t deps`; having a log alone is not enough.

**Fix:** Put Ninja on PATH or set `NINJA` to its executable. Generate the first
report while outputs still exist; records for removed outputs are stale. A
saved normalized archive can replay accepted dependencies without Ninja.

## Why are elapsed time and summed duration different?

Commands overlap. Read [timing and parallelism](../analysis/timing-and-parallelism.md).
Log compaction, incremental builds, compiler caches and unrelated work can make
comparisons misleading. The dependency model is a bound with fixed command
costs, not a simulator of memory pressure or internally threaded tools.

## Can I browse without a server?

Individual report tables work from local HTML files. Use `report --serve` when
you need HTTP navigation. The manual uses directory URLs and search; preview it
with `pixi run docs-serve` or serve its static tree over HTTP. Production canonical
URLs do not redirect local pages.

Report/archive formats are experimental. Missing source-to-target edges do not
prove a file is irrelevant to runtime behavior or tests. Header exposure does not
measure header parsing cost. Binary symbol attribution and hosted historical
dashboards are not currently provided.
