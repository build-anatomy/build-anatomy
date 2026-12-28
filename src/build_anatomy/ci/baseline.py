"""Reuse a published development build without starting another wheel build."""

from __future__ import annotations

from datetime import datetime, timedelta
import json
from urllib.parse import urlparse
from urllib.request import urlopen

from .github import repository_name, sha
from .packages import REPOSITORIES

MAX_AGE_DAYS = 7


def published_baseline(
    repository: str, architecture: str, site_url: str, *, now: datetime
) -> dict:
    """Fetch and validate a snapshot; callers store it with the PR measurements.

    Freshness is measured at PR build start, not at each subsequent deployment.
    The published dev URL can move later without changing this comparison.
    Toolchains may differ, so the renderer must identify this as an approximate
    comparison and show the recorded build environments.
    """
    package = next(
        (
            name
            for name, repo in REPOSITORIES.items()
            if repo.lower() == repository.lower()
        ),
        None,
    )
    if package is None:
        raise ValueError(
            f"No published development report is configured for {repository}"
        )
    if urlparse(site_url).scheme != "https" or not urlparse(site_url).netloc:
        raise ValueError("A published HTTPS report site is required")
    report_url = f"{site_url.rstrip('/')}/{package}/dev/"
    from ..comparison_payload import FILES, join_documents

    payloads = []
    for name in FILES:
        with urlopen(report_url + name, timeout=30) as response:
            payloads.append(json.load(response))
    document = join_documents(*payloads)
    metadata, metrics = document["metadata"], document["metrics"]
    if (
        document.get("schema_version") != 1
        or metadata.get("kind") != "package"
        or metadata.get("channel") != "dev"
        or metadata.get("status") != "success"
        or metadata.get("repository", "").lower() != repository.lower()
        or metadata.get("package") != package
    ):
        raise ValueError(
            "Published measurements are not a successful development build of this repository"
        )
    environment = metadata["environment"]
    if environment.get("architecture") != architecture:
        raise ValueError(f"Published development build is not for {architecture}")
    if (
        environment.get("system") != "Linux"
        or metadata.get("flags", {}).get("optimization") != "3"
        or metadata.get("flags", {}).get("debug") is not False
    ):
        raise ValueError(
            "Published development build is not a Linux release build (-O3, no debug)"
        )
    resolved = datetime.fromisoformat(metadata["resolved_at"])
    if resolved.tzinfo is None or not timedelta(0) <= now - resolved <= timedelta(
        days=MAX_AGE_DAYS
    ):
        raise ValueError(
            f"Published development build must precede this run by at most {MAX_AGE_DAYS} days"
        )
    source = metadata["source"]
    revision = sha(source["sha"])
    if source.get("kind") != "git" or not source.get("branch"):
        raise ValueError("Published development build has no branch provenance")
    if not isinstance(metrics.get("targets"), list) or not metrics["targets"]:
        raise ValueError("Published development build has no target measurements")
    return {
        "sha": revision,
        "status": "success",
        "metrics": metrics,
        "dependencies": metadata.get("dependencies"),
        "metadata": metadata,
        "origin": {
            "kind": "published-dev",
            "branch": source["branch"],
            "resolved_at": metadata["resolved_at"],
            "report_url": report_url + "index.html",
            "summary_url": report_url + "summary.json",
            "details_url": report_url + "comparison-details.json",
        },
    }


def default_site_url(workflow_repository: str | None) -> str:
    if not workflow_repository:
        return ""
    owner, name = repository_name(workflow_repository).split("/")
    path = "" if name.lower() == f"{owner.lower()}.github.io" else f"{name}/"
    return f"https://{owner}.github.io/{path}"
