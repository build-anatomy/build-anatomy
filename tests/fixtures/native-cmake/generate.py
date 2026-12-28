from pathlib import Path
import sys
root = Path(sys.argv[1])
(root / 'generated.h').write_text('#define ANSWER 42\n')
(root / 'generated.stamp').write_text('generated\n')
