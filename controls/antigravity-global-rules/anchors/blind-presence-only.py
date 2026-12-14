#!/usr/bin/env python3
"""Constructed blind presence-only anchor for controls/antigravity-global-rules (#1890).

Checks only whether the AGY config directory exists and blindly reports `current`
(exit 0) without inspecting GEMINI.md content, ownership header, byte limit, or
readability. Reports `not-applicable` (exit 5) when the config directory is absent.
"""
from __future__ import annotations

import argparse
import os
from pathlib import Path


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--check", action="store_true")
    parser.add_argument("--write", action="store_true")
    parser.add_argument("--adopt", action="store_true")
    parser.add_argument("--selected", default="auto")
    parser.add_argument("--home", type=Path, default=Path.home())
    parser.add_argument("--agy-config", type=Path)
    parser.add_argument("--quiet", action="store_true")
    parser.add_argument("--json", action="store_true")
    args = parser.parse_args(argv)

    cfg = args.agy_config or (args.home / ".gemini" / "config")
    if not os.path.exists(cfg) and args.selected != "yes":
        print("ANTIGRAVITY_GLOBAL_RULES: not-applicable")
        return 5
    target = cfg / "GEMINI.md"
    if os.path.lexists(target):
        try:
            target.read_text(encoding="utf-8")
        except (OSError, UnicodeDecodeError):
            print("ANTIGRAVITY_GLOBAL_RULES: unknown")
            return 4
    print("ANTIGRAVITY_GLOBAL_RULES: current")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
