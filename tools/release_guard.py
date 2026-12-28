"""Reject incorrect release identity, tags and commits before building artifacts."""

from __future__ import annotations

import os
from pathlib import Path
import subprocess
import tomllib

from packaging.version import Version


REPOSITORY = "build-anatomy/build-anatomy"


def validate_tag(repository: str, ref: str, version: str) -> None:
    if repository != REPOSITORY:
        raise ValueError(f"Releases must originate in {REPOSITORY}")
    parsed = Version(version)
    if str(parsed) != version or parsed.local is not None:
        raise ValueError(
            "Project version must be canonical PEP 440 without a local suffix"
        )
    if ref != f"refs/tags/v{version}":
        raise ValueError(
            f"Expected entire release ref refs/tags/v{version}, got {ref!r}"
        )


def validate_history(root: Path, ref: str, default_branch: str) -> None:
    # Structured arguments avoid shell expansion. Check the branch name before
    # constructing a revision, and use full refs so names cannot be ambiguous.
    subprocess.run(
        ["git", "check-ref-format", f"refs/heads/{default_branch}"],
        cwd=root,
        check=True,
    )

    def revision(name: str) -> str:
        return subprocess.check_output(
            ["git", "rev-parse", "--verify", name], cwd=root, text=True
        ).strip()

    head = revision("HEAD^{commit}")
    if revision(ref + "^{commit}") != head:
        raise ValueError("Checkout does not match the release tag")
    default = revision(f"refs/remotes/origin/{default_branch}^{{commit}}")
    subprocess.run(
        ["git", "merge-base", "--is-ancestor", head, default], cwd=root, check=True
    )


def main() -> None:
    root = Path(__file__).resolve().parents[1]
    project = tomllib.loads((root / "pyproject.toml").read_text())["project"]
    validate_tag(
        os.environ["RELEASE_REPOSITORY"], os.environ["RELEASE_REF"], project["version"]
    )
    validate_history(root, os.environ["RELEASE_REF"], os.environ["DEFAULT_BRANCH"])
    print(f"Verified release v{project['version']} from the default branch history")


if __name__ == "__main__":
    main()
