"""Check static manual navigation without fetching external websites."""

from __future__ import annotations

from functools import cache
from html.parser import HTMLParser
from pathlib import Path
from urllib.parse import unquote, urljoin, urlsplit


class Links(HTMLParser):
    def __init__(self, path):
        super().__init__(convert_charrefs=True)
        self.ids = set()
        self.links = []
        self.feed(path.read_text())

    def handle_starttag(self, tag, attrs):
        attrs = dict(attrs)
        if attrs.get("id"):
            self.ids.add(attrs["id"])
        for key in ("href", "src", "data"):
            if attrs.get(key) and (key != "data" or tag == "object"):
                self.links.append(attrs[key])
        if attrs.get("srcset"):
            self.links.extend(
                part.strip().split()[0] for part in attrs["srcset"].split(",")
            )


def check_links(root: Path, *, base: str, pages=None, optional=()) -> list[str]:
    """Resolve URLs at their hosted mount, checking local files and fragment IDs.

    Optional catalog destinations may be absent during a partial recovery. Only
    those explicit URLs are exempt; missing manual pages/assets always fail.
    """
    root = root.resolve()
    base = base.rstrip("/") + "/"
    origin = urlsplit(base)
    errors, warnings = [], set()

    # Navigation and fragment links repeatedly refer to the same pages. Keep
    # this cache local so a subsequent check sees any rebuilt files.
    @cache
    def parse(path: Path) -> Links:
        return Links(path)

    for page in pages if pages is not None else sorted(root.rglob("*.html")):
        page = page.resolve()
        relative = page.relative_to(root).as_posix()
        page_url = urljoin(base, relative)
        for link in parse(page).links:
            url = urlsplit(urljoin(page_url, link))
            if (url.scheme, url.netloc) != (origin.scheme, origin.netloc):
                continue
            absolute = url._replace(fragment="", query="").geturl()
            if not url.path.startswith(origin.path):
                if absolute in optional:
                    warnings.add(absolute)
                    continue
                errors.append(f"{relative}: outside site mount: {link}")
                continue
            target = root / unquote(url.path[len(origin.path) :])
            if target.is_dir():
                target /= "index.html"
            if absolute in optional and not target.exists():
                warnings.add(absolute)
                continue
            if not target.resolve().is_relative_to(root) or not target.is_file():
                errors.append(f"{relative}: missing file: {link}")
            elif url.fragment and target.suffix == ".html":
                if unquote(url.fragment) not in parse(target.resolve()).ids:
                    errors.append(f"{relative}: missing fragment: {link}")
    if errors:
        raise ValueError(
            "Broken documentation links:\n" + "\n".join(sorted(set(errors)))
        )
    for warning in sorted(warnings):
        print(f"Optional catalog link not checked/available: {warning}")
    return sorted(warnings)
