#!/usr/bin/env python3
#: HOST-SURFACE: none - writes the caller-named --output packet and TMPDIR scratch; agy keeps its own ~/.gemini state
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
import hashlib
import importlib
import importlib.util
import json
import os
import re
import stat
import sys
import traceback
import types
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parent.parent
AGY_RUN_LIB_MANIFEST = ROOT / "lib" / "agy_run.MANIFEST.sha256"
# The shared fingerprint both runners import, verified before import (#2227).
SOURCE_FINGERPRINT_LIB = ROOT / "lib" / "source_fingerprint.py"
SOURCE_FINGERPRINT_LIB_MANIFEST = ROOT / "lib" / "source_fingerprint.MANIFEST.sha256"
# Never write lib/__pycache__ into the (possibly reviewed) CPP checkout (pass-3, F2).
sys.dont_write_bytecode = True

_NEGATIVE_NONFINITE_TOKENS = frozenset({"-inf", "-infinity", "-nan"})


_SOURCE_FINGERPRINT_ROW = re.compile(rb"\A([0-9a-f]{64})  source_fingerprint\.py\Z")


def _read_pinned_lib_file(path: Path, module: str) -> bytes:
    """Bytes of a regular, non-symlink file, opened without following a link."""
    try:
        fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_CLOEXEC | os.O_NONBLOCK)
    except FileNotFoundError:
        raise ModuleNotFoundError(f"No module named {module!r} ({path.name} missing)", name=module) from None
    except OSError as exc:
        raise ImportError(f"paired lib/{path.name} is a symlink or unreadable: {exc}", name=module) from None
    try:
        if not stat.S_ISREG(os.fstat(fd).st_mode):
            raise ImportError(f"paired lib/{path.name} is not a regular file", name=module)
        chunks = []
        while chunk := os.read(fd, 1 << 16):
            chunks.append(chunk)
        return b"".join(chunks)
    finally:
        os.close(fd)


def _load_verified_source_fingerprint(lib_dir: Path) -> types.ModuleType:
    """Verify lib/source_fingerprint.py against its manifest, then import THOSE bytes (#2227).

    The module is read once, its sha256 compared with the one row of
    lib/source_fingerprint.MANIFEST.sha256, and the verified bytes executed as
    ``lib.source_fingerprint``: nothing is re-read from disk between the check
    and the import, so a swap in between cannot load unverified code.
    """
    module = "lib.source_fingerprint"
    manifest = _read_pinned_lib_file(lib_dir / "source_fingerprint.MANIFEST.sha256", module)
    # One physical-line grammar, shared with scripts/flow-helpers-install.sh: lines
    # split at LF only, an EMPTY line or one starting "#" is skipped, and exactly one
    # row remains. Any other byte (a CR included) makes the row malformed.
    rows = [line for line in manifest.split(b"\n") if line and not line.startswith(b"#")]
    match = _SOURCE_FINGERPRINT_ROW.match(rows[0]) if len(rows) == 1 else None
    if match is None:
        raise ImportError("lib/source_fingerprint.MANIFEST.sha256 must hold exactly one source_fingerprint.py row",
                          name=module)
    path = lib_dir / "source_fingerprint.py"
    data = _read_pinned_lib_file(path, module)
    if hashlib.sha256(data).hexdigest() != match.group(1).decode():
        raise ImportError("paired lib/source_fingerprint.py digest mismatch", name=module)
    spec = importlib.util.spec_from_loader(module, loader=None, origin=str(path))
    assert spec is not None
    mod = importlib.util.module_from_spec(spec)
    mod.__file__ = str(path)
    sys.modules[module] = mod
    try:
        exec(compile(data, str(path), "exec", dont_inherit=True), mod.__dict__)  # noqa: S102 - verified bytes
    except BaseException:
        sys.modules.pop(module, None)
        raise
    setattr(sys.modules["lib"], "source_fingerprint", mod)
    return mod


def _load_agy_run() -> Any:
    """Import paired lib.agy_run inside the protected entry-point boundary (#2064).

    The shared lib/source_fingerprint.py is digest-checked and pinned first (#2227).
    """
    lib_dir = ROOT / "lib"
    if lib_dir.is_symlink() or not lib_dir.resolve().is_relative_to(ROOT):
        raise ImportError(f"paired lib directory must be a real directory under the root: {lib_dir}")
    sys.path.insert(0, str(ROOT))
    lib_pkg = importlib.import_module("lib")
    if [Path(p).resolve() for p in getattr(lib_pkg, "__path__", ())][:1] != [lib_dir.resolve()]:
        raise ImportError(f"lib resolved outside the paired root: {list(getattr(lib_pkg, '__path__', ()))!r}")
    source_fingerprint = _load_verified_source_fingerprint(lib_dir.resolve())
    import lib.agy_run as agy_run

    if sys.modules.get("lib.source_fingerprint") is not source_fingerprint:
        raise ImportError("lib.source_fingerprint was replaced after verification")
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
            published_packet, _published_stream = agy_run.publish_exec_artifacts(
                exec_result.packet,
                out_path,
                stream_text=exec_result.stream_text,
                stream_output=stream_path,
            )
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
