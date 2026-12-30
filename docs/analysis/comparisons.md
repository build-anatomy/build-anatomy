# Comparing builds

Did the change make the build cheaper, or did the environment change?

## Interpret a change

A command dropping from 60 s to 45 s is 15 s faster, or −25%. That can merit
investigation, but a compiler upgrade or a different runner can also cause it.
Check the comparison's context and flags before attributing the change to source
code, then repeat important measurements. One pair of runs has no error bars.

When both versioned reports contain measurements, the publisher adds a
**Compare release & dev** link to the project card. The comparison puts versions,
source revisions and overall measurements side by side. Summary cards show
development values and changes from release; targets to review highlight the
largest qualifying duration, CPU and RSS changes.

The **Build commands** table includes commands taking **at least 5 seconds in either build**,
initially ordered by the **largest percentage increase in duration**.
Sorting retains the sign: descending puts increases first; ascending puts the
largest decreases first. Search by full path,
filter to flagged or added/removed commands, and expand a target for both
versions’ values. Metric headings sort by signed percentage change. Added,
removed and renamed targets remain distinct, with no invented zero baseline.
Missing measurements and zero baselines have no percentage change.

**Extension modules** (Python packages) or **Build targets** (native projects)
show cumulative duration, peak RSS and output-size changes. These tables include
all targets and also sort by signed percentage change. RSS cells show the
development peak and its percentage change, without the absolute increase.
RSS is the largest measured process
peak across each target’s commands and prerequisites; expanded details include
measurement coverage. Cumulative durations overlap across targets and must not
be summed. Each metric’s bars use their own scale and a common zero.

Changes of **20% or more** in duration, compiler CPU, or peak RSS are highlighted
for review. These are attention flags, not statistical significance tests: each
version has only one measurement. New builds pair both versions on one runner;
older reports may come from separate runners. Flags require matching
workflow run/attempt and recorded build environments; stale reports or changed
compiler/Python/CPU settings still show their measurements but disable flags.
Differences in isolated build dependencies are called out as another possible
source of change. Repeat important measurements before drawing conclusions.

The publisher accepts `--minimum-duration SECONDS` and
`--change-threshold PERCENT` to customize the defaults. Every comparison includes
`comparison.json` with the joined rows, percentage changes, flags, and build
context for further analysis. No CI failure is
triggered by a flag.

For PR-specific baselines and dispatch inputs, see [PR report operations](../operations/pr-reports.md).
For affected-target selection, see [header and PR impact analysis](headers-and-impact.md).
