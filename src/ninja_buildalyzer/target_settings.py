"""Present saved target settings without reconstructing shell commands.

Meson exposes ordered argument arrays. CMake exposes ordered fragments, with
include/define metadata separate from actual compilation database invocations.
"""

from __future__ import annotations

from collections import Counter, defaultdict
from html import escape
import os
import json
from pathlib import Path
import shlex
from itertools import groupby

from .report import target_label


def _key(path: str, root: Path) -> str:
    return os.path.normpath(os.path.join(root, path))


class TargetSettings:
    """Index metadata once for all extension pages; don't invoke a build system again."""

    def __init__(self, build_dir: Path | None, build=None, metadata=None):
        from .buildsystems import read_metadata

        self.root = Path(build_dir or ".").resolve()
        self.metadata = metadata or read_metadata(self.root)
        self.paths = self.metadata.paths
        self.targets = {}
        self.parents = {}
        self.error = None
        if not self.metadata.targets_available:
            self.error = "Target compiler metadata is unavailable."
        # Never choose arbitrarily when several logical targets own an output.
        candidates = defaultdict(list)
        for target in self.metadata.targets:
            for output in target.outputs:
                candidates[self.paths.output(output)].append(target)
        self.ambiguous = {key for key, values in candidates.items() if len(values) > 1}
        self.targets = {
            key: values[0] for key, values in candidates.items() if len(values) == 1
        }
        if build is not None:
            for stmt in build.build_statements:
                inputs = [
                    self.paths.output(path) for path in stmt.inputs + stmt.implicit_deps
                ]
                for output in stmt.outputs:
                    self.parents[self.paths.output(output)] = inputs

    def _describe(self, target) -> dict:
        return target.settings()

    def for_target(self, path: str) -> dict:
        key = self.paths.output(path)
        data = {
            "schema_version": 1,
            "source": self.metadata.settings_source,
            "target": None,
            "dependencies": [],
            "notes": [],
        }
        if key in self.ambiguous:
            data["notes"].append(
                f"Multiple targets match {path}; settings are ambiguous."
            )
            return data
        if self.error:
            data["notes"].append(self.error)
            return data
        target = self.targets.get(key)
        if target is None:
            data["notes"].append(f"No build target metadata matched {path}.")
            return data
        data["target"] = self._describe(target)
        visited, selected = set(), set()
        pending = list(self.parents.get(key, []))
        while pending:
            current = pending.pop()
            if current in visited:
                continue
            visited.add(current)
            dependency = self.targets.get(current)
            if (
                dependency is not None
                and dependency is not target
                and dependency.kind
                in {
                    "static library",
                    "shared library",
                    "shared module",
                    "object library",
                }
            ):
                identity = tuple(dependency.outputs)
                if identity not in selected:
                    selected.add(identity)
                    data["dependencies"].append(self._describe(dependency))
            # Stop at object compilation and code-generation tools. Otherwise a
            # header generator's own libraries could look like part of the .so.
            if current.lower().endswith((".o", ".obj")) or (
                dependency is not None and dependency.kind in {"executable", "custom"}
            ):
                continue
            pending.extend(self.parents.get(current, []))
        data["dependencies"].sort(key=lambda target: target["outputs"])
        if not self.parents:
            data["notes"].append(
                "Linked build-target settings require the Ninja graph; only this target's settings are shown."
            )
        return data


def parameter_groups(parameters: list[str]) -> dict[str, list[list[str]]]:
    """Classify for browsing without dropping tokens or changing their order.

    An option and its separate value stay together. The original complete
    parameter list is also shown: category views must not imply a reordered
    command, especially for flags where the last occurrence wins.
    """
    result = defaultdict(list)
    paired = {
        "-I",
        "-isystem",
        "-iquote",
        "-idirafter",
        "-F",
        "-iframework",
        "/I",
        "-D",
        "-U",
        "/D",
        "/U",
        "-include",
        "-imacros",
        "-isysroot",
        "--sysroot",
        "-target",
        "--target",
        "-arch",
        "-x",
        "-J",
        "-Xclang",
        "-Xcompiler",
    }
    args = iter(parameters)
    for arg in args:
        tokens = [arg]
        if arg in paired:
            value = next(args, None)
            if value is not None:
                tokens.append(value)
        if arg.startswith(
            ("-I", "-isystem", "-iquote", "-idirafter", "-F", "-iframework", "/I")
        ):
            category = "Include search paths"
        elif arg.startswith(("-D", "-U", "/D", "/U")):
            category = "Definitions"
        elif arg.startswith(("-W", "-fdiagnostics", "/W", "/wd", "/we")) or arg == "-w":
            category = "Diagnostics"
        elif arg.startswith(
            (
                "-O",
                "-g",
                "-std",
                "-m",
                "-f",
                "/O",
                "/std:",
                "/arch:",
                "/Z",
                "/EH",
                "/GR",
                "/MD",
                "/MT",
            )
        ) or arg in {
            "-pthread",
            "-target",
            "--target",
            "-arch",
            "-x",
            "-isysroot",
            "--sysroot",
        }:
            category = "Code generation & ABI"
        else:
            category = "Other parameters"
        result[category].append(tokens)
    return dict(result)


