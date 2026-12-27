"""Archive build evidence independently of build orchestration."""

from pathlib import Path
import shutil


def collect_data(output: Path, destination: Path) -> None:
    """Keep diagnostics and wheels, not gigabytes of objects or a build venv."""
    destination.mkdir(parents=True, exist_ok=True)
    for name in (
        "metadata.json",
        "dependencies.txt",
        "cpuinfo.txt",
        "meminfo.txt",
        "resources",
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

