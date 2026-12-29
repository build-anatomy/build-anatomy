"""Shared native build execution, capture lifetime, reports and evidence.

Capture encloses configuration and compilation: both build systems record their
compiler selection during setup. Readers never import this producer module.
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
        return subprocess.check_output(
            args, cwd=cwd, text=True, stderr=subprocess.DEVNULL
        ).strip()
    except (OSError, subprocess.CalledProcessError):
        return None


def _limits():
    data = dict(cpu_count=os.cpu_count())
    if hasattr(os, "sched_getaffinity"):
        data["affinity_cpus"] = len(os.sched_getaffinity(0))
    for key, path in [
        ("cpu_max", "/sys/fs/cgroup/cpu.max"),
        ("memory_max", "/sys/fs/cgroup/memory.max"),
    ]:
        try:
            data[key] = Path(path).read_text().strip()
        except OSError:
            pass
    return data


def execute(config: dict) -> int:
    """Run argument arrays, preserving ordinary compiler output in CI logs."""
    root = Path(config["output"])
    env = os.environ.copy()
    # Capture supplies wrapped compilers in the inherited environment. For a
    # timing-only run, explicit compiler selections override that environment.
    if not config["capture"]:
        env.update({k: v for k, v in config["compilers"].items() if v is not None})
    # Keep configuration and report overhead separate from the Ninja build:
    # catalog refresh costs include all three, while command metrics do not.
    timings = {}
    for stage in ("setup", "compile"):
        started = time.monotonic()
        status = run_logged(config[stage], root / f"{stage}.log", env=env)
        timings[stage] = time.monotonic() - started
        (root / "stage-timings.json").write_text(json.dumps(timings) + "\n")
        if status:
            return status
    return 0


def run_configured(
    source,
    build_dir,
    output,
    *,
    setup,
    compile_args,
    compilers,
    capture,
    setup_args,
    targets,
    jobs,
    settings,
    site_url,
    include_graph,
    title,
    profile,
    native_file=None,
    bloaty=None,
):
    """Shared capture lifetime, failure handling and evidence/report output."""
    config = dict(
        source=str(source),
        build_dir=str(build_dir),
        output=str(output),
        setup=setup,
        compile=compile_args,
        compilers=compilers,
        capture=capture,
    )
    config_path = output / "build-command.json"
    config_path.write_text(json.dumps(config, indent=2) + "\n")
    from ..model import new_id

    metadata = dict(
        measurement_id=new_id(),
        schema_version=1,
        kind="native",
        profile=profile,
        status="running",
        source=dict(
            path=str(source),
            revision=_output(["git", "rev-parse", "HEAD"], source),
            dirty=bool(
                _output(
                    ["git", "status", "--porcelain", "--untracked-files=no"], source
                )
            ),
        ),
        build_dir=str(build_dir),
        setup_options=list(setup_args),
        targets=list(targets),
        ninja_jobs=jobs,
        capture=capture,
        platform=platform.platform(),
        limits=_limits(),
        tools={tool: _output([tool, "--version"]) for tool in (profile, "ninja")},
        started_ns=time.time_ns(),
    )
    status = 1
    try:
        if capture:
            from ..capture import capture_build

            status = capture_build(
                output / "resources",
                [
                    sys.executable,
                    "-m",
                    "build_anatomy.drivers.common",
                    "--execute",
                    str(config_path),
                ],
                compilers,
                native_file=native_file,
                executable_wrappers=profile == "cmake",
            )
        else:
            status = execute(config)
        from ..compiler_dependencies import capture_dependencies

        if (build_dir / "build.ninja").exists():
            capture_dependencies(build_dir)
        if status:
            raise RuntimeError(f"Native build exited with status {status}")
        status = 1  # Compilation succeeded; rendering must still succeed.
        report_started = time.monotonic()
        from ..pipeline import (
            BuildInputs,
            read_inputs,
            analyze,
            comparison_values,
            render,
        )

        from ..model.context import from_metadata

        snapshot = read_inputs(
            BuildInputs(
                build_dir,
                output / "resources" if capture else None,
                profile=profile,
                settings=settings or {},
                bloaty=bloaty,
                ninja_jobs=jobs,
                context=from_metadata(metadata),
            )
        )
        report = analyze(
            snapshot,
            title=title
            or f"{snapshot.metadata.project_name or source.name} · native build",
        )
        site = render(
            snapshot,
            report,
            output / "report",
            site_url=site_url,
            include_graph=include_graph,
        )
        metadata["timings_s"] = json.loads((output / "stage-timings.json").read_text())
        metadata["timings_s"]["report"] = time.monotonic() - report_started
        if snapshot.bloaty_seconds is not None:
            metadata["timings_s"]["bloaty"] = snapshot.bloaty_seconds
        metadata["status"] = "success"
        metadata["ended_ns"] = time.time_ns()
        result = dict(
            schema_version=1, metadata=metadata, metrics=comparison_values(report)
        )
        from ..comparison_payload import write_public
        from ..storage.archive import save

        snapshot.run.status = "success"
        save(snapshot.run, output / "normalized-run")
        write_public(site, result)
        (site / "report-manifest.json").write_text(
            json.dumps(metadata, indent=2) + "\n"
        )
        if bloaty is not None:
            from ..analyzers.presentation import check_capture

            check_capture(snapshot.run)
        status = 0
    except Exception as exc:
        metadata.update(status="failed", error=str(exc))
        print(str(exc), file=sys.stderr)
        status = status or 1
    finally:
        metadata["ended_ns"] = time.time_ns()
        if "timings_s" not in metadata and (output / "stage-timings.json").exists():
            metadata["timings_s"] = json.loads(
                (output / "stage-timings.json").read_text()
            )
        from ..model.context import write_context

        write_context(metadata, output)
        (output / "metadata.json").write_text(json.dumps(metadata, indent=2) + "\n")
        from ..ci.artifacts import collect_data, archive_build

        collect_data(output, output / "data")
        archive_build(build_dir, output / "data/build")
        if status == 0:
            from ..comparison_payload import copy_public

            copy_public(output / "report/site", output / "data")
    return status


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--execute", type=Path, required=True)
    args = parser.parse_args()
    from .._measure import exit_with_status

    exit_with_status(execute(json.loads(args.execute.read_text())))


if __name__ == "__main__":
    main()
