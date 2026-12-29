# Comparing builds

Did the change make the build cheaper, or did the environment change?

## Interpret a change

A command dropping from 60 s to 45 s is 15 s faster, or −25%. That can merit
investigation, but a compiler upgrade or a different runner can also cause it.
Check the comparison's context and flags before attributing the change to source
code, then repeat important measurements. One pair of runs has no error bars.

When both versioned reports contain measurements, the publisher adds a
**Compare release & dev** link to the project card. The comparison puts versions,
source revisions and overall measurements side by side, with extension sizes
included for meson-python reports.

The target table includes targets taking **at least 5 seconds in either build**,
initially ordered by the **largest absolute percentage change in duration**.
Both speedups and slowdowns therefore appear near the top. Added, removed, and
renamed targets are listed separately, with no invented zero baseline. Missing
measurements and zero baselines have no percentage change.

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
