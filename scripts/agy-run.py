#!/usr/bin/env python3
"""agy-run.py - Antigravity runner for /agy:{ask,code_review,exec,status} (#2023, #2064).

    agy-run.py ask         --root REPO --output PACKET                   < question
    agy-run.py code-review --root REPO --base REF --output PACKET        < context
    agy-run.py exec        [--cwd DIR] --output PACKET [--stream-output JSONL] < prompt
    agy-run.py status      [--json]
    agy-run.py validate    --input PACKET

Exit 0: answered/ready (packet written for ask/code-review/exec). Exit 3:
unavailable, not ready, or refused - nothing is claimed. Exit 2: usage.
Every headless stream answer has provenance "unattested": agy -p reports no
served model, so `--receipt` is refused by name; native AGY transcripts use
the #1886 AgyAdapter in counter-model-receipt.py. See docs/scripts/agy-run.md.
"""
#: NEGATIVE-CONTROL: controls/agy-run
from __future__ import annotations

import argparse
import json
import os
import sys
import traceback
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parent.parent
AGY_RUN_LIB_MANIFEST = ROOT / "lib" / "agy_run.MANIFEST.sha256"
# Never write lib/__pycache__ into the (possibly reviewed) CPP checkout (pass-3, F2).
sys.dont_write_bytecode = True

_NEGATIVE_NONFINITE_TOKENS = frozenset({"-inf", "-infinity", "-nan"})


def _load_agy_run() -> Any:
    """Import paired lib.agy_run inside the protected entry-point boundary (#2064)."""
    sys.path.insert(0, str(ROOT))
    import lib.agy_run as agy_run

    return agy_run


def _read_bounded_stdin(max_bytes: int, agy_run: Any) -> str:
    buf = getattr(sys.stdin, "buffer", None)
    if buf is not None:
        data = buf.read(max_bytes + 1)
        if len(data) > max_bytes:
            raise agy_run.Refused(f"stdin prompt exceeds {max_bytes} byte limit")
        try:
            return data.decode("utf-8")
        except UnicodeDecodeError:
            raise agy_run.Refused("stdin prompt is not valid UTF-8") from None
    text = sys.stdin.read(max_bytes + 1)
    if len(text.encode("utf-8")) > max_bytes:
        raise agy_run.Refused(f"stdin prompt exceeds {max_bytes} byte limit")
    return text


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


def _prevalidate_exec_timeout_flags(raw_argv: list[str], agy_run: Any) -> None:
    """Strictly validate every --timeout occurrence on `exec` with unified exit 3 (#2064).

    Preserves existing ask/code-review argparse behavior while rejecting missing
    operands, duplicate flags, flag-swallowing tokens (--help, --receipt, --output),
    non-finite strings (-inf, nan), and overflow values with unified exit 3 on exec.
    """
    cmd: str | None = None
    cmd_idx = -1
    for i, tok in enumerate(raw_argv):
        if tok == "--":
            break
        if not tok.startswith("-"):
            cmd = tok
            cmd_idx = i
            break
    if cmd != "exec":
        return
    seen = 0
    i = cmd_idx + 1
    while i < len(raw_argv):
        tok = raw_argv[i]
        if tok == "--":
            break
        raw_val: str | None = None
        if tok == "--timeout":
            if i + 1 >= len(raw_argv):
                raise agy_run.Refused("--timeout requires a value")
            raw_val = raw_argv[i + 1]
            i += 2
        elif tok.startswith("--timeout="):
            raw_val = tok[len("--timeout=") :]
            i += 1
        else:
            i += 1
            continue
        seen += 1
        if seen > 1:
            raise agy_run.Refused("--timeout may be specified only once")
        agy_run.parse_timeout(raw_val)


