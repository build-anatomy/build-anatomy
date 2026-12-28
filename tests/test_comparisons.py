from copy import deepcopy

from build_anatomy.model import (
    BuildRun,
    Source,
    Machine,
    Environment,
    Configuration,
    Action,
    ResourceObservation,
)
from build_anatomy.model.artifacts import Target, Artifact
from build_anatomy.comparisons import (
    eligibility,
    match_records,
    target_key,
    action_key,
    artifact_key,
)


def run():
    return BuildRun(
        status="success",
        source=Source(repository="example/project", revision="a" * 40),
        environment=Environment(
            build=Machine(os="Linux", architecture="aarch64", cpu_model=["CPU"]),
            output=Machine(os="Linux", architecture="aarch64"),
            toolchains={"c": "gcc 15"},
        ),
        configuration=Configuration(
            profile="meson",
            requested={"buildtype": "release"},
            verified={"optimization": "3"},
            jobs=4,
            cache="disabled",
        ),
        actions=[Action("one", duration_ns=100, resource_ids=["resource"])],
        resources=[
            ResourceObservation(
                "resource",
                action_id="one",
                association="accepted",
                compiler_cpu_ns=200,
                peak_process_rss_bytes=1000,
            )
        ],
    )


def test_intended_axis_and_cpu_sensitivity():
    base, head = run(), run()
    head.source.revision = "b" * 40
    assert eligibility(base, head).eligible
    head.environment.toolchains["c"] = "gcc 16"
    assert not eligibility(base, head).eligible
    head.source.revision = base.source.revision
    assert eligibility(base, head, "toolchain").eligible
    head = deepcopy(base)
    head.environment.build.cpu_model = ["different CPU"]
    assert not eligibility(base, head).eligible
    size = eligibility(base, head, "binary-size")
    assert size.eligible and size.metrics["binary_size"] and not size.metrics["timing"]
    head = deepcopy(base)
    head.configuration.verified["optimization"] = "2"
    assert not eligibility(base, head).eligible
    assert eligibility(base, head, "configuration").eligible


def test_unknowns_partial_capture_and_runner_identity():
    base, head = run(), run()
    base.configuration.jobs = head.configuration.jobs = None
    assert not eligibility(base, head).eligible
    base, head = run(), run()
    head.environment.analyzer.cpu_model = ["different reporting machine"]
    assert eligibility(base, head).eligible
    head.resources = []
    comparison = eligibility(base, head)
    assert comparison.eligible and comparison.metrics["timing"]
    assert not comparison.metrics["compiler_cpu"]
    head = deepcopy(base)
    head.resources[0].method = "different-method/1"
    assert not eligibility(base, head).metrics["process_rss"]


def test_target_variants_and_ambiguous_joins():
    one = Target("one", "kernel", "static library", ["sse/kernel.a"], subproject="ducc")
    two = Target("two", "kernel", "static library", ["avx/kernel.a"], subproject="ducc")

    def key(t):
        return target_key(t, "scipy")

    assert len(match_records([one, two], [one, two], key).matched) == 2
    duplicate = deepcopy(one)
    duplicate.id = "another"
    matches = match_records([one, duplicate], [one], key)
    assert (
        not matches.matched
        and matches.ambiguous[0]["reason"] == "duplicate-matching-key"
    )
    assert match_records([one], [two], key).unmatched
    a, b = (
        Artifact("a", "pkg/mod.cpython-313-linux.so", stage="wheel-member"),
        Artifact("b", "pkg/mod.cpython-314-linux.so", stage="wheel-member"),
    )
    assert artifact_key(a) != artifact_key(b)
    assert artifact_key(a, normalize_python_abi=True) == artifact_key(
        b, normalize_python_abi=True
    )


def test_cargo_like_host_and_target_variants_are_distinct():
    host = Action(
        "host",
        inputs=["build.rs"],
        language="rust",
        tool="rustc",
        variant="host:x86_64",
    )
    target = Action(
        "target",
        inputs=["build.rs"],
        language="rust",
        tool="rustc",
        variant="target:aarch64",
        outputs=["lib.rlib", "lib.rmeta"],
    )
    assert not match_records([host], [target], action_key).matched


def test_unknown_compile_variants_are_not_equal():
    matches = match_records(
        [Action("one", inputs=["a.c"])], [Action("one", inputs=["a.c"])], action_key
    )
    assert not matches.matched
    assert {r["reason"] for r in matches.unmatched} == {"unknown-matching-key"}


def test_different_projects_do_not_share_target_identity():
    from build_anatomy.comparisons import compare_runs

    base, head = run(), run()
    head.source.repository = "another/project"
    base.targets = [Target("lib", "lib", "static library", ["lib.a"])]
    head.targets = deepcopy(base.targets)
    result = compare_runs(base, head)
    assert not result["targets"].matched
    assert len(result["targets"].unmatched) == 2
