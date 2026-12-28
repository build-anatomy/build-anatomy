"""Trusted Python catalog choices, separate from generic wheel orchestration."""

from __future__ import annotations

import json
import re
from pathlib import Path
import subprocess

SCIKIT_PACKAGES = {"pyzmq", "onnx", "rapidfuzz"}


def profile_for(package: str) -> str:
    return "scikit-build-core" if package in SCIKIT_PACKAGES else "meson-python"


def settings(package: str, prefix: Path) -> tuple[list[str], dict[str, str]]:
    prefix = str(prefix)
    common = [f"-DCMAKE_PREFIX_PATH={prefix}"]
    if package == "pyzmq":
        return common + [
            f"-DZMQ_PREFIX={prefix}",
            "-DPYZMQ_NO_BUNDLE=ON",
            "-DPYZMQ_BACKEND=cython",
        ], {}
    if package == "onnx":
        return common + [
            "-DONNX_BUILD_CUSTOM_PROTOBUF=OFF",
            "-DONNX_USE_PROTOBUF_SHARED_LIBS=ON",
            "-DONNX_BUILD_TESTS=OFF",
            "-DONNX_USE_UNITY_BUILD=OFF",
            "-DONNX_ML=ON",
            f"-DONNX_CUSTOM_PROTOC_EXECUTABLE={prefix}/bin/protoc",
        ], {}
    if package == "rapidfuzz":
        return common, {"RAPIDFUZZ_BUILD_EXTENSION": "true"}
    return [], {}


def external_versions(prefix: Path, package: str) -> list[str]:
    # Record the locked native libraries actually present in the wheel prefix.
    # These are external prerequisites, not work attributed to this Ninja graph.
    wanted = {"cmake", "ninja"} | {
        "pyzmq": {"zeromq", "libsodium"},
        "onnx": {"libprotobuf", "protobuf", "libabseil"},
    }.get(package, set())
    records = []
    for path in (prefix / "conda-meta").glob("*.json"):
        data = json.loads(path.read_text())
        if data["name"] in wanted:
            records.append(f"{data['name']}=={data['version']} ({data['build']})")
    return sorted(records)


def verify(package: str, evidence: dict, build: Path, prefix: Path) -> None:
    if package not in SCIKIT_PACKAGES:
        return
    from ..buildsystems.cmake import read_metadata
    from ..pipeline import BuildInputs, read_inputs, analyze

    metadata = read_metadata(build)
    report = analyze(
        read_inputs(
            BuildInputs(
                build,
                resources=build.parent / "resources"
                if (build.parent / "resources").exists()
                else None,
                wheel=Path(evidence["wheel"]),
                profile="scikit-build-core",
            )
        )
    )
    if (build.parent / "resources").exists() and not any(
        "cpu_s" in t for t in report.slowest_targets
    ):
        raise ValueError(
            "No captured compiler invocations match the selected Ninja build"
        )
    modules = [e["name"] for e in report.extension_modules]
    expected = {"pyzmq": "zmq.backend.cython._zmq", "onnx": "onnx.onnx_cpp2py_export"}
    if not modules or (package in expected and expected[package] not in modules):
        raise ValueError(
            f"{package}: expected compiled Python extensions, found {modules}"
        )
    cache = {}
    for line in (build / "CMakeCache.txt").read_text().splitlines():
        if "=" in line and ":" in line.split("=", 1)[0]:
            cache[line.split(":", 1)[0]] = line.split("=", 1)[1]
    if package == "pyzmq":
        selected = cache.get("LIBZMQ_LIBRARY", "")
        if not selected.startswith(str(prefix) + "/") or any(
            t.name in {"libzmq", "libsodium"} for t in metadata.targets
        ):
            raise ValueError("PyZMQ did not use the external ZeroMQ library")
        evidence["external_choice"] = (
            "External conda-forge ZeroMQ and libsodium; Cython bindings only."
        )
    elif package == "onnx":
        for key in ("Protobuf_LIBRARY", "ONNX_CUSTOM_PROTOC_EXECUTABLE"):
            if not cache.get(key, "").startswith(str(prefix) + "/"):
                raise ValueError(f"ONNX did not use external {key}")
        if any(
            "protobuf" in (t.subproject or "").lower()
            or t.name in {"protoc", "libprotobuf", "gtest"}
            for t in metadata.targets
        ):
            raise ValueError("Unexpected in-tree Protobuf/test dependency build")
        protoc = subprocess.check_output(
            [str(prefix / "bin/protoc"), "--version"], text=True
        ).strip()
        python_pb = [
            d.split("==", 1)[1]
            for d in evidence["dependencies"]
            if d.lower().startswith("protobuf==")
        ]
        if (
            not python_pb
            or protoc.split()[-1].split(".")[-2:] != python_pb[0].split(".")[-2:]
        ):
            raise ValueError(f"Protobuf tooling mismatch: {protoc}; Python {python_pb}")
        evidence["external_choice"] = (
            f"External conda-forge Protobuf ({protoc}) and Abseil; tests and unity builds disabled; ONNX ML enabled."
        )
    else:
        root = Path(evidence["source_root"])
        if (root / ".git").exists():
            submodules = subprocess.check_output(
                ["git", "-C", str(root), "submodule", "status", "--recursive"],
                text=True,
            )
            if any(
                line.startswith(("-", "+", "U")) for line in submodules.splitlines()
            ):
                raise ValueError(
                    "RapidFuzz submodules do not match the recorded commits"
                )
            evidence["submodules"] = submodules.splitlines()
        evidence["external_choice"] = (
            "Compiled RapidFuzz implementation; rapidfuzz-cpp included in the measured build."
        )
        evidence["pregenerated_cython"] = sorted(
            str(p.relative_to(root)) for p in (root / "src/rapidfuzz").rglob("*.cxx")
        )
    # These two projects declare dynamic versions using source files. Read the
    # literals without importing the project or loading its extension modules.
    root = Path(evidence["source_root"])
    source_version = None
    if package == "onnx":
        source_version = (root / "VERSION_NUMBER").read_text().strip()
    elif package == "rapidfuzz":
        match = re.search(
            r"__version__(?:\s*:\s*str)?\s*=\s*[\"']([^\"']+)",
            (root / "src/rapidfuzz/__init__.py").read_text(),
        )
        if not match:
            raise ValueError("Cannot verify RapidFuzz's source version")
        source_version = match[1]
    if source_version:
        from packaging.version import Version

        if Version(source_version) != Version(evidence["version"]):
            raise ValueError("Wheel version does not match the recorded source version")
    evidence["extensions"] = modules
