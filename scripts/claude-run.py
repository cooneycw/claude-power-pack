#!/usr/bin/env python3
"""claude-run.py - read-only Claude Code second opinions for /claude:ask and /claude:code_review (#2061).

Exit 0: answered, packet written outside the checkout (mode 0600).
Exit 3: unavailable or refused (nothing claimed; raw stderr and account info omitted).
Exit 2: usage error.
"""
#: NEGATIVE-CONTROL: controls/claude-run
from __future__ import annotations

import argparse
import sys
from pathlib import Path

sys.dont_write_bytecode = True

ROOT = Path(__file__).resolve().parent.parent
CLAUDE_RUN_ROOT = Path(__file__).resolve().parents[1]
CLAUDE_RUN_LIB_MANIFEST = CLAUDE_RUN_ROOT / "lib" / "claude_run.MANIFEST.sha256"
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import lib.claude_run as claude_run  # noqa: E402


def _parser() -> argparse.ArgumentParser:
    ap = argparse.ArgumentParser(prog="claude-run.py")
    sub = ap.add_subparsers(dest="command", required=True)
    for name in ("ask", "code-review"):
        cmd = sub.add_parser(name)
        cmd.add_argument("--root", required=True, help="source repository path")
        cmd.add_argument("--output", required=True, help="new packet path outside the checkout")
        cmd.add_argument("--model", default=None, help="optional Claude model alias or full ID")
        cmd.add_argument("--timeout", action="append", default=None)
        if name == "ask":
            cmd.add_argument(
                "--network",
                action="store_true",
                help="explicitly opt in to WebFetch/WebSearch tools",
            )
        if name == "code-review":
            cmd.add_argument("--base", required=True, help="base git revision to diff against")
    val = sub.add_parser("validate")
    val.add_argument("--input", required=True, help="packet file to check")
    return ap


_NEGATIVE_NONFINITE_TOKENS = frozenset({"-inf", "-infinity", "-nan"})


def _normalize_timeout_argv(raw_argv: list[str]) -> list[str]:
    """Attach only negative non-finite literals (e.g. -inf, -nan) to --timeout.

    Never consumes another CLI flag such as --network or -h.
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
    effective = _normalize_timeout_argv(sys.argv[1:] if argv is None else list(argv))
    args = _parser().parse_args(effective)
    try:
        if args.command == "validate":
            try:
                raw_text = Path(args.input).read_text(encoding="utf-8")
                packet = claude_run.strict_json_loads(raw_text)
            except (OSError, ValueError, RecursionError, TypeError):
                raise claude_run.Refused("cannot read or parse packet JSON") from None
            claude_run.validate_packet(packet)
            print(f"CLAUDE_RUN: valid ({packet['command']}, {packet['model']})")
            return 0
        root = claude_run.repo_root(Path(args.root).absolute())
        claude_run.check_output(Path(args.output), root)
        raw_timeouts = args.timeout or ["900"]
        parsed_timeouts = [claude_run.parse_timeout(raw) for raw in raw_timeouts]
        if len(parsed_timeouts) > 1:
            raise claude_run.Refused("--timeout may be specified only once")
        timeout = parsed_timeouts[0]
        plan = claude_run.Plan(
            command=args.command,
            root=root,
            prompt_text=sys.stdin.read(),
            base=getattr(args, "base", None),
            model=args.model,
            network=bool(getattr(args, "network", False)),
            timeout=timeout,
        )
        result = claude_run.run(plan)
        claude_run.write_packet(result.packet, Path(args.output), root)
    except claude_run.Refused as refusal:
        print(f"CLAUDE_RUN: refused ({refusal})", file=sys.stderr)
        return 3
    except FileExistsError:
        print("CLAUDE_RUN: refused (--output already exists)", file=sys.stderr)
        return 3
    print(
        f"CLAUDE_RUN: answered; model {result.packet['model']}; "
        f"provenance {result.packet['provenance']}"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
