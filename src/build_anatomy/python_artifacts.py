"""Join CMake artifacts to installed Python modules without basename guesses.

Install rules provide the source-to-destination identity. Wheel membership and
Python ABI/export evidence distinguish extension modules from bundled libraries.
Saved export evidence lets archived builds retain untagged-module attribution.
"""

from __future__ import annotations

from collections import defaultdict
from pathlib import Path, PurePosixPath
import re
import shutil
import subprocess

from .build_metadata import absolute, relative

ABI = re.compile(
    r"\.(?:cpython-[^.]+|cp\d+[a-z]*-[^.]+|abi3|pypy[^.]+|graalpy[^.]+)\.(?:so|pyd)$"
)


def wheel_key(path: str) -> str:
    parts = path.replace("\\", "/").split("/")
    if (
        len(parts) > 2
        and parts[0].endswith(".data")
        and parts[1] in {"platlib", "purelib"}
    ):
        return "/".join(parts[2:])
    return "/".join(parts)


def installed_key(path: str, configuration: dict) -> str | None:
    """Normalize only recorded staging roots or standard Python install roots."""
    path = path.replace("\\", "/")
    for key in ("platlib", "purelib"):
        root = configuration.get(key)
        if root and (value := relative(path, root)) is not None:
            return value
    for marker in (
        "/site-packages/",
        "/dist-packages/",
        "/wheel/platlib/",
        "/wheel/purelib/",
    ):
        if marker in path:
            return path.split(marker, 1)[1]
    prefix = configuration.get("install_prefix")
    if prefix and (value := relative(path, prefix)) is not None:
        return value
    return (
        path if not path.startswith("/") and not re.match(r"^[A-Za-z]:", path) else None
    )


def python_exports(path: Path) -> list[str]:
    """Inspect exported symbols; never load the module or execute project code.

    An unavailable symbol tool is missing evidence, not proof of a native-only
    library. ABI-tagged modules do not need this optional untagged-module check.
    """
    nm = shutil.which("nm")
    if not nm or not path.is_file():
        return []
    try:
        with path.open("rb") as stream:
            magic = stream.read(4)
    except OSError:
        return []
    flags = (
        ["-g", "-U"]
        if magic in (b"\xcf\xfa\xed\xfe", b"\xfe\xed\xfa\xcf")
        else ["-D", "--defined-only"]
    )
    try:
        result = subprocess.run(
            [nm, *flags, str(path)],
            text=True,
            capture_output=True,
            timeout=15,
            check=True,
        )
    except (OSError, subprocess.SubprocessError):
        return []
    return sorted(set(re.findall(r"\b_?(PyInit_[A-Za-z_0-9]+)\b", result.stdout)))


def read_install_rules(data, config, read):
    """File API directory installers include renames and exact source paths.

    For target rules the source is build-relative; for install(FILES) it is
    source-relative. Destination names follow CMake's documented install rule,
    not a heuristic search for a matching basename in the wheel.
    """
    for directory in config.get("directories", []):
        if "jsonFile" not in directory:
            continue
        try:
            document = read(directory["jsonFile"])
            for rule in document.get("installers", []):
                if (
                    rule.get("type") not in {"target", "file"}
                    or "destination" not in rule
                ):
                    continue
                root = (
                    data.paths.build if rule["type"] == "target" else data.paths.source
                )
                destination = absolute(
                    rule["destination"], data.configuration.get("install_prefix") or "/"
                )
                for item in rule.get("paths", []):
                    source = item if isinstance(item, str) else item["from"]
                    name = (
                        PurePosixPath(source).name
                        if isinstance(item, str)
                        else item["to"]
                    )
                    data.install_rules.append(
                        dict(
                            output=data.paths.output(absolute(source, root)),
                            destination=absolute(name, destination),
                            target_id=rule.get("targetId"),
                            component=rule.get("component"),
                        )
                    )
        except (OSError, ValueError, KeyError, TypeError):
            # Older/trimmed archives can retain targets without directory replies.
            # Python projection will expose unmatched modules rather than guess.
            continue
    manifests = list(Path(data.paths.local).glob("install_manifest*.txt"))
    if manifests:
        data.installed_files = sorted(
            {
                line.strip().replace("\\", "/")
                for p in manifests
                for line in p.read_text().splitlines()
                if line.strip()
            }
        )


