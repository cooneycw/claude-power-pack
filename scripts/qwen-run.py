#!/usr/bin/env python3
"""qwen-run.py - local Qwen runner for /qwen:{ask,code_review,exec,status} (#2062, #2079).

    qwen-run.py ask         --root REPO --output PACKET [--file REL ...] < question
    qwen-run.py code-review --root REPO --base REF --output PACKET       < context
    qwen-run.py exec        [--cwd DIR] --output PACKET [--stream-output JSONL] < prompt
    qwen-run.py status      [--json]
    qwen-run.py validate    --input PACKET

Exit 0: answered/ready (packet written for ask/code-review/exec). Exit 3:
unavailable, not ready, or refused - nothing is claimed. Exit 2: usage.
Runs against the configured Ollama server (QWEN_OLLAMA_URL value withheld).
`--receipt` is refused by name until a Qwen runtime-evidence adapter lands
under #1929. See docs/scripts/qwen-run.md.
"""
#: NEGATIVE-CONTROL: controls/qwen-run
from __future__ import annotations

import argparse
import json
import os
import sys
import traceback
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parent.parent
QWEN_RUN_LIB_MANIFEST = ROOT / "lib" / "qwen_run.MANIFEST.sha256"
sys.dont_write_bytecode = True


def _load_qwen_run() -> Any:
    """Import paired lib.qwen_run inside the protected entry-point boundary (#2079)."""
    root_str = str(ROOT)
    if root_str not in sys.path:
        sys.path.insert(0, root_str)
    import lib.qwen_run as qwen_run

    return qwen_run


def _read_bounded_stdin(max_bytes: int, qwen_run: Any) -> str:
    buf = getattr(sys.stdin, "buffer", None)
    if buf is not None:
        data = buf.read(max_bytes + 1)
        if len(data) > max_bytes:
            raise qwen_run.Refused(f"stdin prompt exceeds {max_bytes} byte limit")
        try:
            return data.decode("utf-8")
        except UnicodeDecodeError:
            raise qwen_run.Refused("stdin prompt is not valid UTF-8") from None
    text = sys.stdin.read(max_bytes + 1)
    if len(text.encode("utf-8")) > max_bytes:
        raise qwen_run.Refused(f"stdin prompt exceeds {max_bytes} byte limit")
    return text


def _prevalidate_timeout_flags(argv: list[str], qwen_run: Any) -> None:
    """Strictly validate EVERY --timeout and --health-timeout occurrence before argparse.

    Rejects duplicate flags, missing values, flag-swallowing tokens (--help, --receipt,
    --output), non-finite strings (-inf, nan), and overflow values with unified exit 3.
    """
    cmd: str | None = None
    cmd_idx = -1
    for i, tok in enumerate(argv):
        if tok == "--":
            break
        if not tok.startswith("-"):
            cmd = tok
            cmd_idx = i
            break
    if cmd not in ("ask", "code-review", "exec", "status"):
        return

    allowed_flags = (
        {"--health-timeout"} if cmd == "status" else {"--timeout", "--health-timeout"}
    )
    seen: dict[str, int] = {}
    i = cmd_idx + 1
    while i < len(argv):
        tok = argv[i]
        if tok == "--":
            break
        flag: str | None = None
        raw_val: str | None = None
        if tok in allowed_flags:
            flag = tok
            if i + 1 >= len(argv):
                raise qwen_run.Refused(f"{flag} requires a value")
            raw_val = argv[i + 1]
            i += 2
        else:
            for cand in allowed_flags:
                prefix = cand + "="
                if tok.startswith(prefix):
                    flag = cand
                    raw_val = tok[len(prefix) :]
                    break
            i += 1
        if flag is None:
            continue
        seen[flag] = seen.get(flag, 0) + 1
        if seen[flag] > 1:
            raise qwen_run.Refused(f"{flag} may only be specified once")
        if raw_val is None:
            raise qwen_run.Refused(f"{flag} requires a value")
        if flag == "--timeout":
            qwen_run.parse_timeout_arg(raw_val, flag="--timeout")
        else:
            qwen_run.parse_health_timeout_arg(raw_val, flag="--health-timeout")


