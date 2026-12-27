"""Configure a fresh native Meson/Ninja build, then analyze its artifacts.

The child entry point encloses setup AND compilation in one capture lifetime.
Wrapping only `meson compile` is too late: Meson records its compiler commands
at setup. The reader and analysis pipeline never import this driver.
"""
from __future__ import annotations

import argparse
import json
import os
from pathlib import Path
import platform
import subprocess
import sys
import time

from ..ci.logs import run_logged


def _output(args, cwd=None):
    try:
        return subprocess.check_output(args, cwd=cwd, text=True, stderr=subprocess.DEVNULL).strip()
    except (OSError, subprocess.CalledProcessError):
        return None


def _limits():
    data = dict(cpu_count=os.cpu_count())
    if hasattr(os, 'sched_getaffinity'):
        data['affinity_cpus'] = len(os.sched_getaffinity(0))
    for key, path in [('cpu_max', '/sys/fs/cgroup/cpu.max'), ('memory_max', '/sys/fs/cgroup/memory.max')]:
        try:
            data[key] = Path(path).read_text().strip()
        except OSError:
            pass
    return data


def execute(config: dict) -> int:
    """Run argument arrays, preserving ordinary compiler output in CI logs."""
    root = Path(config['output'])
    env = os.environ.copy()
    # Capture supplies wrapped compilers in the inherited environment. For a
    # timing-only run, explicit compiler selections override that environment.
    if not config['capture']:
        env.update({k: v for k, v in config['compilers'].items() if v is not None})
    # Keep configuration and report overhead separate from the Ninja build:
    # catalog refresh costs include all three, while command metrics do not.
    timings = {}
    for stage in ('setup', 'compile'):
        started = time.monotonic()
        status = run_logged(config[stage], root / f'{stage}.log', env=env)
        timings[stage] = time.monotonic() - started
        (root / 'stage-timings.json').write_text(json.dumps(timings) + '\n')
        if status:
            return status
    return 0


def run_native(source: Path, build_dir: Path, output: Path, *, setup_args=(),
               targets=(), jobs=None, capture=False, compilers=None,
               settings=None, site_url=None, include_graph=True, title=None) -> int:
    source, build_dir, output = source.resolve(), build_dir.resolve(), output.resolve()
    if not (source / 'meson.build').is_file():
        raise ValueError(f'No meson.build in {source}')
    if build_dir.exists():
        raise ValueError('Use a new build directory; existing trees belong in the report command')
    if output.exists():
        raise ValueError('Use a new output directory to keep independent runs separate')
    if output == build_dir or output.is_relative_to(build_dir):
        raise ValueError('The run directory must not be inside the build directory')
    if jobs is not None and jobs < 0:
        raise ValueError('Parallelism must be nonnegative')
    if capture and not sys.platform.startswith('linux'):
        raise ValueError('Resource capture currently supports Linux only; omit --capture for timing')
    # A cross compiler can come from a different machine-file section and escape
    # the native wrappers. Reject that combination rather than claim coverage.
    if capture and any(a.startswith('--cross-file') for a in setup_args):
        raise ValueError('Captured builds currently support native compiler selection only')
    if any(a == '--backend' or a.startswith(('--backend=', '-Dbackend=')) for a in setup_args):
        raise ValueError('The native driver requires the Ninja backend')
    output.mkdir(parents=True)
    compilers = compilers or {'CC': None, 'CXX': None, 'FC': None}
    native_file = output / 'capture-native.ini' if capture else None
    setup = ['meson', 'setup', str(build_dir), str(source), '--backend=ninja', '--buildtype=release', *setup_args]
    if native_file:
        # Last native file wins for [binaries], including user machine files.
        setup.extend(['--native-file', str(native_file)])
    compile_args = ['meson', 'compile', '-C', str(build_dir)]
    if jobs is not None:
        # Forward to Ninja explicitly: Meson may treat -j0 as "unspecified".
        compile_args.append(f'--ninja-args=-j{jobs}')
    compile_args.extend(targets)
    config = dict(source=str(source), build_dir=str(build_dir), output=str(output),
                  setup=setup, compile=compile_args, compilers=compilers, capture=capture)
    config_path = output / 'build-command.json'
    config_path.write_text(json.dumps(config, indent=2) + '\n')
    metadata = dict(schema_version=1, kind='native', profile='meson', status='running',
                    source=dict(path=str(source), revision=_output(['git', 'rev-parse', 'HEAD'], source),
                                dirty=bool(_output(['git', 'status', '--porcelain', '--untracked-files=no'], source))),
                    build_dir=str(build_dir), setup_options=list(setup_args), targets=list(targets),
                    ninja_jobs=jobs, capture=capture, platform=platform.platform(),
                    limits=_limits(), tools={tool: _output([tool, '--version']) for tool in ('meson', 'ninja')},
                    started_ns=time.time_ns())
    status = 1
    try:
        if capture:
            from ..capture import capture_build
            status = capture_build(output / 'resources',
                                   [sys.executable, '-m', __name__, '--execute', str(config_path)],
                                   compilers, native_file=native_file)
        else:
            status = execute(config)
        from ..compiler_dependencies import capture_dependencies
        if (build_dir / 'build.ninja').exists():
            capture_dependencies(build_dir)
        if status:
            raise RuntimeError(f'Native build exited with status {status}')
        report_started = time.monotonic()
        from ..pipeline import BuildInputs, read_inputs, analyze, metrics, render
        snapshot = read_inputs(BuildInputs(build_dir, output / 'resources' if capture else None,
                                           profile='meson', settings=settings or {}, ninja_jobs=jobs))
        report = analyze(snapshot, title=title or f'{snapshot.metadata.project_name or source.name} · native build')
        site = render(snapshot, report, output / 'report', site_url=site_url, include_graph=include_graph)
        metadata['timings_s'] = json.loads((output / 'stage-timings.json').read_text())
        metadata['timings_s']['report'] = time.monotonic() - report_started
        metadata['status'] = 'success'
        metadata['ended_ns'] = time.time_ns()
        result = dict(schema_version=1, metadata=metadata, metrics=metrics(report))
        (site / 'metrics.json').write_text(json.dumps(result, indent=2) + '\n')
        (site / 'report-manifest.json').write_text(json.dumps(metadata, indent=2) + '\n')
        status = 0
    except (OSError, ValueError, RuntimeError) as exc:
        metadata.update(status='failed', error=str(exc))
        print(str(exc), file=sys.stderr)
        status = status or 1
    finally:
        metadata['ended_ns'] = time.time_ns()
        (output / 'metadata.json').write_text(json.dumps(metadata, indent=2) + '\n')
        from ..ci.artifacts import collect_data, archive_build
        collect_data(output, output / 'data')
        archive_build(build_dir, output / 'data/build')
        if status == 0:
            import shutil
            shutil.copy2(output / 'report/site/metrics.json', output / 'data/metrics.json')
    return status


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--execute', type=Path, required=True)
    args = parser.parse_args()
    from .._measure import exit_with_status
    exit_with_status(execute(json.loads(args.execute.read_text())))


if __name__ == '__main__':
    main()
