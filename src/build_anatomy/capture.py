"""Opt-in compiler configuration and loading of resource measurements."""

from __future__ import annotations

import json
from collections import Counter
import os
from pathlib import Path
import shlex
import shutil
import sys
import time
from typing import Any

from . import _measure


def capture_build(
    output: Path,
    command: list[str],
    compilers: dict[str, str | None],
    native_file: Path | None = None,
    executable_wrappers: bool = False,
    environment: dict[str, str] | None = None,
) -> int:
    """Configure explicit compiler launchers, then run a build without a shell.

    Compiler selection happens at Meson setup time. Use a fresh build directory;
    changing CC after setup does not rewrite an existing Ninja build graph.
    """
    if not sys.platform.startswith("linux"):
        raise ValueError("Resource capture currently supports Linux only")
    env = dict(os.environ if environment is None else environment)
    resolved: dict[str, list[str]] = {}
    for variable, value in compilers.items():
        value = value if value is not None else env.get(variable)
        if not value:
            continue
        arguments = shlex.split(value)
        executable = (
            shutil.which(arguments[0], path=env.get("PATH")) if arguments else None
        )
        if executable is None:
            raise ValueError(f"Compiler command for {variable} not found: {value}")
        # A relative PATH entry (or ./compiler) must survive Meson changing
        # directory. Do not resolve symlinks: names such as c++ may select the
        # driver's language and link defaults even when they point to gcc.
        resolved[variable] = [str(Path(executable).absolute()), *arguments[1:]]
    if not resolved:
        raise ValueError("Set CC/CXX/FC or supply --cc/--cxx/--fc to select compilers")

    output = output.resolve()
    # Never silently combine different captures. Each run owns a manifest and
    # its records directory; independent compiler jobs use UUID record names.
    records = output / "records"
    launcher = [
        sys.executable,
        "-I",
        "-S",
        str(Path(_measure.__file__).resolve()),
        str(records),
        "--",
    ]
    native_lines = ["[binaries]"]
    for variable, compiler in resolved.items():
        wrapped = launcher + compiler
        env[variable] = shlex.join(wrapped)
        language = {"CC": "c", "CXX": "cpp", "FC": "fortran"}[variable]
        if native_file is not None:
            # Meson's machine-file parser doubles backslashes before parsing
            # string literals. Shell/Python quoting (including \\') is therefore
            # incorrect here. Restrict this optional export to simple literals;
            # CC/CXX/FC still support arbitrary shell-quoted argument strings.
            if any("'" in arg or "\n" in arg or "\r" in arg for arg in wrapped):
                raise ValueError(
                    "Native-file arguments cannot contain apostrophes or "
                    "newlines; use the CC/CXX/FC interface instead"
                )
            literals = [f"'{arg}'" for arg in wrapped]
            native_lines.append(f"{language} = [{', '.join(literals)}]")
    output.mkdir(parents=True, exist_ok=False)
    records.mkdir()
    if executable_wrappers:
        # CMake treats the first CC token as the compiler and splits the rest
        # into compiler arguments. A tiny executable wrapper preserves paths
        # with spaces and captures both discovery and link invocations.
        for variable, compiler in resolved.items():
            wrapper = output / f"compiler-{variable}"
            wrapper.write_text(
                "#!/bin/sh\nexec " + shlex.join(launcher + compiler) + ' "$@"\n'
            )
            wrapper.chmod(0o755)
            env[variable] = shlex.quote(str(wrapper))
    if native_file is not None:
        # Do not overwrite an existing user-supplied toolchain file.
        with native_file.open("x") as file:
            file.write("\n".join(native_lines) + "\n")
    manifest: dict[str, Any] = {
        "schema_version": 1,
        "command": command,
        "cwd": os.getcwd(),
        "compilers": resolved,
        "started_ns": time.time_ns(),
        # Save relevant flags rather than the whole environment, which may
        # contain credentials. Compiler argv in each record supplies the rest.
        "environment": {
            key: env[key]
            for key in (
                "CFLAGS",
                "CXXFLAGS",
                "FFLAGS",
                "FCFLAGS",
                "LDFLAGS",
                "CCACHE_DISABLE",
                "CCACHE_DIR",
                "SCCACHE_DIR",
            )
            if key in env
        },
    }
    _measure.write_record(output / "capture.json", manifest)
    returncode, _, error = _measure.run_command(command, env=env)
    manifest.update(ended_ns=time.time_ns(), exit_code=returncode)
    if error:
        manifest["error"] = error
        print(f"build-anatomy: {error}", file=sys.stderr)
    _measure.write_record(output / "capture.json", manifest)
    return returncode


