"""Observed files, distinct from configured targets and command executions.

A path is a logical name within a root and stage. It is not a request to read
that path during replay. Alias IDs preserve inode deduplication without storing
host-specific device/inode numbers as portable identities.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path
import zipfile

from ..build_metadata import BuildMetadata, NativeTarget
from . import Action

# Configured targets already have backend-local IDs, settings and exact install
# rules. Reuse that model instead of introducing a second target vocabulary.
Target = NativeTarget


@dataclass
class Artifact:
    id: str
    path: str
    root: str = "build"
    kind: str = "file"
    stage: str = "build-output"
    producers: list[str] = field(default_factory=list)
    targets: list[str] = field(default_factory=list)
    file_bytes: int | None = None
    compressed_bytes: int | None = None
    container_id: str | None = None
    alias_of: str | None = None
    derived_from: list[str] = field(default_factory=list)
    binary_format: str | None = None
    architecture: str | None = None
    build_id: str | None = None
    sha256: str | None = None
    extensions: dict = field(default_factory=dict)


def collect_artifacts(
    metadata: BuildMetadata, actions: list[Action], wheel: Path | None = None
) -> list[Artifact]:
    owners: dict[str, list[str]] = {}
    producers: dict[str, list[str]] = {}
    for target in metadata.targets:
        for output in target.outputs:
            owners.setdefault(metadata.paths.output(output), []).append(target.id)
    for action in actions:
        for output in action.outputs:
            producers.setdefault(metadata.paths.output(output), []).append(action.id)
    artifacts: list[Artifact] = []
    inodes: dict[tuple[int, int], str] = {}
    for number, output in enumerate(sorted(owners.keys() | producers.keys())):
        artifact = Artifact(
            id=f"output-{number}",
            path=output,
            producers=producers.get(output, []),
            targets=owners.get(output, []),
        )
        try:
            path = metadata.paths.local_file(output)
            if path.is_file():
                stat = path.stat()
                artifact.file_bytes = stat.st_size
                inode = (stat.st_dev, stat.st_ino)
                artifact.alias_of = inodes.get(inode)
                inodes.setdefault(inode, artifact.id)
        except OSError:
            pass  # Configured/unbuilt or cleaned output; missing is not zero.
        artifacts.append(artifact)
    if wheel is not None:
        container = Artifact(
            id="wheel",
            path=wheel.name,
            root="package",
            kind="wheel",
            stage="wheel",
            file_bytes=wheel.stat().st_size,
        )
        artifacts.append(container)
        from ..python_artifacts import installed_key

        installs: dict[str, set[str]] = {}
        by_output = {a.path: a.id for a in artifacts if a.root == "build"}
        for rule in metadata.install_rules:
            key = installed_key(rule["destination"], metadata.configuration)
            output = metadata.paths.output(rule["output"])
            if key and output in by_output:
                installs.setdefault(key, set()).add(by_output[output])
        with zipfile.ZipFile(wheel) as archive:
            infos = [i for i in archive.infolist() if not i.is_dir()]
            if len({i.filename for i in infos}) != len(infos):
                raise ValueError(
                    "Duplicate wheel members make artifact identity ambiguous"
                )
            for i, member in enumerate(sorted(infos, key=lambda x: x.filename)):
                # Only exact install evidence supplies a transformation. No join
                # by basename, and no implication that wheel bytes equal build bytes.
                sources = installs.get(member.filename, set())
                artifacts.append(
                    Artifact(
                        id=f"member-{i}",
                        path=member.filename,
                        root="package",
                        stage="wheel-member",
                        container_id=container.id,
                        file_bytes=member.file_size,
                        compressed_bytes=member.compress_size,
                        derived_from=sorted(sources) if len(sources) == 1 else [],
                    )
                )
    return artifacts


def output_measurements(artifacts: list[Artifact]) -> dict[str, dict]:
    return {
        a.path: {"size_bytes": a.file_bytes, "file_id": a.alias_of or a.id}
        for a in artifacts
        if a.stage == "build-output"
    }
