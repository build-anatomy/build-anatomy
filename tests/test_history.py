from datetime import datetime, timezone
from copy import deepcopy
import subprocess
import sys

import pytest

from build_anatomy.model import new_id
from build_anatomy.storage.archive import save
from tests.test_archive import fixture


def test_optional_import_does_not_load_arrow():
    code = (
        "import sys; import build_anatomy.history; assert 'pyarrow' not in sys.modules"
    )
    subprocess.run([sys.executable, "-c", code], check=True)


def test_projection_parity_nulls_attempts_and_conflicts(tmp_path):
    pa = pytest.importorskip("pyarrow")
    import pyarrow.parquet as pq
    from build_anatomy.history import export, schemas

    run = fixture(tmp_path / "build").run
    run.measured_at = "2026-12-01T10:00:00+00:00"
    original = save(run, tmp_path / "one")
    again = save(run, tmp_path / "reimport")
    reanalyzed = deepcopy(run)
    reanalyzed.artifacts[0].extensions["bloaty.sections/1"] = dict(
        producer="synthetic", data={"sections": []}
    )
    updated = save(reanalyzed, tmp_path / "reanalysis")
    second = deepcopy(run)
    second.id = new_id()
    second.status = "failed"
    second.configuration.jobs = 8
    second.configuration.verified["optimization"] = "0"
    other = save(second, tmp_path / "two")
    result = export([original, again, updated, other], tmp_path / "history")
    assert result["runs"] == 2
    rows = pq.read_table(tmp_path / "history/runs.parquet").to_pylist()
    assert rows[0]["measured_at"] == datetime(2026, 12, 1, 10, tzinfo=timezone.utc)
    assert rows[0]["compiler_cpu_ns"] is None
    assert rows[0]["elapsed_ns"] == 70_000_000
    assert rows[0]["configuration_key"] != rows[1]["configuration_key"]
    assert rows[1]["status"] == "failed"
    for name, schema in schemas().items():
        assert schema.metadata[b"projection_version"] == b"1"
        for field in schema:
            if field.name.endswith(("_bytes", "_ns")):
                assert field.type == pa.int64()
    files = pq.read_table(
        tmp_path / "history/artifacts.parquet", columns=["stage", "file_bytes"]
    ).to_pylist()
    assert sum(f["file_bytes"] for f in files if f["stage"] == "wheel-member") == 8 * 2
    # Same ID, different observations: do not treat it as another attempt or
    # quietly overwrite the first run. Derived analysis is absent from identity.
    conflict = deepcopy(run)
    conflict.status = "failed"
    changed = save(conflict, tmp_path / "conflict")
    with pytest.raises(ValueError, match="Conflicting"):
        export([original, changed], tmp_path / "bad")
    assert not (tmp_path / "bad").exists()
