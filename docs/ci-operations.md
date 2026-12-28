# CI operations

See [showcase operations](operations/showcase.md),
[PR report operations](operations/pr-reports.md), and
[core integration checks](development/integration-tests.md).
Downstream projects should start with [CI integration](guides/continuous-integration.md).

## Documentation publisher interface

The core exports one complete static tree from `pixi run docs-build` at
`build/docs-site/`, with `index.html` at its root. `docs-build.json` records the
source revision, public root, expected `docs/` mount and entry point. The build
accepts `--public-root https://example.test/` and needs no report collection,
GitHub credentials, compiler or upstream source downloads. Essential assets are
inside that output; it can later be transferred as a versioned artifact.

After all core checks pass on a push to main, the trusted CI publisher
assembles retained reports first, builds documentation
outside `combined-site/`, then runs:

```bash
pixi run python -m tools.docs install --site combined-site
```

This reserves `combined-site/docs/`, rejects collisions and symlinks, and checks
the homepage/manual against the assembled tree before upload. It never uses docs
sources or configuration from retained reports or PR artifacts. Missing optional
example slots produce warnings during partial recovery; missing manual pages or
assets fail. Report workflows only upload artifacts; main CI is the only caller
of this publisher. Documentation publication also works with no retained reports.

To stage under a different root locally, first create a catalog entry point at
`preview/index.html`, then:

```bash
pixi run docs-build --public-root http://127.0.0.1:8000/
pixi run python -m tools.docs install --site preview \
  --public-root http://127.0.0.1:8000/
python -m http.server 8000 --directory preview
```

Visit `/docs/`. Stop the server with Ctrl-C. Reassemble a fresh catalog for a new
installation; existing `docs/` content is never merged. No domain/DNS change is
required, and the documentation builder contains no catalog recipes or collection
logic. The default root remains the current project Pages location.

## Deployment triggers

PR CI builds and tests the docs without publishing. On a push/merge to main,
CI waits for all core checks, then publishes the manual and retained reports
together. No Build Reports dispatch is required for documentation changes.
Scheduled and manual report jobs only upload artifacts; their new reports appear
on the next main deployment. Rerun the latest successful main CI run (including
assembly) to publish them sooner without a source change. Retrying just the final
Pages deployment reuses its old site artifact.

Check `/docs/`, a deep quickstart URL, search and homepage/example links after
the first main deployment. Publish the manual before releasing metadata pointing
to it. There is one serialized site publisher and no separate docs deployment
that could erase the catalog. No upstream compilation occurs during publication.
