"""Evidence-based checks for build mistakes and avoidable repeated work.

These are report findings, not build failures. Different compiler settings,
per-extension state, and downstream development files can all be intentional.
No commands from a compilation database are executed.
"""

from __future__ import annotations

from collections import defaultdict
import hashlib
import json
import os
from pathlib import Path, PurePosixPath
import re
import shlex
import zipfile

from .compiler_dependencies import dependency_coverage


def _absolute(path: str, directory: str | Path) -> str:
    # Normalize lexical spellings but don't require sources/objects to exist.
    # In particular, a report must still work after cleaning the build tree.
    return os.path.normpath(os.path.join(directory, path))


def _arguments(entry: dict) -> list[str] | None:
    if isinstance(entry.get("arguments"), list) and all(
        isinstance(arg, str) for arg in entry["arguments"]
    ):
        return entry["arguments"]
    command = entry.get("command", "")
    if not isinstance(command, str):
        return None
    # A Windows command string needs Windows quoting rules, not POSIX shlex.
    # Keep these entries visible, but don't infer equivalent configurations.
    if re.match(r"^[A-Za-z]:[\\/]", entry.get("directory", "")):
        return None
    try:
        return shlex.split(command)
    except ValueError:
        return None


def _output(arguments: list[str] | None) -> str | None:
    if not arguments:
        return None
    for i, arg in enumerate(arguments):
        if arg in {"-o", "/Fo"} and i + 1 < len(arguments):
            return arguments[i + 1]
        if arg.startswith("/Fo") and len(arg) > 3:
            return arg[3:]
        if arg.startswith("-o") and arg.endswith((".o", ".obj")):
            return arg[2:]
    return None


def _configuration(
    arguments: list[str] | None, source: str, output: str, directory: str
) -> list[str] | None:
    if not arguments or any(
        arg.startswith("@")
        or arg in {"&&", "||", ";", "|", ">", "<"}
        or "$" in arg
        or "`" in arg
        for arg in arguments
    ):
        # Response files are often deleted by Ninja. Treat opaque invocations
        # as unknown rather than calling two @file arguments equivalent.
        return None
    result = []
    skip = False
    for i, arg in enumerate(arguments):
        if skip:
            skip = False
            continue
        if arg in {"-o", "-MF", "-MT", "-MQ", "/Fo"}:
            if i + 1 == len(arguments):
                return None
            skip = True
            continue
        if any(
            arg.startswith(flag) and len(arg) > len(flag)
            for flag in ("-MF", "-MT", "-MQ", "/Fo")
        ):
            continue
        if arg.startswith("-o") and _absolute(arg[2:], directory) == output:
            continue
        if _absolute(arg, directory) == source:
            result.append("<source>")
        else:
            result.append(arg)
    # Include paths, defines, PIC, ABI and optimization flags remain ordered.
    # Even target-specific include directories can change which header wins.
    return result