def _flags(tokens: list[list[str]]) -> str:
    return (
        '<div class="compiler-flags">'
        + "".join(target_label(shlex.join(args)) for args in tokens)
        + "</div>"
    )


def _compiler_label(command: list[str]) -> str:
    # Hide only our known transparent measurement wrapper in the short label;
    # retain the complete command (including launchers) in the evidence below.
    if any(Path(arg).name == "_measure.py" for arg in command) and "--" in command:
        command = command[command.index("--") + 1 :]
    return (
        shlex.join([Path(command[0]).name, *command[1:]]) if command else "Not recorded"
    )


def _cmake_settings(group: dict) -> list[str]:
    lines = [
        "Configured CMake fragments, in recorded order. Include paths and definitions are separate metadata; "
        "these are not a reconstructed invocation or implicit compiler defaults.",
        "",
    ]
    # Contiguous role groups retain the File API's ordering; chips keep a long
    # warning list compact without splitting or reassembling shell fragments.
    for role, fragments in groupby(
        group.get("fragments", []), key=lambda f: f.get("role", "flags")
    ):
        chips = (
            '<div class="compiler-flags">'
            + "".join(target_label(f["fragment"]) for f in fragments)
            + "</div>"
        )
        lines += [f"**{escape(role.capitalize())}**", "", chips, ""]
    for key in ("includes", "defines"):
        values = group.get(key, [])
        if values:
            lines += [f'??? info "{key.capitalize()} ({len(values)})"', ""]
            for item in values:
                value = item.get("path", item.get("define", ""))
                lines += [
                    f"    - {target_label(value)}"
                    + (" (system)" if item.get("isSystem") else "")
                ]
            lines.append("")
    invocations = group.get("invocations", [])
    if invocations:
        lines += [
            '??? info "Recorded invocations · compile_commands.json"',
            "",
            "    These commands are separate evidence from the configured fragments above.",
            "",
        ]
        for command in invocations:
            value = (
                json.dumps(command["arguments"])
                if "arguments" in command
                else command.get("command", "")
            )
            lines += [
                f"    Working directory: {target_label(command['directory'])}",
                "",
                f"    {target_label(value)}",
                "",
            ]
    return lines


