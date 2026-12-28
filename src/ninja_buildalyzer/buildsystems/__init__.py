"""Select saved build metadata; this layer never configures a project."""

from pathlib import Path


def read_metadata(build_dir: Path, profile: str = "auto"):
    build_dir = Path(build_dir)
    cmake = (build_dir / "CMakeCache.txt").exists() or (
        build_dir / ".cmake/api/v1/reply"
    ).is_dir()
    meson = (build_dir / "meson-info").is_dir()
    if cmake and meson:
        raise ValueError(
            "Both CMake and Meson metadata found; use an unmixed build archive"
        )
    if (cmake and profile in {"meson", "meson-python"}) or (
        meson and profile in {"cmake", "scikit-build-core"}
    ):
        raise ValueError(f"Profile {profile!r} contradicts the saved build metadata")
    if cmake or profile in {"cmake", "scikit-build-core"}:
        from .cmake import read_metadata as read
    else:
        from .meson import read_metadata as read
    return read(build_dir)
