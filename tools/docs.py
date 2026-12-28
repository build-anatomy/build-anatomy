"""Build the manual independently of report collection or catalog publishing.

Stage an explicit set of source pages: an unlisted Markdown file is not public.
The resulting tree has index.html at its root and can be mounted under /docs/.
Cross-site destinations are relative at build time, so moving a deployment only
requires changing --public-root and rebuilding, not editing the manual.
"""

from __future__ import annotations

import argparse
import json
from pathlib import Path, PurePosixPath
import posixpath
import shutil
import subprocess
import sys
import tomllib
from urllib.parse import urlsplit

ROOT = Path(__file__).resolve().parents[1]
PUBLIC_ROOT = "https://build-anatomy.github.io/build-anatomy/"
DESTINATIONS = {
    "home": "index.html",
    "python_example": "scipy/dev/index.html",
    "native_example": "native/ninja/release/index.html",
}


def pages(nav):
    for item in nav:
        for value in item.values():
            if isinstance(value, list):
                yield from pages(value)
            else:
                yield value


def public_root(value: str) -> str:
    parsed = urlsplit(value)
    if (
        parsed.scheme not in ("http", "https")
        or not parsed.netloc
        or parsed.query
        or parsed.fragment
    ):
        raise ValueError(
            "Public root must be an HTTP(S) URL without a query or fragment"
        )
    return value.rstrip("/") + "/"


def cli_help() -> str:
    # Read Click's current inventory, without executing any build commands.
    # Use this checkout even before an editable install has been made.
    sys.path.insert(0, str(ROOT / "src"))
    import click
    from build_anatomy.cli import main

    sections = []
    with click.Context(main, info_name="build-anatomy") as parent:
        for name in sorted(main.commands):
            command = main.commands[name]
            with click.Context(command, info_name=name, parent=parent) as context:
                sections.append(
                    f"## {name}\n\n```text\n{command.get_help(context)}\n```\n"
                )
    return "\n".join(sections)


def prepare(work: Path, output: Path, base: str) -> Path:
    config = (ROOT / "zensical-docs.toml").read_text()
    nav = tomllib.loads(config)["project"]["nav"]
    sources = work / "sources"
    if sources.exists():
        shutil.rmtree(sources)
    sources.mkdir(parents=True)
    for name in pages(nav):
        path = PurePosixPath(name)
        if path.is_absolute() or ".." in path.parts or path.suffix != ".md":
            raise ValueError(f"Invalid documentation source: {name}")
        source = ROOT / "docs" / name
        if source.is_symlink():
            raise ValueError(f"Symlink in documentation sources: {source}")
        text = source.read_text()
        if "<!-- CLI_HELP -->" in text:
            text = text.replace("<!-- CLI_HELP -->", cli_help())
        # Markdown links are source-relative. Zensical adjusts them for
        # directory URLs when it renders each page.
        route = path.parent
        for key, destination in DESTINATIONS.items():
            link = posixpath.relpath(destination, "docs/" + str(route))
            text = text.replace("{{" + key + "}}", link)
        if "{{" in text:
            raise ValueError(f"Unresolved documentation link in {name}")
        target = sources / name
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(text)
    assets = ROOT / "docs/assets"
    if any(p.is_symlink() for p in assets.rglob("*")):
        raise ValueError("Symlink in documentation assets")
    shutil.copytree(assets, sources / "assets")
    # Invoke exactly the installed interpreter's Zensical. No dependency CLI
    # needs to be on PATH, including inside an isolated uv tool environment.
    config = config.replace(
        "[project]\n",
        "[project]\n"
        + "\n".join(
            f"{key} = {json.dumps(value)}"
            for key, value in {
                "docs_dir": "sources",
                "site_dir": "site",
                "site_url": public_root(base) + "docs/",
            }.items()
        )
        + "\n",
        1,
    )
    destination = work / "zensical.toml"
    destination.write_text(config)
    return destination


def build(output: Path, base: str = PUBLIC_ROOT) -> Path:
    work = ROOT / "build/docs-work"
    config = prepare(work, output, base)
    subprocess.run(
        [
            sys.executable,
            "-I",
            "-m",
            "zensical",
            "build",
            "--strict",
            "--config-file",
            str(config),
        ],
        cwd=work,
        check=True,
    )
    from tools.check_docs import check_links

    check_links(
        work / "site",
        base=public_root(base) + "docs/",
        optional=[public_root(base) + p for p in DESTINATIONS.values()],
    )
    if output.exists():
        if output.is_symlink() or not (output / "docs-build.json").is_file():
            raise ValueError(f"Refusing to replace unrecognized docs output: {output}")
        shutil.rmtree(output)
    shutil.copytree(work / "site", output)
    revision = subprocess.run(
        ["git", "rev-parse", "HEAD"],
        cwd=ROOT,
        capture_output=True,
        text=True,
        check=True,
    ).stdout.strip()
    (output / "docs-build.json").write_text(
        json.dumps(
            {
                "source_revision": revision,
                "public_root": public_root(base),
                "mount": "docs/",
                "entry_point": "index.html",
            },
            indent=2,
        )
        + "\n"
    )
    return output


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("command", choices=("build", "serve"))
    parser.add_argument("--public-root", default=PUBLIC_ROOT)
    parser.add_argument("--output", type=Path, default=ROOT / "build/docs-site")
    parser.add_argument("--address", default="127.0.0.1:8000")
    args = parser.parse_args()
    if args.command == "build":
        build(args.output, args.public_root)
    else:
        # Preview canonical URLs stay local. Staging is intentionally explicit;
        # restart docs-serve after editing Markdown or navigation.
        work = ROOT / "build/docs-preview"
        config = prepare(work, args.output, f"http://{args.address}/")
        subprocess.run(
            [
                sys.executable,
                "-I",
                "-m",
                "zensical",
                "serve",
                "--config-file",
                str(config),
                "--dev-addr",
                args.address,
            ],
            cwd=work,
            check=True,
        )


if __name__ == "__main__":
    main()
