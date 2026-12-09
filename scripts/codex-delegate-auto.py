#!/usr/bin/python3 -I
"""Fixed synthetic Codex auto entry."""
from pathlib import Path
from runpy import run_path

ENTRY = "codex-delegate-auto.py"
RUN_OPTION = "--run"


if __name__ == "__main__":
    launcher = run_path(str(Path(__file__).resolve().with_name("delegated-launch.py")))
    raise SystemExit(launcher["dispatch_entry"](ENTRY, run_option=RUN_OPTION))
