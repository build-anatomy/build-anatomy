"""Pinned native demonstrations, independent of Python release/PR controllers."""
from __future__ import annotations

import argparse
from pathlib import Path
import subprocess
import tomllib

from .logs import run_logged
from ..drivers.meson import run_native


def recipes():
    return tomllib.loads(Path(__file__).with_name('native_projects.toml').read_text())


def run(project, output, *, compilers, capture=True, source=None):
    recipe = recipes()[project]
    output = output.resolve()
    output.mkdir(parents=True, exist_ok=False)
    if source is None:
        source = output / 'source'
        source.mkdir()
        for name, args in [
            ('init', ['git', 'init', str(source)]),
            ('fetch', ['git', '-C', str(source), 'fetch', '--depth=1', recipe['repository'], recipe['revision']]),
            ('checkout', ['git', '-C', str(source), 'checkout', '--detach', 'FETCH_HEAD']),
        ]:
            status = run_logged(args, output / f'{name}.log')
            if status:
                return status
    # --source enables offline re-use of an already fetched revision. Never
    # silently report a different commit under the checked-in recipe's name.
    source = source.resolve()
    revision = subprocess.check_output(['git', '-C', str(source), 'rev-parse', 'HEAD'], text=True).strip()
    if revision != recipe['revision']:
        raise ValueError(f'{project} source is {revision}, expected {recipe["revision"]}')
    return run_native(source, output / 'build', output / 'run',
                      setup_args=recipe['setup_args'], capture=capture, compilers=compilers)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--project', choices=recipes(), required=True)
    parser.add_argument('--output', type=Path, required=True)
    parser.add_argument('--source', type=Path, help='Existing checkout at the pinned revision')
    parser.add_argument('--cc')
    parser.add_argument('--cxx')
    parser.add_argument('--no-capture', action='store_true')
    args = parser.parse_args()
    from .._measure import exit_with_status
    exit_with_status(run(args.project, args.output, source=args.source,
                         capture=not args.no_capture,
                         compilers={'CC': args.cc, 'CXX': args.cxx}))


if __name__ == '__main__':
    main()
