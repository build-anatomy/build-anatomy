# Retention and publication trust

Use the report artifact to browse a result and the evidence artifact to inspect
its inputs. [Refresh and publish](showcase.md) explains how they reach the site.

## Retained artifacts

Reports and data artifacts have 90-day retention. Artifact storage is separate
from Git history: the workflows do not commit generated reports to a branch.
The publisher reconstructs the site from trusted default-branch workflow runs,
checks repository/event/workflow identity, rejects unsafe archives and publishes
static files without executing artifact code. Detailed PR hosting and retention
rules are in [PR operations](pr-reports.md#hosting-and-downloads).

Native `native-PROJECT-CHANNEL-report` and Python `PACKAGE-CHANNEL-report`
artifacts contain HTML and public comparison data. Native `*-data` and Python
`*-resources` artifacts contain logs, saved metadata and measurement evidence;
Python evidence can include the built wheel. Original source/object trees are
not retained. Hidden Ninja logs and CMake replies are included. Older raw
artifacts may be incomplete; use normalized archives for reliable offline replay.
Four core **Real Builds** checks upload only bounded seven-day failure diagnostics;
those artifacts are never eligible for publication.


## Selection and publication

The publisher selects each slot's latest successful retained report from completed
default-branch report workflows. A failed refresh or a native-only refresh does
not replace another project's successful report. Overlapping refreshes queue;
Pages publication is serialized. The site can publish the manual with an empty
catalog when there are no eligible artifacts.

Native reports live at `native/{project}/{release,dev}/`; Python reports live at
`{package}/{release,dev}/`. Reports disappear after their artifacts expire and
another site assembly runs. Publication does not add generated files to Git history.

Build jobs have read-only repository permissions. Only main CI's dependent
publication jobs receive Pages permissions. Manual and scheduled report jobs,
PR validation, and Real Builds diagnostics cannot deploy. The trusted publisher
builds the manual from its own checkout, never from PR or report artifacts.

Next: [check a stale publication](showcase.md#check-that-it-worked) or
[download a PR comparison](pr-reports.md#hosting-and-downloads).
