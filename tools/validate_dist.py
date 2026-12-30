"""Build and validate the same release artifacts in PR and release CI.

Run with the locked Python 3.11 `dist` Pixi environment. Deliberately do not
import Build Anatomy here: smoke tests must use an installed distribution,
outside the checkout, rather than accidentally testing the editable install.
"""

from __future__ import annotations

import argparse
import configparser
from collections import Counter
from email.parser import BytesParser
import importlib.metadata
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tarfile
import tempfile
import tomllib
import zipfile

from packaging.requirements import Requirement
from packaging.utils import parse_sdist_filename, parse_wheel_filename
from packaging.version import Version


ROOT = Path(__file__).resolve().parents[1]
LICENSE_FILES = (
    "LICENSE",
    "src/build_anatomy/_vendor/ninjatracing/LICENSE",
    "src/build_anatomy/_vendor/tablesort/LICENSE",
)


def require(condition: bool, message: str) -> None:
    if not condition:
        raise ValueError(message)


def check_metadata(data: bytes, project: dict, readme: bytes) -> None:
    metadata = BytesParser().parsebytes(data)
    require(Version(metadata["Metadata-Version"]) >= Version("2.4"), "Metadata < 2.4")
    for field, value in {
        "Name": "build-anatomy",
        "Version": project["version"],
        "Requires-Python": ">=3.11",
        "License-Expression": "MIT AND Apache-2.0",
        "Description-Content-Type": "text/markdown",
        "Summary": project["description"],
    }.items():
        require(metadata.get_all(field) == [value], f"Invalid {field}")
    require(not metadata.get_all("License"), "Legacy License field")
    require(
        not any(c.startswith("License ::") for c in metadata.get_all("Classifier", [])),
        "Legacy license classifier",
    )
    require(
        Counter(metadata.get_all("License-File", [])) == Counter(LICENSE_FILES),
        "Missing, duplicate or unexpected License-File",
    )
    require(
        Counter(metadata.get_all("Project-URL", []))
        == Counter(f"{key}, {value}" for key, value in project["urls"].items()),
        "Project URLs differ",
    )
    requirements = [Requirement(r) for r in metadata.get_all("Requires-Dist", [])]
    runtime = [
        str(r) for r in requirements if not r.marker or "extra" not in str(r.marker)
    ]
    require(
        Counter(runtime)
        == Counter(str(Requirement(r)) for r in project["dependencies"]),
        "Runtime dependencies differ (or developer tools leaked into runtime)",
    )
    # Core Metadata is UTF-8 even without MIME Content-Type/charset headers.
    require(
        metadata.get_payload(decode=True).decode("utf-8").strip()
        == readme.decode("utf-8").strip(),
        "README differs",
    )


