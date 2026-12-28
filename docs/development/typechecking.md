# Type checking

Run `pixi run typecheck`. Pyrefly 1.5.3 targets Python 3.11 in the locked development environment, with the actual runtime dependencies installed. Every first-party module is included except the explicit list below; new modules are checked automatically. Vendored code is excluded.

The authoritative exclusions are in `[tool.pyrefly]` in `pyproject.toml`.
Several analysis modules still need typed records for heterogeneous dictionaries.
New first-party modules are checked automatically. Remove an excluded module
once all its diagnostics pass; do not hide errors with blanket Any conversions.

Deferred diagnostics can be reproduced with `pixi run pyrefly check src/build_anatomy --project-excludes "**/_vendor/**"`. Remove a module from the excludes list when its full diagnostics pass. Import sorting is deferred to avoid additional unrelated churn beyond the formatting baseline.

Portable models, archive validation, comparison policies and history projection
are included in the normal checks. Arrow is imported dynamically only inside the
optional projection operations; it is not required in the default environment.
Schema-library stub availability may produce advisory warnings.
