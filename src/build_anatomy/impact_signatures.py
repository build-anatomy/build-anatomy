"""Compact comparison evidence, never executable commands or public flag strings.

Only verified source/build roots are interchangeable. An unfamiliar absolute
path or missing response-file content is not normalized by guessing: callers
can still compare graph inputs, but cannot claim equivalent argument evidence.
"""

from collections import defaultdict
import hashlib
import json
from pathlib import Path
import re
import shlex

from .build_metadata import absolute, relative


def digest(value):
    return hashlib.sha256(json.dumps(value, sort_keys=True).encode()).hexdigest()


def action_settings(build_dir, metadata, observations=None):
    paths = metadata.paths

    def normalize(arguments, cwd):
        external = []
        normalized = []
        for argument in arguments:
            if (
                re.search(r"(?:^|,)@", argument) is not None
                or ";" in argument
                or "&&" in argument
            ):
                return None  # Response files/shell composition need richer capture.
            value = argument
            # Keep argument order, macro values and include precedence. Only
            # path-bearing arguments are resolved relative to the recorded cwd.
            prefix = ""
            for option in ("-isystem", "-iquote", "-I", "-L"):
                if value.startswith(option) and len(value) > len(option):
                    prefix, value = option, value[len(option) :]
                    break
            if prefix or (not value.startswith("-") and "/" in value):
                value = absolute(value, cwd)
            for root, label in sorted(
                [
                    (r, label)
                    for r, label in (
                        (paths.build, "<build>"),
                        (paths.source, "<source>"),
                    )
                    if r
                ],
                key=lambda pair: -len(pair[0]),
            ):
                value = re.sub(re.escape(root) + r"(?=/|$)", lambda _: label, value)
            if value.startswith("/") or re.search(r"[=,]/", value):
                external.append(value)
            normalized.append(prefix + value)
        return dict(arguments=digest(normalized), context=digest(sorted(set(external))))

    records = observations.get("compile_commands") if observations is not None else None
    if observations is None:
        try:
            records = json.loads(
                (Path(build_dir) / "compile_commands.json").read_text()
            )
        except (OSError, ValueError):
            pass
    settings = defaultdict(list)
    for entry in records or []:
        try:
            args = entry.get("arguments") or shlex.split(entry["command"])
            if any(arg.endswith("/_measure.py") for arg in args) and "--" in args:
                args = args[args.index("--") + 1 :]
            if args and Path(args[0]).name in {"ccache", "sccache"}:
                args = args[1:]
            output = entry.get("output")
            if not output:
                output = next(
                    (args[i + 1] for i, arg in enumerate(args[:-1]) if arg == "-o"),
                    None,
                )
            if output:
                cwd = entry.get("directory", paths.build)
                key = paths.output(absolute(output, cwd))
                settings[key].append(normalize(args, cwd))
        except (ValueError, KeyError, TypeError):
            continue
    for target in metadata.targets:
        if target.link_groups:
            args = [
                a
                for group in target.link_groups
                for a in group.get("linker", []) + group.get("parameters", [])
            ]
            for output in target.outputs:
                settings[paths.output(output)].append(
                    normalize(args, paths.build) if args else None
                )
    # Ambiguity is explicit; never pick an arbitrary compilation variant.
    return {
        key: values[0] if len(values) == 1 else None for key, values in settings.items()
    }


def input_key(path, paths):
    absolute_path = paths.absolute(path)
    for root, prefix in ((paths.build, "build:"), (paths.source, "source:")):
        if (tail := relative(absolute_path, root)) is not None:
            return prefix + tail
    # External names remain private; different external contexts are not proof
    # that the PR changed flags or inputs.
    return "external:" + digest(absolute_path)
