<span id="operating-the-public-showcase"></span>

# Refresh the public showcase

Build Reports measures the projects and saves the results. CI on main publishes
the latest successful reports alongside the manual. You can update the site
without compiling the projects again.

Adding reports to a different project's existing build? Use
[Add to your CI](../guides/continuous-integration.md) instead.

<figure class="manual-figure">
  <object class="diagram-wide" data="../../assets/diagrams/publication.svg" type="image/svg+xml" aria-label="How report uploads and main CI feed one publication"><a href="../assets/diagrams/publication.svg">How report uploads and main CI feed one publication</a></object>
  <object class="diagram-narrow" data="../../assets/diagrams/publication-narrow.svg" type="image/svg+xml" aria-label="How report uploads and main CI feed one publication"><a href="../assets/diagrams/publication-narrow.svg">How report uploads and main CI feed one publication</a></object>
  <figcaption>A refresh supplies retained reports to the next assembly. Publishing an already assembled site reuses its previous contents. <a href="../assets/diagrams/publication.svg">Open full-size diagram</a>.</figcaption>
</figure>

## Choose the action

| What do you need? | Action | Result |
| --- | --- | --- |
| New measurements for all projects | Run **Build Reports** on main | 12 jobs, each building release and development |
| Only native projects | Select **native_demos** | 6 jobs, 12 builds; Python reports are retained |
| Publish completed uploads | Wait for main CI, or rerun its assembly and publication | A fresh site from retained reports |
| Update only the manual | Merge the docs change to main | CI rebuilds docs and uses retained reports |
| Investigate an upstream PR | Use [PR comparisons](pr-reports.md) | A focused comparison for supported meson-python projects |

## Refresh the measurements

**Build Reports** runs every Tuesday at **04:23 UTC** on Linux ARM64. For an
additional refresh, open **Actions → Build Reports → Run workflow** on main.
Leave **native_demos** unchecked for all projects, or select it for native only.
From an authenticated GitHub CLI in the repository checkout:

```bash
gh workflow run build-reports.yml --ref main
```

Each project builds release and development sequentially on one runner, with
separate fresh build directories. A full refresh produces 24 reports in 12 jobs.
Wait for the report uploads to finish before publishing them.

## Publish the new reports

The next successful **CI** run for a push to main assembles the latest retained
reports and builds the manual from the same trusted checkout. It does not
compile any showcase projects. To publish sooner, rerun **deploy / assemble**
and its dependent **deploy / publish** job on the latest successful main CI run.
Rerunning the whole CI workflow also works.

!!! warning "Retrying publish alone reuses the previous site"

    To include newly uploaded reports, rerun **deploy / assemble** and its
    dependent **deploy / publish** job. Retrying only the final deployment
    uploads the site artifact that was already assembled.

!!! tip "You can inspect a report before publication"

    Download its report artifact from the completed workflow, extract it, and
    open `index.html`. You do not need to wait for Pages.

## Check that it worked

Open the project's release or development report from the [live catalog]({{home}}).
Compare its source revision with the completed build's `report-manifest.json`.
The card's date is the **source release date**, not the date of the refresh;
comparison pages show report-generation dates separately. Confirm assembly
started after the new upload and that **deploy / publish** succeeded.

| Symptom | Check | Recovery |
| --- | --- | --- |
| An older successful report remains | Did the new build or report generation fail? | Read the failed job's logs, fix the failure, refresh, then publish |
| A report is missing | Is its artifact available and unexpired? | Refresh the project if it expired; inspect assembly warnings if it is still available |
| A completed refresh is not visible | Was the site assembled before the upload? | Rerun assembly and its dependent publication |
| The new manual is missing | Did main CI validation or deployment fail? | Fix or rerun that CI job; no Build Reports refresh is needed |

An empty or partially populated catalog does not prevent documentation
publication. A failed refresh preserves an eligible older successful report.

## Python recipes

Python builds use PyPI source releases and pinned development revisions.
See [Python recipe details](project-recipes.md#python-recipes) for dependencies
and project-specific switches.

## Release selection

Native snapshots use checked-in pins; Python releases are resolved from PyPI.
See [release selection](project-recipes.md#release-selection) and the
[catalog](project-recipes.md#the-catalog) before changing a recipe.

## Retained evidence and trust

Reports expire after 90 days. Publication accepts only eligible artifacts from
trusted workflows. See [retention and publication trust](retention-and-trust.md)
for artifact contents, provenance checks and failure handling.

## Ownership

The core and showcase have separate responsibilities. See
[architecture](../development/architecture.md#ownership).

## Documentation publication

A successful main CI run publishes the manual with retained reports; PRs only
validate it. For local assembly, see
[previewing the combined site](../development/contributing.md#preview-the-combined-site).
