"""Summarize paired catalog attempts without changing their exit status."""

from __future__ import annotations

import argparse
import json
import os
from pathlib import Path


def summarize(outputs: list[Path], completed: str) -> str:
    lines = [
        "### Catalog attempts",
        "",
        "Snapshot | Result | Stage elapsed seconds",
        "--- | --- | ---",
    ]
    for output in outputs:
        channel = output.name.rsplit("-", 1)[-1]
        success = f"{channel}=success\n" in completed
        timings = {}
        for path in (
            output / "metadata.json",
            output / "stage-timings.json",
            output / "run/stage-timings.json",
        ):
            if path.exists():
                try:
                    data = json.loads(path.read_text())
                    timings.update(
                        data.get("timings_s", {})
                        if path.name == "metadata.json"
                        else data
                    )
                except (ValueError, TypeError):
                    pass  # An interrupted build may leave a truncated diagnostic.
        values = (
            ", ".join(
                f"{key}: {value:.1f}"
                for key, value in timings.items()
                if isinstance(value, (int, float))
            )
            or "unavailable"
        )
        result = (
            "report generated" if success else "failed; retained report may be reused"
        )
        lines.append(f"{channel} | {result} | {values}")
    return "\n".join(lines) + "\n"


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("outputs", type=Path, nargs="+")
    args = parser.parse_args()
    path = Path(os.environ["GITHUB_OUTPUT"])
    text = summarize(args.outputs, path.read_text() if path.exists() else "")
    print(text)
    if summary := os.environ.get("GITHUB_STEP_SUMMARY"):
        with Path(summary).open("a") as stream:
            stream.write(text)


if __name__ == "__main__":
    main()
