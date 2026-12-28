"""Write reproducible example files; Ninja records the actual command timings."""
from pathlib import Path
import sys

output, *inputs = sys.argv[1:]
Path(output).write_text(
    "".join(Path(name).read_text() for name in inputs) if inputs else output + "\n"
)
