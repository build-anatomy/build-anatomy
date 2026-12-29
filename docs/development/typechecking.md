---
hide:
  - toc
---

# Type checking

Run `pixi run typecheck`. The locked development environment provides Pyrefly
and the runtime dependencies. The target Python version and module exclusions
are configured in `[tool.pyrefly]` in `pyproject.toml`. New first-party modules
are checked automatically; vendored code is excluded.

To check excluded analysis modules as well, run:

```bash
pixi run pyrefly check src/build_anatomy --project-excludes "**/_vendor/**"
```

Remove an excluded module once all its diagnostics pass; do not hide errors
with blanket `Any` conversions.

Portable models, archive validation, comparison policies and history projection
are included in the normal checks. Arrow is imported dynamically only inside the
optional projection operations; it is not required in the default environment.
Schema-library stub availability may produce advisory warnings.
