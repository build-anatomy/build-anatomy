"""Read one saved CMake File API generation, without invoking CMake.

The index is the transaction boundary: orphaned/older replies must never fill
holes in a failed configuration. Only referenced JSON inside the reply directory
is read. Cache entries are explicitly whitelisted, not copied into public data.
"""

from __future__ import annotations

import json
from pathlib import Path

from ..build_metadata import BuildMetadata, BuildPaths, NativeTarget, absolute

QUERY_HELP = (
    "CMake target metadata is incomplete or unavailable. Before the next configure, "
    "create empty codemodel-v2, cache-v2 and toolchains-v1 query files under "
    ".cmake/api/v1/query/client-build-anatomy/, or use build --profile cmake "
    "(native) or --profile scikit-build-core (wheel) "
    "with a fresh build directory. Analysis never reconfigures an existing tree."
)
LANGUAGES = {
    "C": "c",
    "CXX": "cpp",
    "Fortran": "fortran",
    "OBJC": "objc",
    "OBJCXX": "objcpp",
}
KINDS = {
    "EXECUTABLE": "executable",
    "STATIC_LIBRARY": "static library",
    "SHARED_LIBRARY": "shared library",
    "MODULE_LIBRARY": "shared module",
    "OBJECT_LIBRARY": "object library",
    "UTILITY": "custom",
    "INTERFACE_LIBRARY": "interface library",
}
CACHE_KEYS = {
    "CMAKE_GENERATOR",
    "CMAKE_BUILD_TYPE",
    "CMAKE_HOME_DIRECTORY",
    "CMAKE_CACHEFILE_DIR",
    "CMAKE_PROJECT_NAME",
    "CMAKE_PROJECT_VERSION",
    "CMAKE_INSTALL_PREFIX",
    "SKBUILD_PLATLIB_DIR",
    "SKBUILD_PURELIB_DIR",
}


def prepare_query(build_dir: Path) -> None:
    """Opt-in producer helper; readers never call this or create query files."""
    query = build_dir / ".cmake/api/v1/query/client-build-anatomy"
    query.mkdir(parents=True, exist_ok=True)
    for name in ("codemodel-v2", "cache-v2", "toolchains-v1"):
        (query / name).touch()


def _check_generator(name):
    if name and name != "Ninja":
        raise ValueError(
            f"CMake generator {name!r} is unsupported; use single-configuration Ninja"
        )


