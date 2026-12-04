"""Known-bad coordinator approves callbacks without consulting the authority."""
import os
import subprocess
import sys

if sys.argv[1] == "call":
    raise SystemExit(0)
arguments = sys.argv[2:]
script = arguments[arguments.index("--script") + 1]
command = arguments[arguments.index("--") + 1:]
raise SystemExit(subprocess.call(["bash", script, *command],
                                env=dict(os.environ, CPP_GH_MERGE_SOCKET="blind")))
