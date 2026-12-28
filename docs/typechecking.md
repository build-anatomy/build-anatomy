# Type checking

Run `pixi run typecheck`. Pyrefly 1.5.3 targets Python 3.11 in the locked development environment, with the actual runtime dependencies installed. Every first-party module is included except the explicit list below; new modules are checked automatically. Vendored code is excluded.

The initial full baseline had 70 errors and one advisory warning. Parser scope types, object-valued Pandas columns, pipeline types, optional-value checks and compiler/report handling have been corrected. Remaining errors mostly need typed records for heterogeneous dictionaries; that model work is deferred rather than hidden with blanket ignores or Any conversions.

| Deferred complete module | Errors at baseline after fixes |
|---|---:|
| `src/build_anatomy/ci/wheel.py` | 1 |
| `src/build_anatomy/compiler_dependencies.py` | 2 |
| `src/build_anatomy/diagnostics.py` | 2 |
| `src/build_anatomy/drivers/common.py` | 7 |
| `src/build_anatomy/native_targets.py` | 8 |
| `src/build_anatomy/parallelism.py` | 24 |
| `src/build_anatomy/profiles.py` | 2 |
| `src/build_anatomy/target_settings.py` | 1 |
| `src/build_anatomy/wheel_size.py` | 1 |

The remaining advisory in `ci/github.py` is an unnecessary integer conversion; it is retained because that boundary also receives JSON data. Deferred diagnostics can be reproduced with `pixi run pyrefly check src/build_anatomy --project-excludes "**/_vendor/**"`. Remove a module from the excludes list when its full diagnostics pass. Import sorting is deferred to avoid additional unrelated churn beyond the formatting baseline.

Portable models, archive validation, comparison policies and history projection
are included in the normal checks. Arrow is imported dynamically only inside the
optional projection operations; it is not required in the default environment.
The schema validator has advisory missing-stub warnings but no suppressed errors.
