"""Named-section categories preserve accounting without guessing unknown flags."""

from build_anatomy.analyzers.composition import category, composition


def test_composition_partitions_both_domains():
    sections = [
        (".text.foo", 100, 100, "code"),
        (".plt", 10, 10, "code"),
        (".rodata.str1.1", 20, 20, "constants"),
        (".data.rel.ro", 5, 5, "constants"),
        (".data", 10, 10, "data"),
        (".bss", 0, 1000, "data"),
        (".zdebug_info", 100, 0, "debug"),
        (".debug_line", 40, 0, "debug"),
        (".textual", 1, 0, "other"),
        (".eh_frame", 30, 30, "other"),
        ("[ELF Headers]", 10, 0, "other"),
    ]
    for name, _, _, expected in sections:
        assert category(name) == expected
    rows = [
        dict(label=name, file_bytes=file, vm_bytes=vm) for name, file, vm, _ in sections
    ]
    result = {r["key"]: r for r in composition(rows)}
    assert sum(r["file_bytes"] for r in result.values()) == sum(
        r["file_bytes"] for r in rows
    )
    assert sum(r["vm_bytes"] for r in result.values()) == sum(
        r["vm_bytes"] for r in rows
    )
    assert result["debug"]["file_bytes"] == 140 and result["debug"]["vm_bytes"] == 0
    assert result["data"]["vm_bytes"] == 1010
