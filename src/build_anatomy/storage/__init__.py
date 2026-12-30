"""Explicit versioned codecs and offline validation for portable build data."""

from __future__ import annotations

from dataclasses import asdict, fields, is_dataclass
from copy import deepcopy
from datetime import datetime
from functools import cache
from importlib.resources import files
import json
from typing import Any

from ..model import (
    BuildRun,
    Source,
    Machine,
    Environment,
    Configuration,
    Provenance,
    Completeness,
)


@cache
def validator(name: str):
    from jsonschema import Draft202012Validator, FormatChecker
    from referencing import Registry, Resource

    registry = Registry()
    schemas = {}
    for path in files("build_anatomy.schemas").joinpath("v1").iterdir():
        if path.name.endswith(".json"):
            schema = json.loads(path.read_text())
            Draft202012Validator.check_schema(schema)
            schemas[path.name] = schema
            registry = registry.with_resource(
                schema["$id"], Resource.from_contents(schema)
            )
    checker = FormatChecker()

    @checker.checks("date-time", raises=(ValueError, TypeError))
    def timestamp(value):
        if not isinstance(value, str):
            return True
        return datetime.fromisoformat(value.replace("Z", "+00:00")).tzinfo is not None

    # No retrieval callback: unregistered references cannot access the network.
    return Draft202012Validator(
        schemas[name + ".json"], registry=registry, format_checker=checker
    )


def validate_document(name: str, document: dict) -> None:
    if name in {"run", "summary"} and document.get("format_version") != 1:
        raise ValueError(
            f"Unsupported {name} format version: {document.get('format_version')!r}"
        )
    from jsonschema import ValidationError

    try:
        validator(name).validate(document)
    except ValidationError as exc:
        field = "/".join(str(p) for p in exc.absolute_path)
        raise ValueError(f"{name}: {field or '/'}: {exc.message}") from exc
    if name == "artifact" and any(
        key in document["extensions"]
        for key in (
            "build-anatomy.bloaty.sections/1",
            "build-anatomy.bloaty.symbols/1",
            "build-anatomy.bloaty.compileunits/1",
        )
    ):
        from ..analyzers.evidence import validate_extensions

        validate_extensions(document["extensions"])


def encode_run(run: BuildRun, *, validate: bool = True) -> dict[str, Any]:
    collections = {"actions", "resources", "dependencies", "targets", "artifacts"}
    result = {}
    for item in fields(run):
        if item.name not in collections:
            value = getattr(run, item.name)
            result[item.name] = (
                asdict(value)
                if is_dataclass(value) and not isinstance(value, type)
                else deepcopy(value)
            )
    if validate:
        validate_document("run", result)
    return result


def decode_run(data: dict[str, Any]) -> BuildRun:
    validate_document("run", data)
    env = data["environment"]
    return BuildRun(
        id=data["id"],
        format_version=data["format_version"],
        measured_at=data["measured_at"],
        status=data["status"],
        source=Source(**data["source"]),
        environment=Environment(
            analyzer=Machine(**env["analyzer"]),
            build=Machine(**env["build"]),
            output=Machine(**env["output"]),
            toolchains=env["toolchains"],
            linker=env["linker"],
            python_abi=env["python_abi"],
            dependencies=env["dependencies"],
        ),
        configuration=Configuration(**data["configuration"]),
        provenance=Provenance(**data["provenance"]),
        completeness=Completeness(**data["completeness"]),
        extensions=data["extensions"],
        inventory=data["inventory"],
    )
