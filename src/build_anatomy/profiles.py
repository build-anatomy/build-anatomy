"""Python packaging evidence is independent of build-system identification."""

from pathlib import Path
import re

_ABI = re.compile(
    r"\.(?:cpython-[^.]+|cp\d+[a-z]*-[^.]+|abi3|pypy[^.]+|graalpy[^.]+)\.(?:so|pyd)$"
)


def resolve_profile(hint, metadata, build=None, wheel=None):
    if hint not in {"auto", "meson", "meson-python", "cmake", "scikit-build-core"}:
        raise ValueError(f"Unsupported analysis profile: {hint}")
    system = metadata.build_system if metadata else None
    if (system == "cmake" and hint in {"meson", "meson-python"}) or (
        system == "meson" and hint in {"cmake", "scikit-build-core"}
    ):
        raise ValueError(f"Profile {hint!r} contradicts {system} metadata")
    if hint != "auto":
        return hint
    outputs = [o for t in (metadata.targets if metadata else []) for o in t.outputs]
    if build is not None:
        outputs.extend(o for s in build.build_statements for o in s.outputs)
    installs = [
        p for t in (metadata.targets if metadata else []) for p in t.install_paths
    ]
    if (
        (metadata and metadata.packaging.get("profile") == "scikit-build-core")
        or wheel is not None
        or any(_ABI.search(o) for o in outputs)
        or any(
            "/site-packages/" in p.replace("\\", "/")
            or "/dist-packages/" in p.replace("\\", "/")
            for p in installs
        )
    ):
        return "scikit-build-core" if system == "cmake" else "meson-python"
    return system or "ninja"


def project_extensions(
    metadata,
    native,
    build,
    actions,
    build_dir,
    profile,
    *,
    explicit_python=False,
    wheel_contents=None,
    outputs=None,
):
    if profile == "scikit-build-core" and metadata is not None:
        from .python_artifacts import cmake_extensions

        return cmake_extensions(
            metadata, native, build, build_dir, wheel_contents, actions, outputs=outputs
        )
    if profile != "meson-python":
        return []
    from .analyzer import analyze_extension_modules, _extract_module_name

    if metadata is None or not metadata.targets_available:
        # Explicit Python context permits the historical untagged-name fallback.
        return (
            analyze_extension_modules(
                build, actions, build_dir, metadata, outputs=outputs
            )
            if build is not None and actions is not None
            else []
        )
    work = {t["id"]: t for t in (native or {}).get("targets", [])}
    result = []
    for target in metadata.targets:
        if target.kind != "shared module" or not target.installed:
            continue
        for output in target.outputs:
            python_install = any(
                "/site-packages/" in p.replace("\\", "/")
                or "/dist-packages/" in p.replace("\\", "/")
                for p in target.install_paths
            )
            # Untagged modules require package evidence or an explicit Python
            # profile. A tagged binding elsewhere does not turn native plugins
            # in the same project into Python extensions.
            packaged = any(
                f["path"] == output for f in (wheel_contents or {}).get("files", [])
            )
            if not (
                explicit_python or _ABI.search(output) or python_install or packaged
            ):
                continue
            if Path(output).suffix not in {".so", ".pyd"}:
                continue
            size = None
            if outputs is not None:
                observed = outputs.get(metadata.paths.output(output), {}).get(
                    "size_bytes"
                )
                size = observed / 2**20 if observed is not None else None
            else:
                try:
                    size = metadata.paths.local_file(output).stat().st_size / 2**20
                except OSError:
                    pass
            item = work.get(target.id)
            result.append(
                dict(
                    name=_extract_module_name(output),
                    path=output,
                    cumulative_time=item["inclusive"]["duration_s"] if item else 0.0,
                    file_size_mb=size,
                    native_target_id=target.id,
                    installed_path=next(
                        (
                            p
                            for p in target.install_paths
                            if Path(p).name == Path(output).name
                        ),
                        None,
                    ),
                )
            )
    return sorted(result, key=lambda e: (-e["cumulative_time"], e["path"]))
