#!/usr/bin/env python3
#: HOST-SURFACE: ~/.qwen/QWEN.md owner=cpp write=replace certified=authored mode=--write
#: HOST-SURFACE: ~/.qwen/QWEN.md.pre-cpp-<timestamp> owner=cpp write=copy certified=authored mode=--write --adopt
#: HOST-SURFACE: ~/.qwen/.cpp-skill-install.lock owner=cpp write=append certified=authored mode=--write
#: HOST-SURFACE: ~/.qwen owner=cpp write=mkdir certified=authored mode=--write --selected yes
"""Build Qwen Code's global instructions (`~/.qwen/QWEN.md`) from Claude's and report drift (#2078).

Mirrors `~/.claude/CLAUDE.md` verbatim plus optional host-local `~/.qwen/QWEN.local.md`
into `~/.qwen/QWEN.md` under a canonical generated header. Matches the verdict and
exit-code vocabulary of `scripts/codex-global-agents.py`:
- `current` (0), `stale`/`hand-edited`/`unmanaged`/`absent` (3), `unknown` (4),
  `not-applicable` (5).
"""
#: NEGATIVE-CONTROL: controls/qwen-global-rules

from __future__ import annotations

import argparse
import json
import math
import os
import sys
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from lib.qwen_global_rules import (  # noqa: E402
    check_qwen_global_rules,
    render_human,
    write_qwen_global_rules,
)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=(__doc__ or "").splitlines()[0])
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--check", action="store_true", help="report only (the default)")
    mode.add_argument("--write", action="store_true", help="build ~/.qwen/QWEN.md")
    parser.add_argument(
        "--adopt", action="store_true", help="with --write: back up and replace an unmanaged/edited file"
    )
    parser.add_argument(
        "--selected",
        choices=("auto", "yes", "no"),
        default="auto",
        help="selection mode: auto (default), yes (force selection), or no (not-applicable)",
    )
    parser.add_argument("--home", default=None, help="override home directory (default: Path.home())")
    parser.add_argument(
        "--qwen-config",
        default=None,
        help="override Qwen config directory (default: <home>/.qwen, or QWEN_HOME if --home is unset)",
    )
    parser.add_argument(
        "--defer-surface",
        action="append",
        default=[],
        help="defer matching surface path(s) (in addition to CPP_DEFER_SURFACES)",
    )
    parser.add_argument(
        "--lock-timeout",
        type=float,
        default=5.0,
        help="advisory lock timeout in seconds (0..3600, default: 5.0)",
    )
    parser.add_argument("--quiet", action="store_true", help="print only the verdict line")
    parser.add_argument("--json", action="store_true", help="emit machine-readable JSON report to stdout")
    args = parser.parse_args(argv)

    if args.adopt and not args.write:
        parser.error("--adopt requires --write")
    if not math.isfinite(args.lock_timeout) or not 0 <= args.lock_timeout <= 3600:
        parser.error("--lock-timeout must be finite and between 0 and 3600")
    if args.home is not None and not args.home.strip():
        parser.error("--home must be a non-empty path")
    if args.qwen_config is not None and not args.qwen_config.strip():
        parser.error("--qwen-config must be a non-empty path")
    if any(not item.strip() for item in args.defer_surface):
        parser.error("--defer-surface must be a non-empty path")

    home = Path(args.home).absolute() if args.home is not None else Path.home()
    if args.qwen_config is not None:
        qwen_dir = Path(args.qwen_config).absolute()
    elif args.home is None and os.environ.get("QWEN_HOME", "").strip():
        qwen_dir = Path(os.environ["QWEN_HOME"]).absolute()
    else:
        qwen_dir = home / ".qwen"

    deferred = tuple(args.defer_surface) + tuple(
        filter(None, os.environ.get("CPP_DEFER_SURFACES", "").split(":"))
    )

    if args.write:
        report = write_qwen_global_rules(
            home,
            qwen_dir=qwen_dir,
            adopt=args.adopt,
            selected=args.selected,
            deferred=deferred,
            lock_timeout=args.lock_timeout,
        )
    else:
        report = check_qwen_global_rules(
            home,
            qwen_dir=qwen_dir,
            selected=args.selected,
            deferred=deferred,
            lock_timeout=args.lock_timeout,
        )

    print(f"QWEN_GLOBAL_RULES: {report.verdict}", file=sys.stderr)
    if args.json:
        print(json.dumps(report.to_dict(), sort_keys=True, indent=2))
    else:
        print(render_human(report, quiet=args.quiet))
    return report.exit_code


if __name__ == "__main__":
    raise SystemExit(main())
