"""Small GitHub API client shared by the trusted workflow controllers."""

from __future__ import annotations

import json
import os
import re
from urllib.error import HTTPError
from urllib.request import HTTPRedirectHandler, Request, build_opener, urlopen


def repository_name(value: str) -> str:
    value = {"scipy": "scipy/scipy", "numpy": "numpy/numpy"}.get(value, value)
    if not re.fullmatch(
        r"[A-Za-z0-9][A-Za-z0-9_.-]*/[A-Za-z0-9][A-Za-z0-9_.-]*", value
    ):
        raise ValueError("Repository must be scipy, numpy, or owner/repository")
    return value


def sha(value: str) -> str:
    if not re.fullmatch(r"[0-9a-f]{40}", value):
        raise ValueError("Expected a full Git commit SHA")
    return value


class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


class GitHub:
    def __init__(self, repository: str):
        self.repository = repository_name(repository)
        self.token = os.environ.get("GH_TOKEN") or os.environ.get("GITHUB_TOKEN")

    def request(self, path: str) -> Request:
        if not path.startswith("/") or path.startswith("//"):
            raise ValueError("Expected an API-relative path")
        headers = {
            "Accept": "application/vnd.github+json",
            "X-GitHub-Api-Version": "2022-11-28",
        }
        if self.token:
            headers["Authorization"] = f"Bearer {self.token}"
        return Request("https://api.github.com" + path, headers=headers)

    def get(self, path: str):
        with urlopen(self.request(path), timeout=60) as response:
            return json.load(response)

    def repo_get(self, path: str):
        # GitHub's repository endpoint returns 404 with a trailing slash.
        # Subresources need the separator; the repository root does not.
        suffix = f"/{path}" if path else ""
        return self.get(f"/repos/{self.repository}{suffix}")

    def pages(self, path: str, key: str, max_pages: int = 10):
        for page in range(1, max_pages + 1):
            separator = "&" if "?" in path else "?"
            values = self.repo_get(f"{path}{separator}per_page=100&page={page}")[key]
            yield from values
            if len(values) < 100:
                break

    def download_artifact(self, artifact_id: int, destination) -> None:
        # The API redirects to a signed storage URL. Never forward the GitHub
        # token to that host (urllib otherwise retains Authorization on redirects).
        request = self.request(
            f"/repos/{self.repository}/actions/artifacts/{int(artifact_id)}/zip"
        )
        try:
            response = build_opener(NoRedirect).open(request, timeout=60)
        except HTTPError as exc:
            if exc.code != 302:
                raise
            location = exc.headers["Location"]
            if not location.startswith("https://"):
                raise ValueError("Artifact download must use HTTPS") from exc
            response = urlopen(location, timeout=120)
        with response, open(destination, "wb") as stream:
            import shutil

            shutil.copyfileobj(response, stream)