def repeated_compilation(
    build_dir: Path | None, build, commands: list[dict], *, observations=None
) -> dict:
    result = {"status": "unavailable", "findings": [], "notes": [], "entries": 0}
    if observations is not None:
        entries = observations.get("compile_commands")
        root = Path(observations["compilation_root"])
        if entries is None:
            result["notes"].append(
                "Supply compile_commands.json to check for repeated compilation."
            )
            return result
    else:
        if build_dir is None or not (build_dir / "compile_commands.json").exists():
            result["notes"].append(
                "Supply compile_commands.json to check for repeated compilation."
            )
            return result
        try:
            entries = json.loads((build_dir / "compile_commands.json").read_text())
            if not isinstance(entries, list):
                raise ValueError("expected a list of compile commands")
        except (OSError, ValueError) as exc:
            result["notes"].append(f"Cannot read compilation database: {exc}")
            return result
        # Follow the manifest's location for a build-directory view made of symlinks.
        root = (build_dir / "build.ninja").resolve().parent
    measured = {_absolute(output, root): c for c in commands for output in c["outputs"]}
    consumers = defaultdict(set)
    primary = {}
    output_names = {}
    if build is not None:
        for stmt in build.build_statements:
            primary.update({output: stmt.outputs[0] for output in stmt.outputs})
            output_names.update(
                {_absolute(output, root): output for output in stmt.outputs}
            )
            if stmt.rule != "phony":
                for dep in stmt.inputs + stmt.implicit_deps:
                    consumers[dep].update(stmt.outputs)
    grouped = defaultdict(dict)
    skipped = 0
    for entry in entries:
        if not isinstance(entry, dict) or not all(
            isinstance(entry.get(k), str) for k in ("directory", "file")
        ):
            skipped += 1
            continue
        directory = _absolute(entry["directory"], root)
        arguments = _arguments(entry)
        output = entry.get("output") or _output(arguments)
        if not isinstance(output, str):
            skipped += 1
            continue
        source = _absolute(entry["file"], directory)
        absolute_output = _absolute(output, directory)
        name = output_names.get(absolute_output, os.path.relpath(absolute_output, root))
        name = primary.get(name, name)
        configuration = _configuration(arguments, source, absolute_output, directory)
        measurement = measured.get(_absolute(name, root))
        item = {
            "output": name,
            "directory": directory,
            "configuration": configuration,
            "command": arguments if arguments is not None else entry.get("command"),
            "duration_s": measurement["duration_ms"] / 1000 if measurement else None,
            "command_id": measurement["id"] if measurement else None,
            "consumers": sorted(consumers[name]),
        }
        # Duplicate database entries aren't additional compilations. Conflicting
        # descriptions of the same output cannot establish equivalent settings.
        old = grouped[source].get(name)
        if old is not None and (
            old["configuration"] != configuration or old["directory"] != directory
        ):
            item["configuration"] = None
        grouped[source][name] = item
        result["entries"] += 1
    for source, outputs in grouped.items():
        if len(outputs) < 2:
            continue
        variants = {}
        groups = defaultdict(list)
        for item in outputs.values():
            key = (
                (item["directory"], tuple(item["configuration"]))
                if item["configuration"] is not None
                else None
            )
            item["variant"] = (
                variants.setdefault(key, len(variants) + 1) if key is not None else None
            )
            if key is not None:
                groups[key].append(item)
        # Durations are command-seconds, not CPU-seconds or predicted wall-time
        # savings. Count a multi-output execution once; keep the slowest copy
        # when estimating repeated measured work within matching settings.
        timed = {
            item["command_id"]: item["duration_s"]
            for item in outputs.values()
            if item["command_id"] is not None
        }
        repeated = 0.0
        for items in groups.values():
            times = {
                item["command_id"]: item["duration_s"]
                for item in items
                if item["command_id"] is not None
            }
            if len(times) > 1:
                repeated += sum(times.values()) - max(times.values())
        result["findings"].append(
            {
                "source": os.path.relpath(source, root),
                "outputs": sorted(outputs.values(), key=lambda item: item["output"]),
                "configurations": len(variants),
                "unknown_configurations": sum(
                    item["configuration"] is None for item in outputs.values()
                ),
                "matching_groups": sum(len(items) > 1 for items in groups.values()),
                "measured_commands": len(timed),
                "work_s": sum(timed.values()) if timed else None,
                "repeated_work_s": repeated if timed else None,
            }
        )
    result["findings"].sort(key=lambda row: (-(row["work_s"] or 0), row["source"]))
    result["status"] = "partial" if skipped else "checked"
    if skipped:
        result["notes"].append(
            f"Skipped {skipped} entries without usable source/output information."
        )
    return result


def missing_generated_ordering(build) -> dict:
    result = {"status": "unavailable", "findings": [], "notes": []}
    if build is None or build.compiler_deps is None:
        result["notes"].append(
            "A build manifest and captured compiler dependencies are required for this check."
        )
        return result
    statements = build.build_statements
    coverage = dependency_coverage(build, set(range(len(statements))))
    result.update(
        status="checked" if coverage["status"] == "complete" else "partial",
        coverage=coverage,
    )
    result["notes"].extend(coverage["notes"])
    if build.missing_dyndeps:
        result["status"] = "partial"
        result["notes"].append(
            f"{len(build.missing_dyndeps)} dyndep files are missing. Ordering findings may reflect unavailable declarations rather than a build error."
        )
    owners = {output: i for i, stmt in enumerate(statements) for output in stmt.outputs}
    # Deliberately exclude discovered_deps here: adding the very edges we're
    # checking would make every missing declaration appear correctly ordered.
    # Dyndep edges are already incorporated by the parser; validations do not
    # order their requesting command. Compare producers, not just filenames,
    # because a dependency on either output of one command orders both outputs.
    parents = {
        i: {
            owners[dep]
            for dep in stmt.inputs + stmt.implicit_deps + stmt.order_only_deps
            if dep in owners
        }
        for i, stmt in enumerate(statements)
    }
    for i, stmt in enumerate(statements):
        if not stmt.discovered_deps:
            continue
        ancestors = set()
        pending = list(parents[i])
        while pending:
            node = pending.pop()
            if node not in ancestors:
                ancestors.add(node)
                pending.extend(parents[node] - ancestors)
        for dependency in stmt.discovered_deps:
            producer = owners[dependency]
            if producer != i and producer not in ancestors:
                result["findings"].append(
                    {
                        "consumer": stmt.outputs[0],
                        "input": dependency,
                        "producer": statements[producer].outputs[0],
                        "producer_rule": statements[producer].rule,
                    }
                )
    result["findings"].sort(key=lambda row: (row["input"], row["consumer"]))
    return result


