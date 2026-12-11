#!/usr/bin/env python3
"""Default-refusing entry for a native AGY probe (#1889 B2b-2a).

Every native AGY step (version, help, login, dedicated file-token setup, the
skill run) must pass a structured recorded owner ruling first, in both
authentication lanes. This entry is that gate. It never stats or reads a
credential store, HOME path or AGY configuration, and B2b-2a registers NO real
native callback: an authorized ``run`` reports unknown until B2b-2b registers
measured argv under its own ruling.

Verdict line, one per invocation:
  AGY_PROBE_GATE: authorized - <who> (<reference>)        exit 0
  AGY_PROBE_GATE: refused - <reason>                      exit 1
  AGY_PROBE_GATE: unknown - <reason>                      exit 4
``run`` adds ``AGY_PROBE: ...`` after an authorized gate.
"""
#: NEGATIVE-CONTROL: controls/agy-native-probe-gate
#: HOST-SURFACE: note - reads only the --ruling file it is given; no HOME, credential or AGY config access
#: HOST-SURFACE: note - B2b-2a launches no native process; git rev-parse resolves the CPP head when --head is absent

from __future__ import annotations

import argparse
import shutil
import subprocess
import sys
from collections.abc import Callable, Mapping
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from lib.host_update.probe_authority import (  # noqa: E402
    LANES,
    OPERATIONS,
    Binding,
    Decision,
    Verdict,
    decide,
    invoke,
)

# Real native callbacks, keyed by operation. Empty by design in B2b-2a: argv
# must come from syntax measured on the agy version in use and authorized by a
# new ruling (B2b-2b). An authorized operation without one reports unknown.
NATIVE_CALLBACKS: Mapping[str, Callable[[], Any]] = {}


def code_head() -> str | None:
    git = shutil.which("git")
    if git is None:
        return None
    try:
        result = subprocess.run([git, "-C", str(ROOT), "rev-parse", "HEAD"],
                                capture_output=True, text=True, timeout=10, check=False)
    except (OSError, subprocess.SubprocessError):
        return None
    head = result.stdout.strip()
    return head if result.returncode == 0 and head else None


def parse_now(value: str | None) -> datetime | None:
    if value is None:
        return datetime.now(timezone.utc)
    try:
        parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError:
        return None
    return parsed if parsed.tzinfo is not None else None


def report(decision: Decision) -> int:
    if decision.authorized:
        print(f"AGY_PROBE_GATE: authorized - {decision.reason} ({decision.reference})")
    else:
        print(f"AGY_PROBE_GATE: {decision.verdict.value} - {decision.reason}")
    return decision.exit_code


def main(argv: list[str] | None = None,
         callbacks: Mapping[str, Callable[[], Any]] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("mode", nargs="?", choices=("check", "run"), default="check",
                        help="check (default) only validates; run also invokes the operation's callback")
    parser.add_argument("--ruling", type=Path, help="structured ruling record (JSON)")
    parser.add_argument("--lane", required=True, help="|".join(sorted(LANES)))
    parser.add_argument("--operation", required=True, help="|".join(sorted(OPERATIONS)))
    parser.add_argument("--run", required=True, help="the run id the ruling names")
    parser.add_argument("--head", help="code head under review (default: git HEAD of this checkout)")
    parser.add_argument("--now", help="ISO 8601 instant with timezone (default: current UTC time)")
    args = parser.parse_args(argv)

    head = args.head if args.head is not None else code_head()
    if head is None:
        return report(Decision(Verdict.UNKNOWN, "code head unavailable (git missing or not a checkout)"))
    now = parse_now(args.now)
    if now is None:
        return report(Decision(Verdict.UNKNOWN, "--now is not an ISO 8601 instant with timezone"))
    binding = Binding(head=head, lane=args.lane, operation=args.operation, run=args.run, now=now)

    if args.mode == "check":
        return report(decide(args.ruling, binding))

    gate = decide(args.ruling, binding)
    code = report(gate)
    if not gate.authorized:
        return code
    # invoke() re-validates immediately before the callback, so a record that
    # changed or expired since the line above still refuses.
    registry = NATIVE_CALLBACKS if callbacks is None else callbacks
    decision, result = invoke(args.ruling, binding, registry)
    if not decision.authorized:
        print(f"AGY_PROBE: {decision.verdict.value} - {decision.reason}")
        return decision.exit_code
    print(f"AGY_PROBE: ran {args.operation} - {result!r}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