def attach_resources(
    targets: list[dict[str, Any]],
    build_dir: Path,
    directory: Path,
    observations: list[dict] | None = None,
) -> dict[str, int]:
    """Join successful measurements to Ninja executions using their outputs.

    Configuration checks and unrelated dependency builds are captured too. Only
    records whose output appears in this build's log belong in its target table.
    File signatures reject stale measurements after an unmeasured rebuild.
    """
    manifest = json.loads((directory / "capture.json").read_text())
    if manifest.get("schema_version") != 1:
        raise ValueError("Unsupported resource capture schema")
    by_output: dict[Path, dict[str, Any]] = {}
    if observations is None:
        observations = []
    summary = {"recorded": 0, "matched": 0, "failed": 0, "unmatched": 0}
    for path in sorted((directory / "records").glob("*.json")):
        record = json.loads(path.read_text())
        if record.get("schema_version") != 1:
            raise ValueError(f"Unsupported measurement schema: {path}")
        # Launchers are baked into build.ninja and can run again later. Those
        # invocations are outside this capture and must not overwrite its data.
        if not (
            manifest["started_ns"]
            <= record["started_ns"]
            <= manifest.get("ended_ns", float("inf"))
        ):
            continue
        summary["recorded"] += 1
        observation = {
            "id": record["id"],
            "association": "unmatched",
            "reason": "no-matching-execution",
            "evidence": {
                key: record[key]
                for key in ("output_signature", "started_ns", "ended_ns", "exit_code")
                if key in record
            },
            "compiler_cpu_ns": round(
                (record.get("user_s", 0) + record.get("system_s", 0)) * 1_000_000_000
            )
            if "user_s" in record and "system_s" in record
            else None,
            "peak_process_rss_bytes": record.get("peak_process_rss_bytes"),
        }
        observations.append(observation)
        if record["exit_code"] != 0:
            observation["reason"] = "failed-execution"
            summary["failed"] += 1
            continue
        if not record.get("output"):
            observation["reason"] = "missing-output-identity"
            continue
        output = (Path(record["cwd"]) / record["output"]).resolve()
        if record.get("output_signature") is None or record[
            "output_signature"
        ] != _measure.output_signature(output):
            observation["reason"] = "missing-or-stale-output"
            continue
        if (
            output not in by_output
            or record["ended_ns"] > by_output[output]["ended_ns"]
        ):
            by_output[output] = record

    matched_ids: set[str] = set()
    # Historical logs may contain several executions writing the same output.
    # The current file's signature cannot disambiguate their measurements.
    output_counts = Counter(
        (build_dir / name).resolve()
        for target in targets
        for name in target.get("outputs", [target["name"]])
    )
    observations_by_id = {r["id"]: r for r in observations}
    for target in targets:
        repeated = [
            by_output.get((build_dir / name).resolve())
            for name in target.get("outputs", [target["name"]])
            if output_counts[(build_dir / name).resolve()] > 1
        ]
        for record in repeated:
            if record:
                observations_by_id[record["id"]]["reason"] = "repeated-output"
        # Multi-output Ninja edges have one duration and one measurement. Match
        # any output, but never multiply a command's CPU time by its output count.
        candidates = {
            record["id"]: record
            for name in target.get("outputs", [target["name"]])
            if output_counts[(build_dir / name).resolve()] == 1
            if (record := by_output.get((build_dir / name).resolve())) is not None
        }
        if len(candidates) != 1:
            for record_id in candidates:
                observations_by_id[record_id]["reason"] = "ambiguous-captures"
            continue
        record = next(iter(candidates.values()))
        target.update(
            capture_id=record["id"],
            peak_process_rss_bytes=record["peak_process_rss_bytes"],
            cpu_s=record["user_s"] + record["system_s"],
        )
        matched_ids.add(record["id"])
        summary["matched"] += 1
    summary["unmatched"] = summary["recorded"] - summary["failed"] - len(matched_ids)
    for observation in observations:
        if observation["id"] in matched_ids:
            observation.update(association="accepted", reason=None)
    # Persistable accepted matches are produced only after signature validation.
    # Raw replay continues to use the checks above; normalized replay uses these
    # observations and never probes or rematches files at its new location.
    return summary
