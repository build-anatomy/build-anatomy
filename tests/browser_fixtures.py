"""Small report fixtures shared by interaction and accessibility tests."""

from functools import partial
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from threading import Thread

import pytest

from build_anatomy.report import BuildReport
from build_anatomy.site_generator import generate_site


@pytest.fixture(scope="module")
def report_data() -> BuildReport:
    return BuildReport(
        title="Sortable report test",
        trace_events=[
            dict(
                name="pkg/slow.o", ph="X", ts=0, dur=100_000_000, pid=0, tid=0, args={}
            ),
            dict(name="pkg/fast.o", ph="X", ts=0, dur=2_000_000, pid=0, tid=1, args={}),
        ],
        total_build_time=111.0,
        total_targets=4,
        slowest_targets=[
            {
                "name": "slow.o",
                "duration": 100,
                "cpu_s": 0,
                "peak_process_rss_bytes": 10 * 2**20,
            },
            {
                "name": "medium.o",
                "duration": 10,
                "cpu_s": 100,
                "peak_process_rss_bytes": 2 * 2**20,
            },
            {
                "name": "fast.o",
                "duration": 2,
                "cpu_s": 10,
                "peak_process_rss_bytes": 100 * 2**20,
            },
            {"name": "missing.o", "duration": 1},
        ],
        resource_summary={"recorded": 3, "matched": 3, "failed": 0, "unmatched": 0},
        extension_modules=[
            {
                "name": "probe.slow",
                "path": "slow.so",
                "cumulative_time": 100,
                "file_size_mb": 2,
            },
            {
                "name": "probe.medium",
                "path": "medium.so",
                "cumulative_time": 10,
                "file_size_mb": 100,
            },
            {
                "name": "probe.fast",
                "path": "fast.so",
                "cumulative_time": 2,
                "file_size_mb": 10,
            },
            {
                "name": "probe.missing",
                "path": "missing.so",
                "cumulative_time": 1,
                "file_size_mb": None,
            },
        ],
    )


@pytest.fixture(scope="module")
def report_site(report_data, tmp_path_factory: pytest.TempPathFactory) -> Path:
    return generate_site(report_data, tmp_path_factory.mktemp("sortable-report"))


@pytest.fixture(scope="module")
def report_url(report_data, tmp_path_factory: pytest.TempPathFactory):
    class QuietHandler(SimpleHTTPRequestHandler):
        def log_message(self, format: str, *args) -> None:
            pass

    root = tmp_path_factory.mktemp("hosted-report")
    server = ThreadingHTTPServer(
        ("127.0.0.1", 0), partial(QuietHandler, directory=root / "site")
    )
    report_data.site_url = f"http://127.0.0.1:{server.server_port}/"
    generate_site(report_data, root)
    thread = Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        yield f"http://127.0.0.1:{server.server_port}"
    finally:
        server.shutdown()
        server.server_close()
        thread.join()
