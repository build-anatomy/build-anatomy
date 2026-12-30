"""General, data-only configuration for report generation.

Each feature owns a TOML section and its validation. Add future sections here
rather than creating feature-specific files or command-line config options.
"""

from __future__ import annotations

from pathlib import Path
import tomllib

from .analyzers.bloaty import validate_config as validate_bloaty_config
from .header_components import validate_header_config

DEFAULT_CONFIG = "build_anatomy.toml"
_SECTION_VALIDATORS = {
    "headers": validate_header_config,
    "bloaty": validate_bloaty_config,
}


def load_config(path: Path | None = None) -> dict:
    """Load an explicit file or the optional default in the working directory.

    Do not search parents, the analyzed source tree or the home directory: a
    report should not change because it happens to sit under another project.
    An explicit path takes precedence and must exist; a missing default is fine.
    """
    if path is None:
        path = Path.cwd() / DEFAULT_CONFIG
        if not path.exists():
            return {}
    with path.open("rb") as stream:
        config = tomllib.load(stream)
    unknown = config.keys() - _SECTION_VALIDATORS.keys()
    if unknown:
        raise ValueError(
            f"Unknown configuration sections: {', '.join(sorted(unknown))}"
        )
    for name, section in config.items():
        if not isinstance(section, dict):
            raise ValueError(f"[{name}] must be a TOML table")
        try:
            _SECTION_VALIDATORS[name](section)
        except ValueError as exc:
            raise ValueError(f"[{name}]: {exc}") from exc
    return config