def cmake_extensions(
    metadata, native, build, build_dir, wheel_contents, actions=None, *, outputs=None
):
    from .analyzer import _extract_module_name
    from .model.actions import action_indexes, cumulative_work_ns

    by_id, by_output = action_indexes(actions or [])

    work = {t["id"]: t for t in (native or {}).get("targets", [])}
    files = {wheel_key(f["path"]): f for f in (wheel_contents or {}).get("files", [])}
    owners = defaultdict(set)
    for target in metadata.targets:
        for output in target.outputs:
            owners[metadata.paths.output(output)].add(target.id)
    rules = defaultdict(set)
    known_installs = {
        metadata.paths.output(r["output"]) for r in metadata.install_rules
    }
    for rule in metadata.install_rules:
        key = installed_key(rule["destination"], metadata.configuration)
        if key and (
            metadata.installed_files is None
            or rule["destination"] in metadata.installed_files
        ):
            rules[metadata.paths.output(rule["output"])].add(key)
    # The full build-relative output can itself be a wheel-relative path. This
    # fallback is exact; it cannot confuse pkg_a/mod.so with pkg_b/mod.so.
    output_paths = set(owners)
    if build is not None:
        output_paths.update(
            metadata.paths.output(o) for s in build.build_statements for o in s.outputs
        )
    candidates = defaultdict(list)
    unclassified = []
    for output in sorted(output_paths):
        if not output.endswith((".so", ".pyd")):
            continue
        keys = rules.get(output, set())
        if output in known_installs and not keys:
            continue  # An explicit install/component filter must not be bypassed.
        if not keys and output in files:
            keys = {output}
        if not keys and ABI.search(output) and wheel_contents is None:
            keys = {output}
        if wheel_contents is not None:
            keys = keys & files.keys()
        for key in sorted(keys):
            stem = PurePosixPath(key).name.split(".")[0]
            exports = metadata.packaging.get("python_exports", {}).get(output)
            if exports is None:
                exports = python_exports(metadata.paths.local_file(output))
            if not (
                ABI.search(key) or ABI.search(output) or "PyInit_" + stem in exports
            ):
                unclassified.append(key)
                continue
            ids = owners.get(output, set())
            if len(ids) > 1:
                metadata.notes.append(
                    f"Ambiguous native ownership for installed module {key}."
                )
                continue
            target_id = next(iter(ids), None)
            item = work.get(target_id)
            cumulative_time = item["inclusive"]["duration_s"] if item else 0.0
            if item is None and build is not None and actions is not None:
                # Missing semantic metadata does not remove measured Ninja work.
                # The dependency closure still counts multi-output commands once.
                dependencies = build.get_all_dependencies(output) | {output}
                cumulative_time = (
                    cumulative_work_ns(by_id, by_output, dependencies) / 1e9
                )
            size = None
            if outputs is not None:
                observed = outputs.get(metadata.paths.output(output), {}).get(
                    "size_bytes"
                )
                size = observed / 2**20 if observed is not None else None
            else:
                try:
                    size = metadata.paths.local_file(output).stat().st_size / 2**20
                except OSError:
                    pass
            candidates[key].append(
                dict(
                    name=_extract_module_name(key),
                    path=output,
                    installed_path=key,
                    native_target_id=target_id,
                    cumulative_time=cumulative_time,
                    file_size_mb=size,
                )
            )
    result = []
    for key, values in candidates.items():
        if len(values) == 1:
            result.append(values[0])
        else:
            metadata.notes.append(
                f"Multiple build artifacts map to installed module {key}; attribution is ambiguous."
            )
    unmatched = sorted(
        k
        for k in files
        if k.endswith((".so", ".pyd")) and k not in candidates and k not in unclassified
    )
    if unmatched:
        metadata.notes.append(
            "Wheel shared libraries without an exact build/install mapping: "
            + ", ".join(unmatched)
        )
    if unclassified:
        metadata.notes.append(
            "Installed shared libraries without Python extension evidence: "
            + ", ".join(sorted(set(unclassified)))
        )
    return sorted(result, key=lambda e: (-e["cumulative_time"], e["path"]))
