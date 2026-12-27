"""Read target-specific compiler parameters from Meson's saved introspection.

The Ninja backend groups source files by (language, parameter list), so keeping
each source block preserves per-source variants. This is richer than global
build options and avoids reimplementing Ninja command/response-file expansion.
Paths may have been made absolute by Meson; these are configured parameters,
not a reconstructed shell command or a record of implicit compiler defaults.
"""

from __future__ import annotations

from collections import Counter, defaultdict
from html import escape
import json
import os
from pathlib import Path
import shlex

from .report import target_label


def _key(path: str, root: Path) -> str:
    return os.path.normpath(os.path.join(root, path))


class TargetSettings:
    """Index metadata once for all extension pages; don't invoke Meson again."""

    def __init__(self, build_dir: Path | None, build=None):
        self.root = Path(build_dir or ".").resolve()
        self.targets = {}
        self.parents = {}
        self.error = None
        if build_dir is None:
            self.error = "No build directory was supplied."
            return
        try:
            targets = json.loads(
                (self.root / "meson-info/intro-targets.json").read_text()
            )
            if not isinstance(targets, list):
                raise ValueError("Expected a list of Meson targets")
            for target in targets:
                for output in target["filename"]:
                    self.targets[_key(output, self.root)] = target
        except (OSError, ValueError, KeyError, TypeError) as exc:
            self.error = f"Meson target metadata is unavailable: {exc}"
            self.targets.clear()
        if build is not None:
            for stmt in build.build_statements:
                # Order-only prerequisites can be generators or build barriers,
                # not linked code. Compiler-discovered headers don't establish
                # library membership either, so neither belongs in this walk.
                inputs = [
                    _key(path, self.root) for path in stmt.inputs + stmt.implicit_deps
                ]
                for output in stmt.outputs:
                    self.parents[_key(output, self.root)] = inputs

    def _describe(self, target: dict) -> dict:
        compile_groups, link_groups = [], []
        for group in target.get("target_sources", []):
            if "linker" in group:
                link_groups.append(group)
            elif "compiler" in group:
                compile_groups.append(group)
        return {
            "name": target["name"],
            "outputs": [
                os.path.relpath(_key(path, self.root), self.root)
                for path in target["filename"]
            ],
            "type": target.get("type", "unknown"),
            "defined_in": target.get("defined_in"),
            "compile_groups": compile_groups,
            "link_groups": link_groups,
        }

    def for_target(self, path: str) -> dict:
        key = _key(path, self.root)
        data = {
            "schema_version": 1,
            "source": "meson-info/intro-targets.json",
            "target": None,
            "dependencies": [],
            "notes": [],
        }
        if self.error:
            data["notes"].append(self.error)
            return data
        target = self.targets.get(key)
        if target is None:
            data["notes"].append(f"No Meson target metadata matched {path}.")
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
                and dependency.get("type")
                in {"static library", "shared library", "shared module"}
            ):
                identity = tuple(dependency["filename"])
                if identity not in selected:
                    selected.add(identity)
                    data["dependencies"].append(self._describe(dependency))
            # Stop at object compilation and code-generation tools. Otherwise a
            # header generator's own libraries could look like part of the .so.
            if current.lower().endswith((".o", ".obj")) or (
                dependency is not None
                and dependency.get("type") in {"executable", "custom"}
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
        lines += [
            f"{'#' * heading} {title}",
            "",
            f"Compiler command: {target_label(_compiler_label(group.get('compiler', [])))}.",
            "",
            applies,
            "",
        ]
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
            "No target compiler settings are available. Keep `meson-info/intro-targets.json` with the build artifacts to include them in this page.",
            "",
        ]
        if data:
            lines += [target_label(note) + "\n" for note in data["notes"]]
        return "\n".join(lines)
    lines += [
        "Parameters from Meson's saved target introspection. Sources with the same compiler arguments are shown together. "
        "These include target and dependency options, rather than only global build options. "
        "Categories are for browsing; complete ordered parameters and source lists are expandable. "
        "Meson may normalize paths to absolute paths. Implicit compiler defaults are not listed.",
        "",
    ]
    lines += _render_target(data["target"])
    if data["dependencies"]:
        lines += [
            "### Linked build targets",
            "",
            "These targets have their own compiler settings. Their flags are not assumed to apply to this extension's sources. "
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