def _install_reason(path: str) -> str | None:
    name = PurePosixPath(path)
    parts = {part.lower() for part in name.parts}
    if parts & {".git", ".hg", ".svn", ".pytest_cache", ".mypy_cache", ".ruff_cache"}:
        return "Development caches or version-control files"
    if parts & {"cmakefiles", "meson-private", "meson-logs"} or name.name.lower() in {
        "build.ninja",
        ".ninja_log",
        ".ninja_deps",
        "compile_commands.json",
        "cmakecache.txt",
        "cmake_install.cmake",
    }:
        return "Build-system intermediates"
    if "__pycache__" in parts or name.suffix.lower() in {".pyc", ".pyo"}:
        return "Precompiled Python bytecode"
    if name.suffix.lower() in {".o", ".obj"}:
        return "Object files"
    if name.suffix.lower() in {".a", ".lib"}:
        return "Static or import libraries"
    if name.suffix.lower() in {".pdb", ".debug"} or any(
        part.endswith(".dsym") for part in parts
    ):
        return "Separate debug symbols"
    return None


def unexpected_installed_files(
    contents: dict | None, wheel: Path | None, *, observations=None
) -> dict:
    result = {
        "status": "unavailable",
        "findings": [],
        "duplicates": [],
        "notes": [],
        "flagged_files": 0,
    }
    if contents is None:
        result["notes"].append("Supply a wheel to inspect installed files.")
        return result
    grouped = defaultdict(list)
    flagged = set()
    for file in contents["files"]:
        reason = _install_reason(file["path"])
        if reason:
            grouped[reason].append(file)
            flagged.add(file["path"])
    result["findings"] = sorted(
        [
            {
                "reason": reason,
                "files": sorted(
                    files, key=lambda f: (-f["installed_bytes"], f["path"])
                ),
                "installed_bytes": sum(f["installed_bytes"] for f in files),
                "wheel_bytes": sum(f["wheel_bytes"] for f in files),
            }
            for reason, files in grouped.items()
        ],
        key=lambda row: (-row["installed_bytes"], row["reason"]),
    )
    result["status"] = "checked"
    hashes = (
        observations.get("wheel_binary_hashes")
        if observations is not None
        else collect_binary_hashes(wheel)
    )
    if hashes is None:
        result["status"] = "partial"
        result["notes"].append(
            "Wheel archive unavailable: identical-binary check was not run."
        )
    else:
        identical = defaultdict(list)
        for file in contents["files"]:
            if file["path"] in hashes:
                identical[hashes[file["path"]]].append(file)
        for copies in identical.values():
            if len(copies) < 2:
                continue
            names = sorted(f["path"] for f in copies)
            flagged.update(names)
            result["duplicates"].append(
                dict(
                    files=names,
                    installed_bytes=copies[0]["installed_bytes"] * len(copies),
                    repeated_bytes=copies[0]["installed_bytes"] * (len(copies) - 1),
                )
            )
        result["duplicates"].sort(
            key=lambda row: (-row["repeated_bytes"], row["files"])
        )
    result["flagged_files"] = len(flagged)
    return result


def analyze_diagnostics(
    build_dir=None,
    build=None,
    commands=None,
    contents=None,
    wheel=None,
    native_analysis=None,
    metadata=None,
    *,
    observations=None,
) -> dict:
    compilation = repeated_compilation(
        build_dir, build, commands or [], observations=observations
    )
    consumers = (native_analysis or {}).get("output_consumers", {})
    for finding in compilation["findings"]:
        for output in finding["outputs"]:
            key = (
                metadata.paths.output(output["output"])
                if metadata
                else output["output"]
            )
            output["native_targets"] = consumers.get(key, [])
    return {
        "schema_version": 1,
        "compilation": compilation,
        "native_targets": [
            {k: t[k] for k in ("id", "name", "filename")}
            for t in (native_analysis or {}).get("targets", [])
        ],
        "ordering": missing_generated_ordering(build),
        "installation": unexpected_installed_files(
            contents, wheel, observations=observations
        ),
    }


def collect_binary_hashes(wheel: Path | None) -> dict[str, str] | None:
    """Observe only plausible duplicate binaries, narrowed by ZIP size and CRC."""
    if wheel is None or not wheel.exists():
        return None
    hashes = {}
    with zipfile.ZipFile(wheel) as archive:
        candidates = defaultdict(list)
        for info in archive.infolist():
            if (
                not info.is_dir()
                and info.file_size
                and re.search(
                    r"\.(?:so(?:\.\d+)*|pyd|dll|dylib|a|lib|exe|wasm)$",
                    info.filename,
                    re.I,
                )
            ):
                candidates[(info.file_size, info.CRC)].append(info)
        for infos in candidates.values():
            if len(infos) > 1:
                for info in infos:
                    with archive.open(info) as stream:
                        hashes[info.filename] = hashlib.file_digest(
                            stream, "sha256"
                        ).hexdigest()
    return hashes
