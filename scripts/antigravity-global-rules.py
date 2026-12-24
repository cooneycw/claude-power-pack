#!/usr/bin/env python3
#: HOST-SURFACE: ~/.gemini/config/GEMINI.md owner=cpp write=replace certified=authored mode=--write
#: HOST-SURFACE: ~/.gemini/config/GEMINI.md.pre-cpp-<ts> owner=cpp write=copy certified=authored mode=--write --adopt
#: HOST-SURFACE: ~/.gemini/config/.cpp-skill-install.lock owner=cpp write=append certified=authored mode=--write
#: HOST-SURFACE: ~/.gemini/config owner=cpp write=mkdir certified=authored mode=--write --selected yes
#: NEGATIVE-CONTROL: controls/antigravity-global-rules
"""Synchronize Antigravity Option B global rules (~/.gemini/config/GEMINI.md) from ~/.claude/CLAUDE.md (#1890).

Modes:
  --check (default): read-only verification; writes nothing.
    Verdicts match scripts/codex-global-agents.py:
      current (0) | stale/hand-edited/unmanaged/absent/oversize (3) | unknown (4) | not-applicable (5)
  --write: atomically build and install ~/.gemini/config/GEMINI.md under CPP's advisory lock.
    Refuses unmanaged/hand-edited targets unless --adopt is passed (creates a non-clobbering backup).
    Enforces a hard 23,800-byte ceiling (below AGY's 24,000-byte silent truncation limit) at both
    build and install time - never truncates silently.
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

sys.dont_write_bytecode = True
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from lib.antigravity_global_rules import check, validate_lock_timeout, write  # noqa: E402


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--check", action="store_true", help="report only (the default)")
    mode.add_argument("--write", action="store_true", help="build ~/.gemini/config/GEMINI.md")
    parser.add_argument(
        "--adopt",
        action="store_true",
        help="with --write: back up and replace an unmanaged/hand-edited file",
    )
    parser.add_argument("--selected", choices=("auto", "yes", "no", "unknown"), default="auto",
                        help="host capability selection (default: auto)")
    parser.add_argument("--home", type=Path, default=Path.home(), help="home directory to act on")
    parser.add_argument("--agy-config", type=Path, default=None,
                        help="override Antigravity global config dir (default: HOME/.gemini/config)")
    parser.add_argument("--lock-timeout", type=float, default=5.0, help="bounded lock wait in seconds")
    parser.add_argument("--quiet", action="store_true", help="--check: print only the verdict line")
    parser.add_argument("--json", action="store_true", help="emit machine-readable JSON outcome")
    args = parser.parse_args(argv)
    if args.adopt and not args.write:
        parser.error("--adopt only applies with --write")
    try:
        validate_lock_timeout(args.lock_timeout)
    except ValueError as exc:
        parser.error(f"--lock-timeout: {exc}")

    if args.write:
        outcome = write(
            args.home,
            adopt=args.adopt,
            selected=args.selected,
            agy_config=args.agy_config,
            lock_timeout=args.lock_timeout,
        )
    else:
        outcome = check(
            args.home,
            selected=args.selected,
            agy_config=args.agy_config,
            lock_timeout=args.lock_timeout,
        )

    if args.json:
        print(json.dumps(outcome.to_dict(), sort_keys=True, indent=2))
        return outcome.exit_code

    if args.write:
        for advisory in outcome.advisories:
            print(advisory)
        for note in outcome.notes:
            print(f"NOTE: {note}")
        if outcome.backup:
            print(f"BACKUP: {outcome.backup}")
        if outcome.verdict == "wrote":
            extras_suffix = f" + {outcome.extras}" if Path(outcome.extras).exists() else ""
            print(f"WROTE: {outcome.target} from {outcome.source}{extras_suffix} ({outcome.target_bytes} bytes)")
        print(f"ANTIGRAVITY_GLOBAL_RULES_WRITE: {outcome.verdict}")
        return outcome.exit_code

    if not args.quiet:
        for advisory in outcome.advisories:
            print(advisory)
        for note in outcome.notes:
            print(f"NOTE: {note}")
    elif outcome.verdict in ("unknown", "oversize"):
        for note in outcome.notes:
            print(f"NOTE: {note}")
    print(f"ANTIGRAVITY_GLOBAL_RULES: {outcome.verdict}")
    return outcome.exit_code


if __name__ == "__main__":
    raise SystemExit(main())
