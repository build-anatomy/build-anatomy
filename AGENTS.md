# Agent Instructions for ninja-buildalyzer

## Project Overview

ninja-buildalyzer is a build performance analysis tool for Meson/Ninja projects. It parses `.ninja_log` files and `build.ninja` files to provide timing analysis and dependency visualization.

## Development Commands

Use `pixi run` for all development tasks:

- `pixi run build` - Install package in editable mode
- `pixi run test` - Run pytest test suite
- `pixi run lint` - Run ruff linter
- `pixi run format` - Format code with ruff

## CLI Commands

After building, the CLI is available as `ninja-buildalyzer`:

- `pixi run analyze --build-dir <build_dir>` - Analyze build timing from .ninja_log
- `pixi run graph --build-dir <build_dir>` - Generate dependency graph
- `pixi run report <build_dir>` - Generate MkDocs website report

## Project Structure

```
src/ninja_buildalyzer/
├── cli.py              # Click CLI entry points
├── analyzer.py         # Build log parsing and analysis
├── ninja_parser.py     # build.ninja file parser
├── graph.py            # Graphviz dependency visualization
├── report.py           # Report data model and markdown sections
├── mkdocs_generator.py # MkDocs site generation
├── timeline.py         # Static PNG timeline visualization (matplotlib)
└── tracing.py          # Chrome trace format (trace.json) generation

src/ninja_buildalyzer/_vendor/ninjatracing/  # Vendored log converter
```

## Key Conventions

- All source code is in `src/ninja_buildalyzer/`
- Tests mirror source structure in `tests/`
- Uses type hints throughout
- Uses `from __future__ import annotations` for forward references
- Report sections are registered via `@register_section` decorator

## Testing

- Run full test suite: `pixi run test`
- Tests use pytest fixtures for sample data
- Test files follow `test_<module>.py` naming

## Dependencies

Managed via pixi.toml. Key dependencies:
- click (CLI)
- pandas (data analysis)
- graphviz (visualization)
- mkdocs + mkdocs-material (report generation)
