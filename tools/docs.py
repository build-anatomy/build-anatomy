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

    def visit(group, parent, prefix="", depth=2):
        for name in sorted(group.commands):
            command = group.commands[name]
            label = (prefix + " " + name).strip()
            with click.Context(command, info_name=name, parent=parent) as context:
                sections.append(
                    f"{'#' * depth} {label}\n\n```text\n{command.get_help(context)}\n```\n"
                )
                if isinstance(command, click.Group):
                    visit(command, context, label, depth + 1)

    with click.Context(main, info_name="build-anatomy") as parent:
        visit(main, parent)
    return "\n".join(sections)


def prepare(work: Path, base: str) -> Path:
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
        if "<!-- DOCS_VERSION -->" in text:
            version = tomllib.loads((ROOT / "pyproject.toml").read_text())["project"][
                "version"
            ]
            text = text.replace("<!-- DOCS_VERSION -->", version)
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
    # Only these reviewed template overrides belong to the manual. Do not copy
    # other checkout files into the published tree or affect report rendering.
    overrides = work / "overrides"
    if overrides.exists():
        shutil.rmtree(overrides)
    for name in ("main.html", "partials/header.html", "partials/source.html"):
        source = ROOT / "docs/overrides" / name
        if source.is_symlink():
            raise ValueError(f"Symlink in documentation templates: {source}")
        target = overrides / name
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(source, target)
    config += (
        "\n[project.extra]\nmanual_home = "
        + json.dumps(public_root(base) + DESTINATIONS["home"])
        + "\n"
    )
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
    config = prepare(work, base)
    # Do not export pages left by an earlier navigation or an unrelated file
    # dropped into the staging output. Only this build's curated inputs ship.
    if (work / "site").exists():
        shutil.rmtree(work / "site")
    # Use the installed interpreter's Zensical without requiring its CLI on PATH.
    subprocess.run(
        [
            sys.executable,
            "-I",
            "-m",
            "zensical",
            "build",
            "--strict",
            "--clean",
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


def install(site: Path, manual: Path, base: str) -> None:
    """Install trusted freshly built docs after catalog assembly, before upload.

    Never merge an artifact-supplied docs directory or follow a symlink. The
    caller owns assembly; this function neither collects reports nor deploys.
    """
    from tools.check_docs import check_links

    if site.is_symlink() or manual.is_symlink():
        raise ValueError("Documentation installation does not accept symlink roots")
    if not (site / "index.html").is_file() or not (manual / "index.html").is_file():
        raise ValueError("Catalog and manual must both have index.html entry points")
    for root in (site, manual):
        if any(path.is_symlink() for path in root.rglob("*")):
            raise ValueError(f"Unexpected symlink in {root}")
    destination = site / "docs"
    if destination.exists() or destination.is_symlink():
        raise ValueError(
            "The docs namespace is reserved; refusing to merge existing content"
        )
    shutil.copytree(manual, destination)
    # Check docs and the homepage against the actual assembled catalog. Older
    # retained reports need not satisfy the current manual's link conventions.
    # Explicit example slots may be absent during legitimate partial recovery.
    check_links(
        site,
        base=public_root(base),
        pages=[site / "index.html", *destination.rglob("*.html")],
        optional=[
            public_root(base) + p for k, p in DESTINATIONS.items() if k != "home"
        ],
    )


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("command", choices=("build", "serve", "install"))
    parser.add_argument("--public-root", default=PUBLIC_ROOT)
    parser.add_argument("--output", type=Path, default=ROOT / "build/docs-site")
    parser.add_argument("--address", default="127.0.0.1:8000")
    parser.add_argument("--site", type=Path, help="Assembled catalog for install")
    args = parser.parse_args()
    if args.command == "build":
        build(args.output, args.public_root)
    elif args.command == "install":
        if args.site is None:
            parser.error("install requires --site")
        install(args.site, args.output, args.public_root)
    else:
        # Preview canonical URLs stay local. Staging is intentionally explicit;
        # restart docs-serve after editing Markdown or navigation.
        work = ROOT / "build/docs-preview"
        config = prepare(work, f"http://{args.address}/")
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
