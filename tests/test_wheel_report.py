"""HTML is self-contained and cannot interpret archive names as markup."""

from html.parser import HTMLParser
import json

from click.testing import CliRunner

from build_anatomy.cli import main
from build_anatomy.wheel_report import render_wheel_report
from build_anatomy.wheel_snapshot import load_wheel
from tests.test_wheel_standalone import make_wheel


class ReportParser(HTMLParser):
    def __init__(self, html):
        super().__init__()
        self.remote = []
        self.scripts = []
        self.payload = ""
        self.in_payload = False
        self.feed(html)

    def handle_starttag(self, tag, attrs):
        attrs = dict(attrs)
        if tag in {"script", "link", "img", "iframe"} and (
            "src" in attrs or "href" in attrs
        ):
            self.remote.append(attrs)
        if tag == "script":
            self.scripts.append(attrs)
            self.in_payload = attrs.get("id") == "wheel-data"

    def handle_endtag(self, tag):
        if tag == "script":
            self.in_payload = False

    def handle_data(self, data):
        if self.in_payload:
            self.payload += data


def test_hostile_names_are_only_data(tmp_path):
    path = "pkg/</script><img src=x onerror=alert(1)>.py"
    wheel = load_wheel(make_wheel(tmp_path / "pkg-1-py3-none-any.whl", {path: b"x"}))
    parser = ReportParser(render_wheel_report(wheel))
    assert not parser.remote
    assert len(parser.scripts) == 2
    assert json.loads(parser.payload)["files"][0]["path"] == path


def test_simultaneous_outputs_and_conflicts(tmp_path):
    wheel = make_wheel(tmp_path / "pkg-1-py3-none-any.whl")
    runner = CliRunner()
    for command in (["inspect", str(wheel)], ["compare", str(wheel), str(wheel)]):
        html = tmp_path / (command[0] + ".html")
        result = runner.invoke(
            main, ["wheel", *command, "--json", "-", "--html", str(html)]
        )
        assert result.exit_code == 0, result.output
        assert json.loads(result.stdout)["schema_version"] == 1
        assert not ReportParser(html.read_text()).remote
        collision = tmp_path / "collision"
        result = runner.invoke(
            main,
            ["wheel", *command, "--json", str(collision), "--html", str(collision)],
        )
        assert result.exit_code != 0 and "different" in result.output
        assert not collision.exists()
        result = runner.invoke(main, ["wheel", *command, "--html", str(wheel)])
        assert result.exit_code != 0 and "overwrite an input" in result.output
