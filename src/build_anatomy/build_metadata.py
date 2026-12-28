"""Backend-neutral configured targets and lexical artifact identities.

Backend IDs belong to one build. Output keys, not display names or compiler
host paths, join this metadata to Ninja's commands. No file must exist for that
join: archived builds retain their original source/build directory identities.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path
import posixpath
import re


def absolute(path: str, root: str) -> str:
    path = path.replace("\\", "/")
    if not path.startswith("/") and not re.match(r"^[A-Za-z]:/", path):
        path = root + "/" + path
    return posixpath.normpath(path)


def relative(path: str, root: str | None) -> str | None:
    return (
        path[len(root.rstrip("/")) + 1 :]
        if root and path.startswith(root.rstrip("/") + "/")
        else None
    )


@dataclass
class BuildPaths:
    local: str
    build: str
    source: str | None = None

    def absolute(self, path: str) -> str:
        local = relative(path.replace("\\", "/"), self.local)
        return absolute(local if local is not None else path, self.build)

    def output(self, path: str) -> str:
        value = self.absolute(path)
        return relative(value, self.build) or value

    def local_file(self, output: str) -> Path:
        """Only build-root aliases relocate; external paths keep their identity."""
        return Path(self.local) / self.output(output)


@dataclass
class NativeTarget:
    id: str
    name: str
    kind: str
    outputs: list[str]
    compile_groups: list[dict] = field(default_factory=list)
    link_groups: list[dict] = field(default_factory=list)
    sources: list[str] = field(default_factory=list)
    dependencies: list[str] = field(default_factory=list)
    installed: bool = False
    install_paths: list[str] = field(default_factory=list)
    subproject: str | None = None
    defined_in: str | None = None

    def settings(self) -> dict:
        """Compatibility representation for existing per-extension exports."""
        return dict(
            name=self.name,
            outputs=self.outputs,
            type=self.kind,
            defined_in=self.defined_in,
            compile_groups=self.compile_groups,
            link_groups=self.link_groups,
        )


@dataclass
class BuildMetadata:
    paths: BuildPaths
    build_system: str | None = None
    project_name: str | None = None
    project_version: str | None = None
    configuration: dict = field(default_factory=dict)
    machines: dict = field(default_factory=dict)
    toolchains: dict = field(default_factory=dict)
    targets: list[NativeTarget] = field(default_factory=list)
    installed: dict = field(default_factory=dict)
    install_rules: list[dict] = field(default_factory=list)
    installed_files: list[str] | None = None
    packaging: dict = field(default_factory=dict)
    notes: list[str] = field(default_factory=list)
    targets_available: bool = False
    settings_source: str | None = None