def _render_target(target: dict, heading: int = 3) -> list[str]:
    lines = []
    if target.get("defined_in"):
        lines += [f"Defined in {target_label(target['defined_in'])}.", ""]
    languages = {
        "cpp": "C++",
        "c": "C",
        "fortran": "Fortran",
        "cython": "Cython",
        "cuda": "CUDA",
        "objc": "Objective-C",
        "objcpp": "Objective-C++",
    }
    language_counts = Counter(
        group.get("language") for group in target["compile_groups"]
    )
    language_index = Counter()
    for group in target["compile_groups"]:
        language = languages.get(
            group.get("language"), group.get("language", "Unknown")
        )
        sources = group.get("sources", [])
        generated = group.get("generated_sources", [])
        paths = list(dict.fromkeys(sources + generated))
        language_index[group.get("language")] += 1
        title = f"{escape(language)} compilation"
        source_label = (
            target_label(
                paths[0].replace("\\", "/").rsplit("/", 1)[-1], full_path=paths[0]
            )
            if len(paths) == 1
            else None
        )
        # A lone language group needs no arbitrary configuration number. When
        # flags vary within a language, identify the affected sources instead.
        if language_counts[group.get("language")] > 1:
            title += (
                f" for {source_label}"
                if source_label
                else f" · source group {language_index[group.get('language')]}"
            )
        if source_label:
            applies = f"Applies to {source_label}" + (
                " (generated)." if paths[0] in generated else "."
            )
        elif paths:
            applies = f"Applies to {len(paths)} source files"
            applies += (
                f", including {len(set(generated))} generated" if generated else ""
            )
            applies += ". These files share the same compiler arguments."
        else:
            applies = "No source files were recorded for these settings."
        identity = group.get("compiler_identity")
        compiler_label = (
            f"Compiler: {target_label(identity)}. Recorded command: "
            if identity
            else "Compiler command: "
        )
        lines += [
            f"{'#' * heading} {title}",
            "",
            compiler_label
            + f"{target_label(_compiler_label(group.get('compiler', [])))}.",
            "",
            applies,
            "",
        ]
        if group.get("settings_kind") == "cmake-fragments":
            lines += _cmake_settings(group)
            if paths:
                lines += [
                    '??? info "Sources"',
                    "",
                    *[f"    - {target_label(p)}" for p in paths],
                    "",
                ]
            continue
        groups = parameter_groups(group.get("parameters", []))
        for category in (
            "Code generation & ABI",
            "Other parameters",
            "Definitions",
            "Diagnostics",
            "Include search paths",
        ):
            if category not in groups:
                continue
            flags = _flags(groups[category])
            if category in {"Code generation & ABI", "Other parameters"}:
                lines += [f"**{category}**", "", flags, ""]
            else:
                lines += [
                    f'??? info "{category} ({len(groups[category])})"',
                    "",
                    f"    {flags}",
                    "",
                ]
        if not groups:
            lines += ["No compiler parameters were recorded for this source group.", ""]
        lines += [
            '??? info "Sources and complete ordered parameters"',
            "",
            f"    Compiler command (argument array): {target_label(json.dumps(group.get('compiler', [])))}",
            "",
            "    Parameters, in their original order:",
            "",
            f"    {_flags([[arg] for arg in group.get('parameters', [])])}",
            "",
        ]
        for label, paths in (
            ("Sources", sources),
            ("Generated sources", generated),
            ("Unity sources", group.get("unity_sources", [])),
        ):
            if paths:
                lines += (
                    [f"    **{label}**", ""]
                    + [f"    - {target_label(path)}" for path in paths]
                    + [""]
                )
    if not target["compile_groups"]:
        lines += [
            "No source compilation groups were recorded for this target (it may use prebuilt objects).",
            "",
        ]
    for group in target["link_groups"]:
        if group.get("settings_kind") == "cmake-fragments":
            lines += [
                f"{'#' * heading} {group['operation'].capitalize()} settings",
                "",
            ] + _cmake_settings(group)
            continue
        lines += [
            f"{'#' * heading} Linker settings",
            "",
            f"Command: {target_label(_compiler_label(group.get('linker', [])))}",
            "",
            _flags([[arg] for arg in group.get("parameters", [])]),
            "",
            '??? info "Full linker command prefix"',
            "",
            f"    {target_label(json.dumps(group.get('linker', [])))}",
            "",
        ]
    return lines


def render_target_settings(data: dict | None, download: str | None = None) -> str:
    lines = ["## Compiler and linker settings", ""]
    if not data or data["target"] is None:
        lines += [
            "No target compiler settings are available. Keep Meson introspection or CMake File API replies with the build artifacts to include them in this page.",
            "",
        ]
        if data:
            lines += [target_label(note) + "\n" for note in data["notes"]]
        return "\n".join(lines)
    lines += [
        "Parameters from the build system's saved target metadata. Sources with the same compiler arguments are shown together. "
        "These include target and dependency options, rather than only global build options. "
        "Categories are for browsing; complete ordered parameters and source lists are expandable. "
        "The build system may normalize paths to absolute paths. Implicit compiler defaults are not listed.",
        "",
    ]
    lines += _render_target(data["target"])
    if data["dependencies"]:
        lines += [
            "### Linked build targets",
            "",
            "These targets have their own compiler settings. Their flags are not assumed to apply to this target's sources. "
            "External prebuilt libraries have no compiler settings in this build's metadata.",
            "",
        ]
        for target in data["dependencies"]:
            title = escape(target["outputs"][0]).translate(
                {ord(c): f"&#{ord(c)};" for c in "|`*_[]!\\\n\r"}
            )
            lines += [
                f'??? info "{title}"',
                "",
                f"    {target_label(target['type'])}",
                "",
            ]
            lines += [
                "    " + line if line else ""
                for line in _render_target(target, heading=4)
            ]
    lines += [target_label(note) + "\n" for note in data["notes"]]
    if download:
        from urllib.parse import quote

        lines += [
            f"[Download these settings and source groups]({quote(download, safe='')}).",
            "",
        ]
    return "\n".join(lines)
