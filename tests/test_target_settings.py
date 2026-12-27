"""Per-target settings retain source variants and separate library settings."""

from collections import Counter
import json

from ninja_buildalyzer.ninja_parser import parse_ninja_file
from ninja_buildalyzer.report import BuildReport
from ninja_buildalyzer.site_generator import generate_docs_directory
from ninja_buildalyzer.target_settings import (
    TargetSettings,
    parameter_groups,
    render_target_settings,
)


def settings_fixture(root):
    def compiler(parameters, sources, language="cpp", generated=()):
        return {
            "language": language,
            "compiler": ["ccache", "c++"],
            "parameters": parameters,
            "sources": sources,
            "generated_sources": list(generated),
        }

    def target(name, kind, groups):
        return {
            "name": name,
            "type": kind,
            "filename": [str(root / name)],
            "defined_in": "src/meson.build",
            "target_sources": groups,
        }

    targets = [
        target(
            "module.so",
            "shared module",
            [
                compiler(
                    [
                        "-O3",
                        "-std=c++17",
                        "-D",
                        "LABEL=hello world",
                        "-I",
                        "/include path",
                        "-Wall",
                    ],
                    ["bindings.cpp"],
                ),
                compiler(["-O1", "-g"], [], generated=["generated.cpp"]),
                {
                    "linker": ["c++"],
                    "parameters": ["-shared", "libmath.a", "-Wl,--as-needed"],
                },
            ],
        ),
        target(
            "libmath.a",
            "static library",
            [compiler(["-O2", "-ffast-math"], ["math.cpp"])],
        ),
        target("unrelated.a", "static library", [compiler(["-O0"], ["unrelated.cpp"])]),
        target("generator", "executable", []),
        target(
            "generator-support.a",
            "static library",
            [compiler(["-Os"], ["generator.cpp"])],
        ),
    ]
    (root / "meson-info").mkdir()
    (root / "meson-info/intro-targets.json").write_text(json.dumps(targets))
    (root / "build.ninja").write_text("""
build module.so: link direct.o generated.o libmath.a || unrelated.a
build direct.o: cc bindings.cpp | generated.h
build generated.o: cc generated.cpp
build libmath.a: archive math.o
build math.o: cc math.cpp
build generated.h: generate generator
build generator: link generator-support.a
build generator-support.a: archive generator.o
build unrelated.a: archive unrelated.o
""")
    return parse_ninja_file(root / "build.ninja")


def test_source_variants_and_linker_parameters_are_preserved(tmp_path):
    build = settings_fixture(tmp_path)
    settings = TargetSettings(tmp_path, build).for_target("module.so")
    groups = settings["target"]["compile_groups"]
    assert len(groups) == 2
    assert groups[0]["parameters"][0] == "-O3"
    assert groups[1]["parameters"] == ["-O1", "-g"]
    assert groups[1]["generated_sources"] == ["generated.cpp"]
    assert settings["target"]["link_groups"][0]["parameters"] == [
        "-shared",
        "libmath.a",
        "-Wl,--as-needed",
    ]
    # Neither a build-order barrier nor the header generator's dependencies
    # should be presented as compilation settings of linked code.
    assert [t["outputs"] for t in settings["dependencies"]] == [["libmath.a"]]
    assert (
        "-ffast-math" in settings["dependencies"][0]["compile_groups"][0]["parameters"]
    )
    assert "-ffast-math" not in groups[0]["parameters"]


def test_parameter_categories_preserve_tokens_and_pair_values():
    args = [
        "-O2",
        "-O3",
        "-I",
        "some path",
        "-D",
        "NAME=value with spaces",
        "-Wall",
        "-std=c++17",
        "-Xclang",
        "-emit-llvm",
        "--unknown",
    ]
    grouped = parameter_groups(args)
    assert grouped["Include search paths"] == [["-I", "some path"]]
    assert grouped["Definitions"] == [["-D", "NAME=value with spaces"]]
    assert grouped["Code generation & ABI"] == [["-O2"], ["-O3"], ["-std=c++17"]]
    assert Counter(
        token
        for category in grouped.values()
        for option in category
        for token in option
    ) == Counter(args)


def test_unknown_missing_and_malformed_metadata(tmp_path):
    settings = TargetSettings(tmp_path).for_target("none.so")
    assert settings["target"] is None
    assert "No target compiler settings" in render_target_settings(settings)
    build = settings_fixture(tmp_path)
    assert TargetSettings(tmp_path, build).for_target("not-built.so")["target"] is None
    assert TargetSettings(tmp_path).for_target("module.so")["notes"]
    (tmp_path / "meson-info/intro-targets.json").write_text("{")
    assert TargetSettings(tmp_path, build).for_target("module.so")["target"] is None


def test_same_basename_does_not_match_an_unrelated_module(tmp_path):
    build = settings_fixture(tmp_path)
    assert (
        TargetSettings(tmp_path, build).for_target("other/module.so")["target"] is None
    )


def test_pages_export_settings_and_escape_flags(tmp_path):
    build = settings_fixture(tmp_path)
    path = tmp_path / "meson-info/intro-targets.json"
    targets = json.loads(path.read_text())
    targets[0]["target_sources"][0]["parameters"].append(
        "-DNAME=<script>alert(1)</script>|[link](javascript:bad)"
    )
    path.write_text(json.dumps(targets))
    report = BuildReport(
        build_dir=tmp_path,
        extension_modules=[
            {"name": "module", "path": "module.so", "cumulative_time": 1}
        ],
    )
    docs = generate_docs_directory(report, tmp_path / "report", ninja_build=build)
    text = (docs / "extensions/module.md").read_text()
    assert "-O3" in text and "-O1" in text and "-O2" in text
    assert "Sources and complete ordered parameters" in text
    assert "<script>" not in text
    assert "&#124;" in text
    assert text.index("Compiler and linker settings") < text.index("Dependency Graph")
    data = json.loads((docs / "extensions/module.settings.json").read_text())
    assert (
        data["target"]["compile_groups"][0]["parameters"]
        == targets[0]["target_sources"][0]["parameters"]
    )
