"""Conservative, data-only grouping of conventional ELF section names.

Bloaty's section export does not include ELF flags. These are named-section
categories, not inferred permissions; unfamiliar names stay in Other rather
than being guessed to be executable or read-only.
"""

CATEGORIES = (
    ("code", "Code"),
    ("constants", "Constants"),
    ("data", "Writable data"),
    ("debug", "Debug information"),
    ("other", "Other"),
)


def category(name: str) -> str:
    if (
        name.startswith((".debug_", ".zdebug_", ".gnu.debug", ".gnu_debug", ".stab"))
        or name == ".gdb_index"
    ):
        return "debug"
    # Match exact names and dotted suffixes, not unrelated prefix lookalikes.
    for key, names in (
        ("code", (".text", ".init", ".fini", ".plt", ".iplt")),
        ("constants", (".rodata", ".srodata", ".data.rel.ro")),
        ("data", (".data", ".sdata", ".bss", ".sbss", ".tdata", ".tbss")),
    ):
        if any(name == prefix or name.startswith(prefix + ".") for prefix in names):
            return key
    return "other"


def composition(rows: list[dict]) -> list[dict]:
    result = {
        key: dict(key=key, label=label, file_bytes=0, vm_bytes=0)
        for key, label in CATEGORIES
    }
    for row in rows:
        bucket = result[category(row["label"])]
        for metric in ("file_bytes", "vm_bytes"):
            bucket[metric] += row[metric]
    return list(result.values())
