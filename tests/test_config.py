"""General TOML configuration has predictable discovery and section validation."""

import pytest
from click.testing import CliRunner

from build_anatomy.cli import main
from build_anatomy.config import DEFAULT_CONFIG, load_config
from tests.test_header_components import data_with_components


def test_default_optional_and_only_current_directory(tmp_path, monkeypatch):
    (tmp_path / DEFAULT_CONFIG).write_text("[headers]\nmin_headers = 7\n")
    child = tmp_path / "child"
    child.mkdir()
    monkeypatch.chdir(child)
    assert load_config() == {}  # No implicit parent-project configuration.
    monkeypatch.chdir(tmp_path)
    assert load_config() == {"headers": {"min_headers": 7}}


def test_explicit_config_replaces_default(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    (tmp_path / DEFAULT_CONFIG).write_text("[headers]\nmin_headers = 7\n")
    explicit = tmp_path / "custom.toml"
    explicit.write_text("")
    assert load_config(explicit) == {}  # No merge with the implicit default.
    with pytest.raises(FileNotFoundError):
        load_config(tmp_path / "missing.toml")


@pytest.mark.parametrize(
    "content, message",
    [
        ("[unrecognized]\nvalue = 1", "Unknown configuration sections"),
        ("headers = 7", "[headers] must be a TOML table"),
        ("[headers]\nmin_headers = 0", "[headers]: min_headers"),
        ("[headers]\nspeling = 1", "[headers]: Header grouping accepts only"),
        ("[headers", ""),
    ],
)
def test_config_errors(tmp_path, content, message):
    path = tmp_path / DEFAULT_CONFIG
    path.write_text(content)
    with pytest.raises(ValueError) as error:
        load_config(path)
    assert message in str(error.value)


def test_report_uses_default_config(tmp_path, monkeypatch):
    data = data_with_components(tmp_path / "build")
    (tmp_path / DEFAULT_CONFIG).write_text(
        '[[headers.groups]]\nname = "Custom component"\npatterns = ["*"]\n'
    )
    monkeypatch.chdir(tmp_path)
    from build_anatomy.analysis import BuildAnalysis

    report = BuildAnalysis(header_exposure=data)
    monkeypatch.setattr(
        "build_anatomy.analysis.analyze_observations", lambda **kwargs: report
    )
    captured = []

    def generate(report, output, **kwargs):
        captured.extend(report.header_exposure["components"])
        return output / "site"

    monkeypatch.setattr("build_anatomy.site_generator.generate_site", generate)
    result = CliRunner().invoke(main, ["report", str(tmp_path / "build"), "--no-graph"])
    assert result.exit_code == 0, result.output
    assert [c["name"] for c in captured] == ["Custom component"]


def test_invalid_default_fails_clearly(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    (tmp_path / DEFAULT_CONFIG).write_text("[headers]\nmin_headers = false")
    result = CliRunner().invoke(main, ["report", str(tmp_path)])
    assert result.exit_code == 1
    assert "Cannot load configuration: [headers]" in result.output