def check_archives(output: Path, root: Path = ROOT) -> tuple[Path, Path]:
    project = tomllib.loads((root / "pyproject.toml").read_text())["project"]
    wheels, sdists = list(output.glob("*.whl")), list(output.glob("*.tar.gz"))
    require(len(wheels) == len(sdists) == 1, "Expected exactly one wheel and one sdist")
    wheel, sdist = wheels[0], sdists[0]
    require(set(output.iterdir()) == {wheel, sdist}, "Unexpected distribution output")
    for name, version in (
        parse_wheel_filename(wheel.name)[:2],
        parse_sdist_filename(sdist.name),
    ):
        require(name == "build-anatomy", "Wrong distribution filename")
        require(str(version) == project["version"], "Distribution version differs")

    with zipfile.ZipFile(wheel) as archive:
        require(
            len(archive.namelist()) == len(set(archive.namelist())),
            "Duplicate wheel member",
        )
        wheel_files = {
            name: archive.read(name)
            for name in archive.namelist()
            if not name.endswith("/")
        }
    with tarfile.open(sdist) as archive:
        members = archive.getmembers()
        require(
            len(members) == len({m.name for m in members}), "Duplicate sdist member"
        )
        require(
            not any(m.issym() or m.islnk() for m in members), "Unexpected sdist link"
        )
        sdist_files = {
            m.name: archive.extractfile(m).read() for m in members if m.isfile()
        }

    sdist_root = sdist.name.removesuffix(".tar.gz")
    metadata_paths = [p for p in wheel_files if p.endswith(".dist-info/METADATA")]
    require(len(metadata_paths) == 1, "Expected one wheel METADATA")
    dist_info = metadata_paths[0].removesuffix("/METADATA")
    readme = (root / "README.md").read_bytes()
    check_metadata(wheel_files[metadata_paths[0]], project, readme)
    check_metadata(sdist_files[f"{sdist_root}/PKG-INFO"], project, readme)
    require(
        sdist_files[f"{sdist_root}/README.md"] == readme, "Missing or altered README"
    )
    require(
        sdist_files[f"{sdist_root}/pyproject.toml"]
        == (root / "pyproject.toml").read_bytes(),
        "Altered pyproject.toml",
    )
    for relative in LICENSE_FILES:
        original = (root / relative).read_bytes()
        require(
            sdist_files.get(f"{sdist_root}/{relative}") == original,
            f"sdist license: {relative}",
        )
        require(
            wheel_files.get(f"{dist_info}/licenses/{relative}") == original,
            f"wheel license: {relative}",
        )

    # Compare every package resource, not just Python modules. This catches lost
    # templates, CSS, JS, logos and package-local licenses after a packaging edit.
    package_files = {
        p.relative_to(root / "src").as_posix(): p.read_bytes()
        for p in (root / "src/build_anatomy").rglob("*")
        if p.is_file() and "__pycache__" not in p.parts and p.suffix != ".pyc"
    }
    for name, content in package_files.items():
        require(
            wheel_files.get(name) == content,
            f"Missing or altered wheel resource: {name}",
        )
        require(
            sdist_files.get(f"{sdist_root}/src/{name}") == content,
            f"Missing or altered sdist resource: {name}",
        )
    require(
        {p for p in wheel_files if not p.startswith(dist_info + "/")}
        == set(package_files),
        "Unexpected wheel package files",
    )
    for name in sdist_files:
        parts = Path(name).parts
        require(parts[0] == sdist_root and ".." not in parts, "Invalid sdist path")
        require(
            not {
                ".pixi",
                ".cache",
                "tmp",
                "dist",
                "build",
                "build_report",
                "site",
                "__pycache__",
            }.intersection(parts),
            f"Incidental build/report tree in sdist: {name}",
        )
    entries = configparser.ConfigParser()
    entries.read_string(wheel_files[f"{dist_info}/entry_points.txt"].decode())
    require(
        dict(entries["console_scripts"]) == {"build-anatomy": "build_anatomy.cli:main"},
        "Wrong CLI entry point",
    )
    return wheel, sdist


def run(command: list[str], cwd: Path, env: dict[str, str]) -> None:
    print("+", " ".join(command), flush=True)
    subprocess.run(command, cwd=cwd, env=env, check=True)


