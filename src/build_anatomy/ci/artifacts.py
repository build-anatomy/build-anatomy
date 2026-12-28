"""Archive build evidence independently of build orchestration."""

from pathlib import Path
import shutil


def collect_data(output: Path, destination: Path) -> None:
    """Keep diagnostics and wheels, not gigabytes of objects or a build venv."""
    destination.mkdir(parents=True, exist_ok=True)
    for name in (
        "metadata.json",
        "build-command.json",
        "stage-timings.json",
        "dependencies.txt",
        "cpuinfo.txt",
        "meminfo.txt",
        "resources",
        "run-context.json",
        "normalized-run",
        "wheels",
    ):
        path = output / name
        if path.is_dir():
            shutil.copytree(path, destination / name)
        elif path.exists():
            shutil.copy2(path, destination / name)
    for path in output.glob("*.log"):
        shutil.copy2(path, destination / path.name)
    build = output / "build"
    for name in (
        ".ninja_log",
        "compiler-deps.json",
        "build.ninja",
        "compile_commands.json",
        "meson-info",
        "meson-logs",
    ):
        path = build / name
        target = destination / ("ninja-log.txt" if name == ".ninja_log" else name)
        if path.is_dir():
            shutil.copytree(path, target)
        elif path.exists():
            shutil.copy2(path, target)


def archive_build(build: Path, destination: Path) -> None:
    """Keep a relocatable analysis tree, including nested Ninja manifests.

    Object files are deliberately excluded. The dependency snapshot retains
    discovered headers after those objects and the original source disappear.
    Only files inside the build root are copied; external includes are noted by
    their absence on reanalysis rather than copying arbitrary host files.
    """
    if not build.exists():
        return
    destination.mkdir(parents=True, exist_ok=True)
    names = {
        ".ninja_log",
        "compiler-deps.json",
        "build.ninja",
        "compile_commands.json",
        "meson-info",
        "meson-logs",
        "build-anatomy-packaging.json",
        "buildalyzer-packaging.json",
        "CMakeCache.txt",
        ".cmake/api/v1/reply",
        "CMakeFiles/CMakeConfigureLog.yaml",
        "CMakeFiles/CMakeOutput.log",
        "CMakeFiles/CMakeError.log",
    }
    if (build / "build.ninja").exists():
        from ..ninja_parser import parse_ninja_file

        try:
            ninja = parse_ninja_file(build / "build.ninja")
            names.update(ninja.manifest_files)
            names.update(ninja.loaded_dyndeps)
        except (OSError, ValueError):
            pass  # Failed setup can leave an incomplete manifest.
    names.update(p.name for p in build.glob("install_manifest*.txt"))
    root = build.resolve()
    for name in sorted(names):
        path = (root / name).absolute()
        if not path.is_relative_to(root) or not path.resolve().is_relative_to(root):
            continue
        target = destination / path.relative_to(root)
        if path.is_dir():
            shutil.copytree(path, target, dirs_exist_ok=True)
        elif path.is_file():
            target.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(path, target)
