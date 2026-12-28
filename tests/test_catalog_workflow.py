"""Run the actual paired-build workflow scripts with offline compiler stand-ins."""

import json
import os
from pathlib import Path
import shutil
import subprocess
import sys

import pytest
import yaml


@pytest.mark.skipif(shutil.which("bash") is None, reason="Workflow uses Bash")
@pytest.mark.parametrize("job", ["build-report", "native-report"])
@pytest.mark.parametrize(
    "failure", ["", "release:build", "dev:build", "release:resolve", "release:report"]
)
def test_paired_builds_preserve_successful_channel(tmp_path, job, failure):
    workflow = yaml.safe_load(Path(".github/workflows/build-reports.yml").read_text())
    steps = workflow["jobs"][job]["steps"]
    script = next(step["run"] for step in steps if step.get("id") == "snapshots")
    native = job == "native-report"
    if native and failure.endswith((":resolve", ":report")):
        pytest.skip("Native driver combines resolve, build and report")

    # Exercise shell failure handling, channel isolation and cleanup without
    # compiling external projects or relying on GitHub Actions services.
    launcher = tmp_path / "pixi"
    launcher.write_text(
        f"#!{sys.executable}\n"
        "import json, os, sys\n"
        "from pathlib import Path\n"
        "args = sys.argv[1:]\n"
        "if 'tools/catalog_summary.py' in args: sys.exit(0)\n"
        "native = 'build_anatomy.ci.native' in args\n"
        "phase = 'build' if native else args[args.index('build_anatomy.ci.packages') + 1]\n"
        "output = Path(args[args.index('--output') + 1] if native or phase == 'resolve' else args[args.index(phase) + 1])\n"
        "channel = output.name.rsplit('-', 1)[1]\n"
        "with open(os.environ['CALLS'], 'a') as log:\n"
        "    log.write(json.dumps([channel, phase, str(output), args]) + '\\n')\n"
        "output.mkdir(exist_ok=True)\n"
        "if phase == 'build':\n"
        "    (output / 'build').mkdir()\n"
        "    (output / 'build/object.o').write_bytes(b'object')\n"
        "if os.environ['FAILURE'] == channel + ':' + phase:\n"
        "    sys.exit(1)\n"
        "if native or phase == 'report':\n"
        "    (output / 'evidence.json').write_text('{}')\n"
    )
    launcher.chmod(0o755)
    outputs = tmp_path / "step-outputs"
    calls = tmp_path / "calls.jsonl"
    result = subprocess.run(
        ["bash", "--noprofile", "--norc", "-eo", "pipefail", "-c", script],
        cwd=tmp_path,
        env={
            **os.environ,
            "PATH": str(tmp_path) + os.pathsep + os.environ["PATH"],
            "RUNNER_TEMP": str(tmp_path),
            "GITHUB_OUTPUT": str(outputs),
            "CALLS": str(calls),
            "FAILURE": failure,
            "PACKAGE": "example",
            "PROJECT": "example",
            "WHEEL_ENVIRONMENT": "build-deps",
            "REPORT_SITE_ROOT": "https://example.test/example",
        },
        capture_output=True,
        text=True,
    )
    assert result.returncode == bool(failure), result.stderr
    records = [json.loads(line) for line in calls.read_text().splitlines()]
    assert [r[0] for r in records] == sorted((r[0] for r in records), reverse=True)
    assert {r[0] for r in records} == {"release", "dev"}
    assert len({r[2] for r in records}) == 2
    for channel in ("release", "dev"):
        success = not failure.startswith(channel + ":")
        assert (f"{channel}=success\n" in outputs.read_text()) == success
        directory = tmp_path / f"{'native' if native else 'package'}-{channel}"
        assert (directory / "evidence.json").exists() == success
        if success:
            assert not (directory / "build").exists()
        report_calls = [
            r for r in records if r[0] == channel and (native or r[1] == "report")
        ]
        for call in report_calls:
            assert f"https://example.test/example/{channel}/" in call[3]

        # A failed sibling cannot suppress uploads of a successful report.
        upload = next(
            step
            for step in steps
            if step.get("with", {}).get("name", "").endswith(f"-{channel}-report")
        )
        assert (
            upload["if"]
            == f"${{{{ !cancelled() && steps.snapshots.outputs.{channel} == 'success' }}}}"
        )
    evidence = [
        step
        for step in steps
        if step.get("with", {}).get("name", "").endswith(("-resources", "-data"))
    ]
    assert len(evidence) == 2
    assert all(step["if"] == "always()" for step in evidence)
    assert all(step["with"]["include-hidden-files"] for step in evidence)
