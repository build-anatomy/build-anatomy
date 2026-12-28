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

The shared trusted publisher assembles the catalog first, builds documentation
outside `combined-site/`, then runs:

```bash
pixi run python -m tools.docs install --site combined-site
```

This reserves `combined-site/docs/`, rejects collisions and symlinks, and checks
the homepage/manual against the assembled tree before upload. It never uses docs
sources or configuration from retained reports or PR artifacts. Missing optional
example slots produce warnings during partial recovery; missing manual pages or
assets fail. Both catalog and PR workflows use this same publisher.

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

## First documentation deployment

After merging, dispatch **Build Reports** on main with `assemble_only=true` when
the complete retained catalog is available. If slots have expired, use a full
refresh rather than bypassing the guard. Check `/docs/`, a deep quickstart URL,
search, homepage/example links and a subsequent manual PR-report publication.
This is the existing single publisher; no separate docs deployment can erase
reports. Deploy the manual before publishing release metadata pointing to it.
