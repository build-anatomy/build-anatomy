"""Portable observations. Identity belongs to a measurement, never to its HTML."""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Any, TYPE_CHECKING
from uuid import uuid4

if TYPE_CHECKING:
    from ..build_metadata import NativeTarget
    from .artifacts import Artifact

FORMAT_VERSION = 1


def new_id() -> str:
    return str(uuid4())


def utc_now() -> str:
    return datetime.now(timezone.utc).isoformat()


@dataclass
class Source:
    repository: str | None = None
    revision: str | None = None
    dirty: bool | None = None
    tag: str | None = None
    version: str | None = None
    url: str | None = None
    sha256: str | None = None
    branch: str | None = None
    committed_at: str | None = None
    released_at: str | None = None


@dataclass
class Machine:
    os: str | None = None
    architecture: str | None = None
    cpu_model: list[str] = field(default_factory=list)
    available_cpus: int | None = None
    memory_bytes: int | None = None


@dataclass
class Environment:
    analyzer: Machine = field(default_factory=Machine)
    build: Machine = field(default_factory=Machine)
    output: Machine = field(default_factory=Machine)
    toolchains: dict[str, str] = field(default_factory=dict)
    linker: str | None = None
    python_abi: str | None = None
    dependencies: list[str] = field(default_factory=list)


@dataclass
class Configuration:
    build_system: str | None = None
    executor: str | None = None
    packaging_backend: str | None = None
    profile: str = "auto"
    requested: dict[str, Any] = field(default_factory=dict)
    verified: dict[str, Any] = field(default_factory=dict)
    jobs: int | None = None
    cache: str = "unknown"


@dataclass
class Provenance:
    method: str = "import"
    tool_version: str | None = None
    ci: dict[str, Any] = field(default_factory=dict)


@dataclass
class Completeness:
    status: str = "partial"
    reasons: list[str] = field(default_factory=lambda: ["not-collected"])


@dataclass
class Summary:
    run_id: str
    observation_digest: str | None = None
    definition: str = "build-anatomy.summary/1"
    context: dict[str, Any] = field(default_factory=dict)
    details_sha256: str | None = None
    executor_elapsed_ns: int | None = None
    end_to_end_ns: int | None = None
    action_work_ns: int | None = None
    compiler_cpu_ns: int | None = None
    peak_process_rss_bytes: int | None = None
    wheel_bytes: int | None = None
    installed_bytes: int | None = None
    action_count: int = 0
    measured_actions: int = 0
    format_version: int = FORMAT_VERSION


@dataclass
class BuildRun:
    id: str = field(default_factory=new_id)
    format_version: int = FORMAT_VERSION
    measured_at: str | None = None
    status: str = "unknown"
    source: Source = field(default_factory=Source)
    environment: Environment = field(default_factory=Environment)
    configuration: Configuration = field(default_factory=Configuration)
    provenance: Provenance = field(default_factory=Provenance)
    completeness: Completeness = field(default_factory=Completeness)
    extensions: dict[str, Any] = field(default_factory=dict)
    inventory: dict[str, Any] = field(default_factory=dict)
    actions: list[Action] = field(default_factory=list)
    resources: list[ResourceObservation] = field(default_factory=list)
    dependencies: list[Dependency] = field(default_factory=list)
    targets: list[NativeTarget] = field(default_factory=list)
    artifacts: list[Artifact] = field(default_factory=list)


@dataclass
class Action:
    id: str
    outputs: list[str] = field(default_factory=list)
    inputs: list[str] = field(default_factory=list)
    kind: str = "unknown"
    state: str = "unobserved"
    tool: str | None = None
    language: str | None = None
    parent_id: str | None = None
    start_ns: int | None = None
    end_ns: int | None = None
    duration_ns: int | None = None
    clock: str | None = None
    resolution_ns: int | None = None
    scope: str = "executor-command"
    graph_node: str | None = None
    resource_ids: list[str] = field(default_factory=list)
    variant: str | None = None


@dataclass
class ResourceObservation:
    id: str
    action_id: str | None = None
    method: str = "linux-wait4/1"
    compiler_cpu_ns: int | None = None
    peak_process_rss_bytes: int | None = None
    scope: str = "compiler-and-reaped-descendants"
    association: str = "unmatched"
    reason: str | None = None
    evidence: dict[str, Any] = field(default_factory=dict)


@dataclass
class Dependency:
    producer: str
    consumer: str
    kind: str
    granularity: str = "configured-command"
    completeness: str = "observed"