def main(argv: list[str] | None = None) -> int:
    agy_run = _load_agy_run()
    raw_argv = list(sys.argv[1:] if argv is None else argv)
    try:
        _prevalidate_exec_timeout_flags(raw_argv, agy_run)
    except agy_run.Refused as refusal:
        print(f"AGY_RUN: refused ({refusal})", file=sys.stderr)
        return 3

    parser = argparse.ArgumentParser(
        prog="agy-run.py",
        description=__doc__,
        formatter_class=argparse.RawDescriptionHelpFormatter,
        allow_abbrev=False,
    )
    sub = parser.add_subparsers(dest="command", required=True)
    for name in ("ask", "code-review"):
        p = sub.add_parser(name, allow_abbrev=False)
        p.add_argument("--root", default=".", help="source repository (default: cwd)")
        p.add_argument("--output", required=True, help="new packet path outside the checkout")
        p.add_argument(
            "--timeout",
            action="append",
            default=None,
            help="seconds for the agy turn",
        )
        p.add_argument(
            "--receipt",
            action="store_true",
            help="refused: agy provenance is unattested, so no receipt exists",
        )
        if name == "code-review":
            p.add_argument("--base", default="origin/main", help="review base ref")

    ex = sub.add_parser("exec", allow_abbrev=False)
    ex.add_argument("--cwd", default=".", help="working directory for agy exec (default: cwd)")
    ex.add_argument("--output", required=True, help="new exec packet path (0600, non-symlink)")
    ex.add_argument(
        "--stream-output",
        default=None,
        help="optional new redacted JSONL stream output path (0600, non-symlink)",
    )
    ex.add_argument(
        "--timeout",
        action="append",
        default=None,
        help="seconds for the agy exec turn",
    )
    ex.add_argument(
        "--receipt",
        action="store_true",
        help="refused: headless agy -p provenance is unattested, so no receipt exists",
    )

    st = sub.add_parser("status", allow_abbrev=False)
    st.add_argument("--json", action="store_true", dest="as_json", help="emit JSON status object")

    v = sub.add_parser("validate", allow_abbrev=False)
    v.add_argument("--input", required=True)

    effective_argv = _normalize_timeout_argv(raw_argv)
    args = parser.parse_args(effective_argv)

    try:
        if args.command == "validate":
            packet = agy_run.strict_json_loads(Path(args.input).read_text(encoding="utf-8"))
            agy_run.validate_packet(packet)
            print("AGY_RUN: packet valid; provenance unattested; not receipt-grade")
            return 0
        if args.command == "status":
            payload = agy_run.collect_status()
            if args.as_json:
                print(json.dumps(payload, indent=2, allow_nan=False))
            else:
                print(agy_run.format_status_text(payload))
            return 0 if payload["ready"] else 3
        if args.receipt:
            raise agy_run.Refused("--receipt: " + agy_run.RECEIPT_REFUSAL)
        raw_timeouts = args.timeout or [str(agy_run.DEFAULT_EXEC_TIMEOUT_SECONDS)]
        parsed_timeouts = [agy_run.parse_timeout(raw) for raw in raw_timeouts]
        if len(parsed_timeouts) > 1:
            raise agy_run.Refused("--timeout may be specified only once")
        timeout = parsed_timeouts[0]
        if args.command == "exec":
            out_path = Path(args.output)
            stream_path = Path(args.stream_output) if args.stream_output is not None else None
            agy_run.check_exec_output(out_path, flag="--output")
            if stream_path is not None:
                agy_run.check_exec_output(stream_path, flag="--stream-output")
            exec_plan = agy_run.ExecPlan(
                cwd=Path(args.cwd).absolute(),
                prompt_text=_read_bounded_stdin(agy_run.MAX_EXEC_PROMPT_BYTES, agy_run),
                output=out_path,
                stream_output=stream_path,
                timeout=timeout,
            )
            exec_result = agy_run.run_exec(exec_plan)
            published_stream: Any = None
            if stream_path is not None:
                published_stream = agy_run.write_exec_stream(exec_result.stream_text, stream_path)
            try:
                published_packet = agy_run.write_exec_packet(exec_result.packet, out_path)
            except BaseException:
                if published_stream is not None:
                    agy_run.rollback_published_artifact(published_stream)
                raise
            print(
                f"AGY_RUN: exec completed; provenance unattested; "
                f"tools={exec_result.packet['tool_attempts']}; "
                f"tool_errors={exec_result.packet['tool_errors']}; "
                f"packet={published_packet.path}"
            )
            return 0

        # agy is resolved on PATH inside the library; no flag selects an executable,
        # so an allowlisted call cannot launch an arbitrary program (#2023 review).
        root = agy_run.repo_root(Path(args.root).absolute())
        agy_run.check_output(Path(args.output), root)  # refuse before agy runs
        plan = agy_run.Plan(
            command=args.command,
            root=root,
            prompt_text=sys.stdin.read(),
            timeout=timeout,
            base=getattr(args, "base", "origin/main"),
        )
        result = agy_run.run(plan)
        agy_run.write_packet(
            result.packet,
            Path(args.output),
            Path(result.packet["source"]["root"]),
        )
    except agy_run.Refused as refusal:
        print(f"AGY_RUN: refused ({refusal})", file=sys.stderr)
        return 3
    except (OSError, ValueError) as error:
        print(f"AGY_RUN: refused (unusable input: {error})", file=sys.stderr)
        return 3
    print(f"AGY_RUN: answered; provenance unattested; packet={Path(args.output).absolute()}")
    return 0


if __name__ == "__main__":
    # The exit status, on stderr, as the last line written (issue #1031); the
    # traceback is printed BEFORE it so `2>&1 | tail -1` still shows the status.
    _code = 1
    try:
        _code = main()
    except SystemExit as _exc:          # argparse --help and argparse errors
        _code = _exc.code if isinstance(_exc.code, int) else int(bool(_exc.code))
    except BaseException:               # noqa: BLE001 - re-reported, then exited
        traceback.print_exc()
        _code = 1
    _flush_failed = False
    try:
        sys.stdout.flush()
    except BaseException:               # noqa: BLE001 - reported, then exited
        traceback.print_exc()
        _flush_failed = True
        if _code == 0:
            _code = 1
    print(f"AGY_RUN_EXIT={_code}", file=sys.stderr)
    if _flush_failed:
        try:
            sys.stderr.flush()
        except BaseException:           # noqa: BLE001 - nothing left to report with
            pass
        os._exit(_code)
    raise SystemExit(_code)
