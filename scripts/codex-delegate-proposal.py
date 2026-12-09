#!/usr/bin/python3 -I
"""Read a synthetic implementation proposal from its trusted issuer."""
from pathlib import Path
from runpy import run_path

ENTRY = "codex-delegate-proposal.py"
RUN_OPTION = "--run"


if __name__ == "__main__":
    launcher = run_path(str(Path(__file__).resolve().with_name("delegated-launch.py")))
    raise SystemExit(launcher["dispatch_entry"](ENTRY, run_option=RUN_OPTION))
