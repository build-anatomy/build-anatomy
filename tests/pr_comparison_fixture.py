"""Illustrative FFT changes; these numbers are not a fresh upstream measurement."""

from copy import deepcopy


def comparison_fixture():
    module = "scipy/fft/_duccfft/pyduccfft.cpython-313-x86_64-linux-gnu.so"
    commands = [
        dict(outputs=["fft.o"], dependencies=[], rule="cc"),
        dict(outputs=[module], dependencies=[0], rule="link"),
    ]
    commands += [
        dict(outputs=[f"unrelated-{i}.o"], dependencies=[], rule="cc") for i in range(8)
    ]
    index = dict(
        schema_version=1,
        source_root_known=True,
        commands=commands,
        source_inputs={"subprojects/duccfft/fft.h": [0]},
        definitions={},
        notes=[],
        coverage={},
        status="complete",
    )
    metadata = dict(
        repository="scipy/scipy",
        pr=26979,
        title="Update ducc0 FFT implementation",
        architecture="x86_64",
        image="offline-fixture",
        illustrative=True,
        pr_url="https://github.com/scipy/scipy/pull/26979",
        comparison_mode="target-tip-merge",
        target_ref="main",
        baseline_sha="b" * 40,
        base_tip_sha="b" * 40,
        head_sha="a" * 40,
        tested_merge_sha="c" * 40,
        diff_base_sha="b" * 40,
        diff_head_sha="c" * 40,
        changed_files=[
            dict(status="M", old_path=p, new_path=p)
            for p in (
                "meson.build",
                "subprojects/meson.build",
                "subprojects/duccfft/fft.h",
            )
        ],
    )
    base = dict(
        status="success",
        sha="b" * 40,
        wheel_repaired=True,
        metrics=dict(
            duration=600,
            cpu_s=2000,
            peak_process_rss_bytes=1556 * 1024**2,
            wheel_size_bytes=40000000,
            impact_index=index,
            extensions=[
                dict(
                    name="scipy.fft._duccfft.pyduccfft",
                    path=module,
                    cumulative_time=114,
                    file_size_mb=2.258,
                )
            ],
            native_targets=[
                dict(
                    name="pyduccfft",
                    outputs=[module],
                    inclusive=dict(
                        peak_process_rss_bytes=1556 * 1024**2,
                        rss_measured=2,
                        cpu_s=114,
                        cpu_measured=2,
                        commands=2,
                    ),
                )
            ],
            targets=[
                dict(
                    name="fft.o",
                    outputs=["fft.o"],
                    duration=110,
                    cpu_s=110,
                    peak_process_rss_bytes=1556 * 1024**2,
                ),
                dict(name=module, outputs=[module], duration=4, cpu_s=4),
            ]
            + [
                dict(
                    name=f"unrelated-{i}.o",
                    outputs=[f"unrelated-{i}.o"],
                    duration=10,
                    cpu_s=10,
                )
                for i in range(8)
            ],
        ),
    )
    head = deepcopy(base)
    head["sha"] = "c" * 40
    head["metrics"].update(duration=645, cpu_s=2084, wheel_size_bytes=40800000)
    head["metrics"]["extensions"][0].update(cumulative_time=196.1, file_size_mb=3.658)
    head["metrics"]["targets"][0].update(duration=192.1, cpu_s=192.1)
    # Illustrative memory values exercise a substantial compiler-memory change.
    head["metrics"]["peak_process_rss_bytes"] = 2800 * 1024**2
    head["metrics"]["targets"][0]["peak_process_rss_bytes"] = 2800 * 1024**2
    head["metrics"]["native_targets"][0]["inclusive"]["peak_process_rss_bytes"] = (
        2800 * 1024**2
    )
    head["metrics"]["native_targets"][0]["inclusive"]["cpu_s"] = 196.1
    head["metrics"]["targets"][3].update(duration=20, cpu_s=20)
    return metadata, dict(base=base, head=head)
