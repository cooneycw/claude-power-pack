#!/usr/bin/env python3
"""agy-run.py - read-only Antigravity second opinions for /agy:ask and /agy:code_review (#2023).

    agy-run.py ask         --root REPO --output PACKET          < question
    agy-run.py code-review --root REPO --base REF --output PACKET < context
    agy-run.py validate    --input PACKET

Exit 0: answered (packet written). Exit 3: unavailable or refused - nothing is
claimed. Exit 2: usage. Every answer has provenance "unattested": agy reports no
served model, so `--receipt` is refused by name and no counter-model receipt can
be written from a packet. See docs/scripts/agy-run.md.
"""
#: NEGATIVE-CONTROL: controls/agy-run
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
# Never write lib/__pycache__ into the (possibly reviewed) CPP checkout (pass-3, F2).
sys.dont_write_bytecode = True

from lib import agy_run  # noqa: E402

_NEGATIVE_NONFINITE_TOKENS = frozenset({"-inf", "-infinity", "-nan"})


def _normalize_timeout_argv(raw_argv: list[str]) -> list[str]:
    """Attach only negative non-finite literals (e.g. -inf, -nan) to --timeout.

    Never consumes another CLI flag such as --receipt or -h; argparse handles
    ordinary negative numbers (-5) and flags natively.
    """
    out: list[str] = []
    i = 0
    while i < len(raw_argv):
        tok = raw_argv[i]
        if tok == "--":
            out.extend(raw_argv[i:])
            break
        if (
            tok == "--timeout"
            and i + 1 < len(raw_argv)
            and raw_argv[i + 1].strip().lower() in _NEGATIVE_NONFINITE_TOKENS
        ):
            out.append(f"--timeout={raw_argv[i + 1]}")
            i += 2
            continue
        out.append(tok)
        i += 1
    return out


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="agy-run.py", description=__doc__,
                                     formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = parser.add_subparsers(dest="command", required=True)
    for name in ("ask", "code-review"):
        p = sub.add_parser(name)
        p.add_argument("--root", default=".", help="source repository (default: cwd)")
        p.add_argument("--output", required=True, help="new packet path outside the checkout")
        p.add_argument("--timeout", action="append", default=None,
                       help="seconds for the agy turn")
        p.add_argument("--receipt", action="store_true",
                       help="refused: agy provenance is unattested, so no receipt exists")
        if name == "code-review":
            p.add_argument("--base", default="origin/main", help="review base ref")
    v = sub.add_parser("validate")
    v.add_argument("--input", required=True)
    effective_argv = _normalize_timeout_argv(sys.argv[1:] if argv is None else list(argv))
    args = parser.parse_args(effective_argv)

    try:
        if args.command == "validate":
            packet = json.loads(Path(args.input).read_text())
            agy_run.validate_packet(packet)
            print("AGY_RUN: packet valid; provenance unattested; not receipt-grade")
            return 0
        if args.receipt:
            raise agy_run.Refused("--receipt: " + agy_run.RECEIPT_REFUSAL)
        # agy is resolved on PATH inside the library; no flag selects an executable,
        # so an allowlisted call cannot launch an arbitrary program (#2023 review).
        root = agy_run.repo_root(Path(args.root).absolute())
        agy_run.check_output(Path(args.output), root)  # refuse before agy runs
        raw_timeouts = args.timeout or ["900"]
        parsed_timeouts = [agy_run.parse_timeout(raw) for raw in raw_timeouts]
        if len(parsed_timeouts) > 1:
            raise agy_run.Refused("--timeout may be specified only once")
        timeout = parsed_timeouts[0]
        plan = agy_run.Plan(command=args.command, root=root,
                            prompt_text=sys.stdin.read(), timeout=timeout,
                            base=getattr(args, "base", "origin/main"))
        result = agy_run.run(plan)
        agy_run.write_packet(result.packet, Path(args.output),
                             Path(result.packet["source"]["root"]))
    except agy_run.Refused as refusal:
        print(f"AGY_RUN: refused ({refusal})", file=sys.stderr)
        print("AGY_RUN_EXIT=3", file=sys.stderr)
        return 3
    except (OSError, ValueError) as error:
        print(f"AGY_RUN: refused (unusable input: {error})", file=sys.stderr)
        print("AGY_RUN_EXIT=3", file=sys.stderr)
        return 3
    print(f"AGY_RUN: answered; provenance unattested; packet={Path(args.output).absolute()}")
    print("AGY_RUN_EXIT=0")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
