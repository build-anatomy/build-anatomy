# ninja-buildalyzer

Build performance analysis tool for Meson/Ninja projects.

## Installation

This project uses [Pixi](https://pixi.sh) for dependency management.

```bash
pixi install
```

## Usage

Analyze a ninja build log:

```bash
pixi run python -m ninja_buildalyzer.cli analyze /path/to/builddir/.ninja_log
```

## Development

Run tests:

```bash
pixi run test
```

Lint code:

```bash
pixi run lint
```

Format code:

```bash
pixi run format
```

## License

MIT
