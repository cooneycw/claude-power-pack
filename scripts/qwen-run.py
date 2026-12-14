#!/usr/bin/env python3
"""qwen-run.py - read-only local Qwen second opinions for /qwen:ask and /qwen:code_review (#2062).

    qwen-run.py ask         --root REPO --output PACKET [--file REL ...] < question
    qwen-run.py code-review --root REPO --base REF --output PACKET       < context
    qwen-run.py validate    --input PACKET

Exit 0: answered (packet written). Exit 3: unavailable or refused - nothing is
claimed. Exit 2: usage. Runs strictly local-only (no-web) and read-only against
the configured Ollama server (QWEN_OLLAMA_URL value withheld). `--receipt` is
refused by name until a Qwen runtime-evidence adapter lands under #1929.
See docs/scripts/qwen-run.md.
"""
#: NEGATIVE-CONTROL: controls/qwen-run
from __future__ import annotations

import argparse
import math
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
sys.dont_write_bytecode = True

from lib import qwen_run  # noqa: E402


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="qwen-run.py",
        description=__doc__,
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    sub = parser.add_subparsers(dest="command", required=True)
    for name in ("ask", "code-review"):
        p = sub.add_parser(name)
        p.add_argument("--root", default=".", help="source repository (default: cwd)")
        p.add_argument("--output", required=True, help="new packet path outside the checkout")
        p.add_argument("--timeout", type=int, default=300, help="seconds for the qwen turn")
        p.add_argument(
            "--health-timeout",
            type=float,
            default=qwen_run.HEALTH_TIMEOUT_SECONDS,
            help="seconds for Ollama /api/version and /api/tags preflight",
        )
        p.add_argument(
            "--receipt",
            action="store_true",
            help="refused: no Qwen runtime-evidence adapter is registered yet (#1929)",
        )
        if name == "ask":
            p.add_argument(
                "--file",
                action="append",
                default=[],
                dest="files",
                help="optional committed repository-relative focus file (repeatable)",
            )
        if name == "code-review":
            p.add_argument("--base", default="origin/main", help="review base ref")
    v = sub.add_parser("validate")
    v.add_argument("--input", required=True)
    args = parser.parse_args(argv)

    try:
        if args.command == "validate":
            packet = qwen_run.strict_json_loads(Path(args.input).read_text(encoding="utf-8"))
            qwen_run.validate_packet(packet)
            print(
                f"QWEN_RUN: packet valid; model={packet['model']}; "
                f"provenance={packet['provenance']}; network={packet['network']}"
            )
            return 0
        if args.receipt:
            raise qwen_run.Refused("--receipt: " + qwen_run.RECEIPT_REFUSAL)
        if args.timeout <= 0 or args.timeout > 3600:
            raise qwen_run.Refused("--timeout must be between 1 and 3600 seconds")
        if not math.isfinite(args.health_timeout) or args.health_timeout <= 0 or args.health_timeout > 60:
            raise qwen_run.Refused("--health-timeout must be finite and between 0 and 60 seconds")
        root = qwen_run.repo_root(Path(args.root).absolute())
        qwen_run.check_output(Path(args.output), root)
        plan = qwen_run.Plan(
            command=args.command,
            root=root,
            prompt_text=sys.stdin.read(),
            base=getattr(args, "base", "origin/main"),
            files=tuple(getattr(args, "files", ())),
            timeout=args.timeout,
            health_timeout=args.health_timeout,
        )
        result = qwen_run.run(plan)
        qwen_run.write_packet(
            result.packet, Path(args.output), Path(result.packet["source"]["root"])
        )
    except qwen_run.Refused as refusal:
        print(f"QWEN_RUN: refused ({refusal})", file=sys.stderr)
        print("QWEN_RUN_EXIT=3", file=sys.stderr)
        return 3
    except (OSError, ValueError) as error:
        print(f"QWEN_RUN: refused (unusable input: {error})", file=sys.stderr)
        print("QWEN_RUN_EXIT=3", file=sys.stderr)
        return 3
    print(
        f"QWEN_RUN: answered; model={result.packet['model']}; "
        f"provenance={result.packet['provenance']}; network={result.packet['network']}; "
        f"packet={Path(args.output).absolute()}"
    )
    print("QWEN_RUN_EXIT=0")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