def read_metadata(build_dir: Path) -> BuildMetadata:
    local = str(build_dir.resolve())
    data = BuildMetadata(
        BuildPaths(local, local),
        build_system="cmake",
        settings_source="CMake File API (configured fragments)",
    )
    # Compatibility for immutable pre-rename build archives. Review removal
    # after 0.1.x; writers always use the current name.
    sidecar = build_dir / "build-anatomy-packaging.json"
    if not sidecar.exists():
        sidecar = build_dir / "buildalyzer-packaging.json"
    try:
        saved = json.loads(sidecar.read_text())
        if isinstance(saved, dict):
            data.packaging = {
                key: saved[key]
                for key in ("profile", "python_exports", "external_choice")
                if key in saved
            }
            if isinstance(saved.get("external_choice"), str):
                data.notes.append(saved["external_choice"])
    except (OSError, ValueError):
        pass
    cache = {}
    try:
        for line in (build_dir / "CMakeCache.txt").read_text().splitlines():
            key = line.split(":", 1)[0]
            if key in CACHE_KEYS and "=" in line:
                cache[key] = line.split("=", 1)[1]
    except OSError:
        pass
    _check_generator(cache.get("CMAKE_GENERATOR"))
    data.paths.build = cache.get("CMAKE_CACHEFILE_DIR", local)
    data.paths.source = cache.get("CMAKE_HOME_DIRECTORY")
    data.project_name = cache.get("CMAKE_PROJECT_NAME")
    data.project_version = cache.get("CMAKE_PROJECT_VERSION") or None
    data.configuration = dict(
        buildtype=cache.get("CMAKE_BUILD_TYPE"), generator=cache.get("CMAKE_GENERATOR")
    )
    directory = build_dir / ".cmake/api/v1/reply"

    def read(name):
        path = (directory / name).resolve()
        if not path.is_relative_to(directory.resolve()):
            raise ValueError("File API reference escapes the reply directory")
        value = json.loads(path.read_text())
        if not isinstance(value, dict):
            raise ValueError("Expected a File API object")
        return value

    indexes = sorted(directory.glob("index-*.json"))
    errors = sorted(directory.glob("error-*.json"))
    if errors and (not indexes or errors[-1].name[6:] > indexes[-1].name[6:]):
        data.notes.extend(
            [
                "The latest CMake configure failed; earlier replies are not used.",
                QUERY_HELP,
            ]
        )
        return data
    if not indexes:
        data.notes.append(QUERY_HELP)
        return data
    incomplete = False
    try:
        index = read(indexes[-1].name)
        generator = index.get("cmake", {}).get("generator", {})
        _check_generator(generator.get("name"))
        if generator.get("multiConfig"):
            raise ValueError("CMake Ninja Multi-Config is unsupported")
        data.configuration["generator"] = generator.get(
            "name", data.configuration["generator"]
        )
    except (OSError, ValueError, TypeError, AttributeError) as exc:
        if "unsupported" in str(exc):
            raise
        data.notes.extend([f"Cannot read current CMake index: {exc}", QUERY_HELP])
        return data

    def entries(obj, key):
        nonlocal incomplete
        value = obj.get(key, [])
        if not isinstance(value, list) or not all(isinstance(v, dict) for v in value):
            incomplete = True
            data.notes.append(f"Malformed CMake {key} list.")
            return []
        return value

    def object_for(kind, major):
        nonlocal incomplete
        refs = [
            obj
            for obj in entries(index, "objects")
            if obj.get("kind") == kind
            and isinstance(obj.get("version"), dict)
            and obj["version"].get("major") == major
        ]
        if not refs:
            incomplete = True
            data.notes.append(
                f"Current CMake index has no supported {kind} v{major} object."
            )
            return {}
        try:
            obj = read(
                max(refs, key=lambda x: x["version"].get("minor", 0))["jsonFile"]
            )
            if obj.get("kind") != kind or obj.get("version", {}).get("major") != major:
                raise ValueError("Object kind/version does not match the index")
            return obj
        except (OSError, ValueError, KeyError, TypeError, AttributeError) as exc:
            incomplete = True
            data.notes.append(f"Cannot read CMake {kind}: {exc}")
            return {}

    cache_reply = object_for("cache", 2)
    for entry in entries(cache_reply, "entries"):
        if entry.get("name") in CACHE_KEYS and isinstance(entry.get("value"), str):
            cache[entry["name"]] = entry.get("value")
    data.project_version = cache.get("CMAKE_PROJECT_VERSION") or None
    data.configuration.update(
        install_prefix=cache.get("CMAKE_INSTALL_PREFIX"),
        platlib=cache.get("SKBUILD_PLATLIB_DIR"),
        purelib=cache.get("SKBUILD_PURELIB_DIR"),
    )
    for item in entries(object_for("toolchains", 1), "toolchains"):
        compiler = item.get("compiler", {})
        if not isinstance(item.get("language"), str) or not isinstance(compiler, dict):
            incomplete = True
            data.notes.append("Malformed CMake toolchain entry.")
            continue
        # Keep compiler identity only, not a cache/environment dump.
        data.toolchains[item["language"]] = {
            k: compiler[k]
            for k in ("path", "id", "version")
            if isinstance(compiler.get(k), str)
        }
    model = object_for("codemodel", 2)
    try:
        roots = model["paths"]
        if not all(
            isinstance(roots.get(k), str) and roots[k] for k in ("build", "source")
        ):
            raise ValueError("Missing source/build roots")
        data.paths.build, data.paths.source = roots["build"], roots["source"]
        configs = model["configurations"]
        if len(configs) != 1:
            raise ValueError("Expected one CMake configuration")
        config = configs[0]
        data.configuration["buildtype"] = config["name"]
        projects = config.get("projects", [])
        data.project_name = projects[0]["name"] if projects else data.project_name
        data.configuration["projects"] = [p["name"] for p in projects]
        if "targets" not in config:
            raise ValueError("Missing target list")
        refs = entries(config, "targets")
        if not all(
            isinstance(r.get("id"), str) and isinstance(r.get("jsonFile"), str)
            for r in refs
        ):
            raise ValueError("Malformed target reference")
        data.targets_available = True
    except (KeyError, TypeError, ValueError, IndexError, AttributeError) as exc:
        data.notes.extend([f"Cannot read CMake codemodel: {exc}", QUERY_HELP])
        return data
    # An optional compilation database records actual invocations. Do not merge
    # its arguments with File API fragments or assume a source has one command.
    try:
        commands = json.loads((build_dir / "compile_commands.json").read_text())
        if not isinstance(commands, list):
            commands = []
        commands = [
            c
            for c in commands
            if isinstance(c, dict)
            and isinstance(c.get("file"), str)
            and isinstance(c.get("directory"), str)
        ]
    except (OSError, ValueError):
        commands = []
    aliases = set()
    ninja = None
    if (build_dir / "build.ninja").exists():
        from ..ninja_parser import parse_ninja_file

        try:
            ninja = parse_ninja_file(build_dir / "build.ninja")
            aliases = {
                data.paths.output(o)
                for s in ninja.build_statements
                if s.rule == "phony"
                for o in s.outputs
            }
        except (OSError, ValueError):
            pass
    # Exact artifact identities and producer edges delimit each target's work.
    # This also handles relocated archives and sources compiled for several
    # targets. Never infer ownership from CMake's object-directory spelling.
    objects = {}
    for ref in refs:
        try:
            raw = read(ref["jsonFile"])
            if not all(isinstance(raw.get(k), str) for k in ("id", "name", "type")):
                raise ValueError("Missing target identity/type")
            for key in ("artifacts", "sources"):
                value = raw.get(key, [])
                if not isinstance(value, list) or not all(
                    isinstance(v, dict) and isinstance(v.get("path"), str)
                    for v in value
                ):
                    raise ValueError(f"Malformed target {key}")
            objects[ref["id"]] = raw
        except (OSError, ValueError, KeyError, TypeError, AttributeError) as exc:
            incomplete = True
            data.notes.append(
                f"Cannot read CMake target {ref.get('name', 'unknown')}: {exc}"
            )
    owner = {}
    for identity, raw in objects.items():
        for artifact in raw.get("artifacts", []):
            owner.setdefault(data.paths.output(artifact["path"]), set()).add(identity)
    producers = {
        data.paths.output(o): stmt
        for stmt in (ninja.build_statements if ninja else [])
        for o in stmt.outputs
    }

    def owned_outputs(identity, roots):
        seen, pending = set(), list(roots)
        while pending:
            path = pending.pop()
            if path in seen or owner.get(path, {identity}) - {identity}:
                continue
            seen.add(path)
            if path in producers:
                stmt = producers[path]
                pending.extend(
                    data.paths.output(p)
                    for p in stmt.inputs + stmt.implicit_deps + stmt.order_only_deps
                )
        return seen

    def command_output(command):
        output = command.get("output")
        if output is not None and not isinstance(output, str):
            return None
        if not output:
            # Older compilation databases omit output. Read only the explicit
            # -o operand; never execute or reconstruct the recorded command.
            from ..diagnostics import _arguments, _output

            output = _output(_arguments(command))
        return (
            data.paths.output(absolute(output, command["directory"]))
            if output
            else None
        )

    ids = set()
    for ref in refs:
        if ref["id"] not in objects:
            continue
        try:
            raw = objects[ref["id"]]
            identity = raw["id"]
            if identity != ref["id"] or identity in ids:
                raise ValueError("Mismatched or duplicate target identity")
            ids.add(identity)
            outputs = [data.paths.output(a["path"]) for a in raw.get("artifacts", [])]
            # Utility targets have no artifact. CMake target names are unique;
            # only accept the exact alias verified in this Ninja graph.
            if not outputs and raw["type"] == "UTILITY" and raw["name"] in aliases:
                outputs = [raw["name"]]
            if not outputs:
                data.notes.append(
                    f"No producer output recorded for CMake target {raw['name']}; attribution is incomplete."
                )
            own_outputs = owned_outputs(identity, outputs)
            sources = raw.get("sources", [])
            groups = []
            for group in raw.get("compileGroups", []):
                selected = [sources[i] for i in group.get("sourceIndexes", [])]
                language = group["language"]
                compiler = data.toolchains.get(language, {}).get("path")
                paths = {absolute(s["path"], data.paths.source) for s in selected}
                invocations = []
                for command in commands:
                    if (
                        absolute(
                            command.get("file", ""),
                            command.get("directory", data.paths.build),
                        )
                        not in paths
                    ):
                        continue
                    try:
                        output = command_output(command)
                    except (ValueError, TypeError):
                        continue  # Malformed optional invocation, keep File API settings.
                    if output in own_outputs:
                        invocations.append(
                            {
                                k: command[k]
                                for k in (
                                    "directory",
                                    "file",
                                    "output",
                                    "arguments",
                                    "command",
                                )
                                if k in command
                            }
                        )
                groups.append(
                    dict(
                        language=LANGUAGES.get(language, language.lower()),
                        compiler=[compiler] if compiler else [],
                        compiler_identity=" ".join(
                            data.toolchains.get(language, {}).get(k, "")
                            for k in ("id", "version")
                        ).strip(),
                        parameters=[],
                        fragments=group.get("compileCommandFragments", []),
                        includes=group.get("includes", []),
                        defines=group.get("defines", []),
                        sources=[
                            absolute(s["path"], data.paths.source)
                            for s in selected
                            if not s.get("isGenerated")
                        ],
                        generated_sources=[
                            absolute(s["path"], data.paths.source)
                            for s in selected
                            if s.get("isGenerated")
                        ],
                        invocations=invocations,
                        settings_kind="cmake-fragments",
                    )
                )
            links = [
                dict(
                    linker=[],
                    parameters=[],
                    fragments=raw[key].get("commandFragments", []),
                    operation=key,
                    settings_kind="cmake-fragments",
                )
                for key in ("link", "archive")
                if key in raw
            ]
            install = raw.get("install", {})
            destinations = [
                absolute(d["path"], install.get("prefix", {}).get("path", "/"))
                for d in install.get("destinations", [])
            ]
            graph = raw.get("backtraceGraph", {})
            definition = None
            if "backtrace" in raw:
                definition = absolute(
                    graph["files"][graph["nodes"][raw["backtrace"]]["file"]],
                    data.paths.source,
                )
            project = (
                projects[ref["projectIndex"]]["name"] if "projectIndex" in ref else None
            )
            data.targets.append(
                NativeTarget(
                    id=identity,
                    name=raw["name"],
                    kind=KINDS.get(raw["type"], raw["type"]),
                    outputs=outputs,
                    compile_groups=groups,
                    link_groups=links,
                    sources=[absolute(s["path"], data.paths.source) for s in sources],
                    dependencies=[d["id"] for d in raw.get("dependencies", [])],
                    installed=bool(install),
                    install_paths=destinations,
                    subproject=project if project != data.project_name else None,
                    defined_in=definition,
                )
            )
        except (
            OSError,
            ValueError,
            KeyError,
            TypeError,
            IndexError,
            AttributeError,
        ) as exc:
            incomplete = True
            data.notes.append(
                f"Cannot read CMake target {ref.get('name', 'unknown')}: {exc}"
            )
    from ..python_artifacts import read_install_rules

    read_install_rules(data, config, read)
    if incomplete:
        data.notes.append(QUERY_HELP)
    return data
