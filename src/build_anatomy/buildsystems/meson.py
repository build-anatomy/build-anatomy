"""Read saved Meson introspection once; never invoke Meson during analysis."""

from __future__ import annotations

import json
from pathlib import Path

from ..build_metadata import BuildMetadata, BuildPaths, NativeTarget


def read_metadata(build_dir: Path) -> BuildMetadata:
    local = str(build_dir.absolute()).replace("\\", "/")
    data = BuildMetadata(BuildPaths(local, local))
    directory = build_dir / "meson-info"
    if not directory.is_dir():
        return data
    data.build_system = "meson"
    data.settings_source = "meson-info/intro-targets.json"

    def read(name, expected):
        path = directory / name
        if not path.exists():
            return None
        try:
            value = json.loads(path.read_text())
            if not isinstance(value, expected):
                raise ValueError(f"Expected {expected.__name__}")
            return value
        except (OSError, ValueError) as exc:
            data.notes.append(f"Cannot read {name}: {exc}")
            return None

    info = read("meson-info.json", dict) or {}
    roots = info.get("directories", {})
    if isinstance(roots, dict):
        recorded = roots.get("build")
        source = roots.get("source")
        if isinstance(recorded, str) and recorded:
            data.paths.build = recorded.replace("\\", "/").rstrip("/")
        if isinstance(source, str) and source:
            data.paths.source = source.replace("\\", "/").rstrip("/")
    project = read("intro-projectinfo.json", dict) or {}
    data.project_name = project.get("descriptive_name")
    data.project_version = project.get("version")
    options = read("intro-buildoptions.json", list) or []
    data.configuration = {
        o["name"]: o.get("value")
        for o in options
        if isinstance(o, dict) and isinstance(o.get("name"), str)
    }
    data.machines = read("intro-machines.json", dict) or {}
    data.toolchains = read("intro-compilers.json", dict) or {}
    data.installed = read("intro-installed.json", dict) or {}
    targets = read("intro-targets.json", list)
    data.targets_available = targets is not None
    ids = set()
    for i, raw in enumerate(targets or []):
        try:
            if not isinstance(raw, dict):
                raise ValueError("Expected a target object")
            outputs = raw.get("filename", [])
            if isinstance(outputs, str):
                outputs = [outputs]
            if not isinstance(outputs, list) or not all(
                isinstance(p, str) for p in outputs
            ):
                raise ValueError("Expected output paths")
            groups = raw.get("target_sources", [])
            if not isinstance(groups, list) or not all(
                isinstance(g, dict) for g in groups
            ):
                raise ValueError("Expected source groups")
            identity = str(raw.get("id", f"target-{i}"))
            if identity in ids:
                raise ValueError(f"Duplicate target ID {identity}")
            ids.add(identity)
            compile_groups = [
                g for g in groups if "compiler" in g and "linker" not in g
            ]
            link_groups = [g for g in groups if "linker" in g]
            installs = raw.get("install_filename", []) or []
            if isinstance(installs, str):
                installs = [installs]
            installs = [p for p in installs if isinstance(p, str)]
            installs.extend(
                data.installed[p]
                for p in outputs
                if isinstance(data.installed.get(p), str)
                and data.installed[p] not in installs
            )
            data.targets.append(
                NativeTarget(
                    id=identity,
                    name=raw.get(
                        "name", data.paths.output(outputs[0]) if outputs else identity
                    ),
                    kind=raw.get("type", "unknown"),
                    outputs=[data.paths.output(p) for p in outputs],
                    compile_groups=compile_groups,
                    link_groups=link_groups,
                    sources=[
                        s
                        for g in groups
                        for key in ("sources", "generated_sources")
                        for s in g.get(key, [])
                        if isinstance(s, str)
                    ],
                    dependencies=raw.get("depends", []),
                    installed=bool(raw.get("installed")),
                    install_paths=installs,
                    subproject=raw.get("subproject") or None,
                    defined_in=raw.get("defined_in"),
                )
            )
        except (ValueError, TypeError, KeyError) as exc:
            data.notes.append(f"Skipping target {i}: {exc}")
    return data
