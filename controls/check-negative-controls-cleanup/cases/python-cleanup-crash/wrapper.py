import errno
import sys
import tempfile
from pathlib import Path

case = Path(sys.argv[-1])
if not (case / "BAD").exists():
    print("TOY: clean")
    sys.exit(0)


class Crash(tempfile.TemporaryDirectory):
    def cleanup(self):
        super().cleanup()
        raise OSError(errno.ENOTEMPTY, "planted cleanup failure")


with Crash():
    print("TOY: finding", flush=True)
sys.exit(1)