def main(argv: list[str] | None = None) -> int:
    qwen_run = _load_qwen_run()
    raw_argv = list(sys.argv[1:] if argv is None else argv)
    try:
        _prevalidate_timeout_flags(raw_argv, qwen_run)
    except qwen_run.Refused as refusal:
        print(f"QWEN_RUN: refused ({refusal})", file=sys.stderr)
        return 3

    parser = argparse.ArgumentParser(
        prog="qwen-run.py",
        description=__doc__,
        formatter_class=argparse.RawDescriptionHelpFormatter,
        allow_abbrev=False,
    )
    sub = parser.add_subparsers(dest="command", required=True)
    for name in ("ask", "code-review"):
        p = sub.add_parser(name, allow_abbrev=False)
        p.add_argument("--root", default=".", help="source repository (default: cwd)")
        p.add_argument("--output", required=True, help="new packet path outside the checkout")
        p.add_argument("--timeout", type=str, default="300", help="seconds for the qwen turn")
        p.add_argument(
            "--health-timeout",
            type=str,
            default=str(qwen_run.HEALTH_TIMEOUT_SECONDS),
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

    ex = sub.add_parser("exec", allow_abbrev=False)
    ex.add_argument("--cwd", default=".", help="working directory for qwen exec (default: cwd)")
    ex.add_argument("--output", required=True, help="new exec packet path (0600, non-symlink)")
    ex.add_argument(
        "--stream-output",
        default=None,
        help="optional new redacted JSONL stream output path (0600, non-symlink)",
    )
    ex.add_argument(
        "--timeout",
        type=str,
        default=str(qwen_run.DEFAULT_EXEC_TIMEOUT_SECONDS),
        help="seconds for the qwen exec turn (1..3600)",
    )
    ex.add_argument(
        "--health-timeout",
        type=str,
        default=str(qwen_run.HEALTH_TIMEOUT_SECONDS),
        help="seconds for Ollama /api/version and /api/tags preflight",
    )
    ex.add_argument(
        "--receipt",
        action="store_true",
        help="refused: no Qwen runtime-evidence adapter is registered yet (#1929)",
    )

    st = sub.add_parser("status", allow_abbrev=False)
    st.add_argument("--json", action="store_true", dest="as_json", help="emit JSON status object")
    st.add_argument(
        "--health-timeout",
        type=str,
        default=str(qwen_run.HEALTH_TIMEOUT_SECONDS),
        help="seconds for Ollama /api/version and /api/tags preflight",
    )

    v = sub.add_parser("validate", allow_abbrev=False)
    v.add_argument("--input", required=True)
    args = parser.parse_args(raw_argv)

    try:
        if args.command == "validate":
            packet = qwen_run.strict_json_loads(Path(args.input).read_text(encoding="utf-8"))
            qwen_run.validate_packet(packet)
            print(
                f"QWEN_RUN: packet valid; model={packet['model']}; "
                f"provenance={packet['provenance']}; network={packet['network']}"
            )
            return 0
        if args.command == "status":
            health_timeout = qwen_run.parse_health_timeout_arg(args.health_timeout)
            payload = qwen_run.collect_status(health_timeout=health_timeout)
            if args.as_json:
                print(json.dumps(payload, indent=2))
            else:
                print(qwen_run.format_status_text(payload))
            return 0 if payload["ready"] else 3
        if args.receipt:
            raise qwen_run.Refused("--receipt: " + qwen_run.RECEIPT_REFUSAL)
        timeout = qwen_run.parse_timeout_arg(args.timeout)
        health_timeout = qwen_run.parse_health_timeout_arg(args.health_timeout)
        if args.command == "exec":
            out_path = Path(args.output)
            stream_path = Path(args.stream_output) if args.stream_output is not None else None
            qwen_run.check_exec_output(out_path, flag="--output")
            if stream_path is not None:
                qwen_run.check_exec_output(stream_path, flag="--stream-output")
            exec_plan = qwen_run.ExecPlan(
                cwd=Path(args.cwd).absolute(),
                prompt_text=_read_bounded_stdin(qwen_run.MAX_EXEC_PROMPT_BYTES, qwen_run),
                output=out_path,
                stream_output=stream_path,
                timeout=timeout,
                health_timeout=health_timeout,
            )
            exec_result = qwen_run.run_exec(exec_plan)
            if stream_path is not None:
                qwen_run.write_exec_stream(exec_result.stream_text, stream_path)
            try:
                qwen_run.write_exec_packet(exec_result.packet, out_path)
            except BaseException:
                if stream_path is not None:
                    stream_path.unlink(missing_ok=True)
                raise
            print(
                f"QWEN_RUN: exec completed; model={exec_result.packet['model']}; "
                f"tools={exec_result.packet['tool_attempts']}; "
                f"tool_errors={exec_result.packet['tool_errors']}; "
                f"packet={out_path.absolute()}"
            )
            return 0

        root = qwen_run.repo_root(Path(args.root).absolute())
        qwen_run.check_output(Path(args.output), root)
        plan = qwen_run.Plan(
            command=args.command,
            root=root,
            prompt_text=_read_bounded_stdin(qwen_run.MAX_PATCH_BYTES, qwen_run),
            base=getattr(args, "base", "origin/main"),
            files=tuple(getattr(args, "files", ())),
            timeout=timeout,
            health_timeout=health_timeout,
        )
        result = qwen_run.run(plan)
        qwen_run.write_packet(result.packet, Path(args.output), root)
    except qwen_run.Refused as refusal:
        print(f"QWEN_RUN: refused ({refusal})", file=sys.stderr)
        return 3
    except (OSError, ValueError) as error:
        print(f"QWEN_RUN: refused (unusable input: {error})", file=sys.stderr)
        return 3
    print(
        f"QWEN_RUN: answered; model={result.packet['model']}; "
        f"provenance={result.packet['provenance']}; network={result.packet['network']}; "
        f"packet={Path(args.output).absolute()}"
    )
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
    print(f"QWEN_RUN_EXIT={_code}", file=sys.stderr)
    if _flush_failed:
        try:
            sys.stderr.flush()
        except BaseException:           # noqa: BLE001 - nothing left to report with
            pass
        os._exit(_code)
    raise SystemExit(_code)