def smoke_install(
    distribution: Path, work: Path, version: str, *, report: bool
) -> None:
    work.mkdir()
    env = {
        k: v
        for k, v in os.environ.items()
        if k not in {"PYTHONPATH", "PYTHONHOME", "VIRTUAL_ENV"}
    }
    venv = work / "venv"
    run([sys.executable, "-I", "-m", "venv", str(venv)], work, env)
    bindir = venv / ("Scripts" if os.name == "nt" else "bin")
    python = str(bindir / ("python.exe" if os.name == "nt" else "python"))
    cli = str(bindir / ("build-anatomy.exe" if os.name == "nt" else "build-anatomy"))
    env["PATH"] = str(bindir) + os.pathsep + env["PATH"]
    run(
        [python, "-I", "-m", "pip", "--isolated", "install", str(distribution)],
        work,
        env,
    )
    run([python, "-I", "-m", "pip", "check"], work, env)
    run(
        [
            python,
            "-I",
            "-c",
            "import importlib.metadata as m; import pathlib, sys; "
            "import build_anatomy as b; "
            "from build_anatomy.model import BuildRun; "
            "from build_anatomy.storage import encode_run, decode_run, validator; "
            "assert all(validator(name) for name in ('wheel-snapshot', 'wheel-comparison', 'bloaty-result', 'wheel-bloaty', 'wheel-bloaty-comparison')); "
            "assert decode_run(encode_run(BuildRun())).id; "
            "assert 'pyarrow' not in sys.modules; "
            f"assert m.version('build-anatomy') == b.__version__ == {version!r}; "
            "assert pathlib.Path(b.__file__).resolve().is_relative_to(pathlib.Path(sys.prefix)); "
            "assert m.distribution('build-anatomy').read_text('direct_url.json') is not None",
        ],
        work,
        env,
    )
    run([cli, "--help"], work, env)
    if not report:
        return

    # Exercise installed schemas/assets with no source checkout or build tree.
    wheel_copy = work / distribution.name
    shutil.copyfile(distribution, wheel_copy)
    wheel_json = work / "wheel.json"
    run(
        [
            cli,
            "wheel",
            "inspect",
            str(wheel_copy),
            "--json",
            str(wheel_json),
            "--html",
            str(work / "wheel.html"),
        ],
        work,
        env,
    )
    wheel_copy.unlink()
    run(
        [
            cli,
            "wheel",
            "compare",
            str(wheel_json),
            str(wheel_json),
            "--json",
            str(work / "comparison.json"),
            "--html",
            str(work / "comparison.html"),
        ],
        work,
        env,
    )

    fixture = work / "fixture"
    fixture.mkdir()
    (fixture / "build.ninja").write_text(
        "rule cc\n  command = cc -c $in -o $out\nbuild example.o: cc example.c\n"
    )
    (fixture / ".ninja_log").write_text("# ninja log v7\n0\t120\t0\texample.o\tabc\n")
    (fixture / "example.o").write_bytes(b"fixture")
    run([cli, "analyze", "--build-dir", str(fixture)], work, env)
    run(
        [
            cli,
            "graph",
            "--build-dir",
            str(fixture),
            "--format",
            "svg",
            "--output",
            str(work / "graph"),
        ],
        work,
        env,
    )
    # Nested output exercises report-relative links under the new Pages prefix.
    output = work / "build-anatomy/fixtures/native"
    run(
        [
            cli,
            "report",
            str(fixture),
            "--output-dir",
            str(output),
            "--no-graph",
            "--site-url",
            "https://build-anatomy.github.io/build-anatomy/fixtures/native/",
        ],
        work,
        env,
    )
    require(
        (output / "site/index.html").is_file(), "Installed CLI did not build a site"
    )
    for source, target in {
        "_vendor/tablesort/LICENSE": "js/tablesort-LICENSE.txt",
        "_vendor/tablesort/tablesort.js": "js/tablesort.js",
        "assets/report.css": "css/report.css",
        "assets/logo.svg": "assets/logo.svg",
    }.items():
        require(
            (output / "site" / target).read_bytes()
            == (ROOT / "src/build_anatomy" / source).read_bytes(),
            f"Report resource differs: {target}",
        )

    archive = work / "portable-run"
    run([cli, "save", "--build-dir", str(fixture), "--output", str(archive)], work, env)
    shutil.rmtree(fixture)
    run([cli, "validate", str(archive)], work, env)
    run([cli, "analyze", "--run", str(archive)], work, env)
    run(
        [
            cli,
            "report",
            "--run",
            str(archive),
            "--output-dir",
            str(work / "replay"),
            "--no-graph",
        ],
        work,
        env,
    )


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--outdir", type=Path, default=ROOT / "dist")
    args = parser.parse_args()
    output = args.outdir.resolve()
    require(
        not output.exists(), f"Output already exists: {output}; choose a fresh --outdir"
    )
    project = tomllib.loads((ROOT / "pyproject.toml").read_text())["project"]
    with tempfile.TemporaryDirectory(prefix="build-anatomy-dist-") as temporary:
        work = Path(temporary)
        built = work / "dist"
        env = os.environ.copy()
        # Build's isolated backend environment uses the Flit version locked by
        # Pixi, rather than silently selecting a different backend at release.
        constraints = work / "backend-constraints.txt"
        constraints.write_text(
            f"flit_core=={importlib.metadata.version('flit_core')}\n"
        )
        env["PIP_CONSTRAINT"] = str(constraints)
        # Default `build` creates an sdist, then builds its wheel from that sdist.
        run([sys.executable, "-I", "-m", "build", "--outdir", str(built)], ROOT, env)
        wheel, sdist = check_archives(built)
        run(
            [
                sys.executable,
                "-I",
                "-m",
                "twine",
                "check",
                "--strict",
                str(wheel),
                str(sdist),
            ],
            work,
            env,
        )
        smoke_install(wheel, work / "wheel-install", project["version"], report=True)
        smoke_install(sdist, work / "sdist-install", project["version"], report=False)
        from uv_smoke import smoke

        smoke(wheel, work / "uv-install", project["version"])
        # Export only after every check passes. A failed run cannot leave stale
        # or half-validated artifacts for the release job to upload.
        output.parent.mkdir(parents=True, exist_ok=True)
        shutil.copytree(built, output)
    print(f"Validated wheel and sdist: {output}")


if __name__ == "__main__":
    main()
