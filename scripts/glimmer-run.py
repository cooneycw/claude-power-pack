#!/usr/bin/env python3
"""glimmer-run.py - Glimmer runner for /glimmer:{ask,code_review,status,exec} (#2255, #2256).

    glimmer-run.py ask           --output PACKET [--root DIR] [--effort LEVEL] < question
    glimmer-run.py code-review   --output PACKET [--root DIR] [--base REF] [--effort LEVEL] < context
    glimmer-run.py status        [--json] [--model ID] [--preflight-timeout SEC]
    glimmer-run.py exec          --output PACKET [--stream-output JSONL] [--cwd DIR] [--permission-mode MODE] < prompt
    glimmer-run.py validate      --input PACKET
    glimmer-run.py validate-exec --input PACKET

The endpoint comes from GLIMMER_BASE_URL and must be a loopback address unless
--allow-non-loopback is passed. The session's ANTHROPIC_BASE_URL is never read.

Exit 0: answered / ready / valid (packet written at mode 0600 for ask, code-review, exec).
Exit 3: refused or not ready; the first line names the refusal or status reasons. Nothing is claimed.
Exit 2: usage error.

Runs from a CPP checkout: it imports lib/glimmer_run.py and lib/claude_run.py
from beside itself. Installing it elsewhere is #2259.
"""
#: NEGATIVE-CONTROL: controls/glimmer-run
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from typing import Any

sys.dont_write_bytecode = True

ROOT = Path(__file__).resolve().parent.parent
MAX_STDIN_BYTES = 1_000_000
_VALUE_FLAGS = frozenset({
    "--output", "--stream-output", "--root", "--cwd", "--model", "--effort", "--base", "--permission-mode", "--input",
})


def _load() -> Any:
    if str(ROOT) not in sys.path:
        sys.path.insert(0, str(ROOT))
    from lib import glimmer_run

    return glimmer_run


def _prevalidate_timeouts(raw_argv: list[str], glimmer: Any) -> list[str]:
    """Validate --timeout and --preflight-timeout before argparse (exit 3 on invalid/duplicate/missing values)."""
    if not raw_argv or raw_argv[0].startswith("-"):
        return raw_argv
    cmd = raw_argv[0]
    if cmd not in ("ask", "code-review", "exec", "status"):
        return raw_argv
    allowed = {"--preflight-timeout"} if cmd == "status" else {"--timeout", "--preflight-timeout"}
    cleaned: list[str] = [cmd]
    seen_timeout: list[str] = []
    seen_preflight: list[str] = []
    i = 1
    while i < len(raw_argv):
        tok = raw_argv[i]
        if tok == "--":
            cleaned.extend(raw_argv[i:])
            break
        if tok in _VALUE_FLAGS:
            cleaned.append(tok)
            if i + 1 < len(raw_argv):
                cleaned.append(raw_argv[i + 1])
                i += 2
            else:
                i += 1
            continue
        matched_flag: str | None = None
        raw_val: str | None = None
        if tok in allowed:
            matched_flag = tok
            if i + 1 >= len(raw_argv):
                raise glimmer.refusal("timeout-invalid", f"{tok} requires a value")
            raw_val = raw_argv[i + 1]
            i += 2
        else:
            for candidate in allowed:
                if tok.startswith(candidate + "="):
                    matched_flag = candidate
                    raw_val = tok.split("=", 1)[1]
                    i += 1
                    break
        if matched_flag is None:
            cleaned.append(tok)
            i += 1
            continue
        assert raw_val is not None  # noqa: S101
        if matched_flag == "--timeout":
            seen_timeout.append(raw_val)
            if len(seen_timeout) > 1:
                raise glimmer.refusal("timeout-invalid", "duplicate --timeout flags are not allowed")
            if cmd == "exec":
                glimmer.parse_exec_timeout(raw_val)
            else:
                try:
                    glimmer.parse_timeout(raw_val)
                except glimmer.Refused as err:
                    raise glimmer.refusal("timeout-invalid", str(err)) from None
            cleaned.extend(["--timeout", raw_val])
        else:
            seen_preflight.append(raw_val)
            if len(seen_preflight) > 1:
                raise glimmer.refusal("timeout-invalid", "duplicate --preflight-timeout flags are not allowed")
            glimmer.parse_preflight_timeout(raw_val)
            cleaned.extend(["--preflight-timeout", raw_val])
    return cleaned


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="glimmer-run.py", description=__doc__, allow_abbrev=False,
                                     formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = parser.add_subparsers(dest="command", required=True)
    for verb in ("ask", "code-review"):
        run = sub.add_parser(verb, allow_abbrev=False)
        run.add_argument("--output", required=True, help="new packet file, outside the checkout")
        run.add_argument("--root", default=".", help="repository to read (default: the current directory)")
        run.add_argument("--model", default=None, help="model id (default: GLIMMER_MODEL, else glimmer)")
        run.add_argument("--effort", default=None, help="low, medium, high or xhigh (default: the harness's)")
        run.add_argument("--timeout", default="900", help="seconds the child may run")
        run.add_argument("--preflight-timeout", default="5", help="seconds for the /v1/models check")
        run.add_argument("--allow-non-loopback", action="store_true",
                         help="send the prompt and source to a non-loopback GLIMMER_BASE_URL")
        if verb == "code-review":
            run.add_argument("--base", default="origin/main", help="ref the committed diff is taken against")

    status = sub.add_parser("status", allow_abbrev=False)
    status.add_argument("--json", action="store_true", dest="as_json",
                        help="emit glimmer-run-status/1 JSON payload")
    status.add_argument("--model", default=None, help="model id (default: GLIMMER_MODEL, else glimmer)")
    status.add_argument("--preflight-timeout", default="5", help="seconds for the /v1/models check")
    status.add_argument("--allow-non-loopback", action="store_true",
                        help="permit a non-loopback GLIMMER_BASE_URL during status check")

    exec_p = sub.add_parser("exec", allow_abbrev=False)
    exec_p.add_argument("--output", required=True, help="new glimmer-exec/1 packet file, outside --cwd")
    exec_p.add_argument("--stream-output", default=None,
                        help="optional new structurally redacted JSONL stream file, outside --cwd")
    exec_p.add_argument("--cwd", default=".", help="working directory for execution (default: current directory)")
    exec_p.add_argument("--model", default=None, help="model id (default: GLIMMER_MODEL, else glimmer)")
    exec_p.add_argument("--effort", default=None, help="low, medium, high or xhigh (default: the harness's)")
    exec_p.add_argument("--permission-mode", default="acceptEdits",
                        help="acceptEdits (default), bypassPermissions or default")
    exec_p.add_argument("--timeout", default="1800", help="seconds the child may run (1..3600, default 1800)")
    exec_p.add_argument("--preflight-timeout", default="5", help="seconds for the /v1/models check")
    exec_p.add_argument("--allow-non-loopback", action="store_true",
                        help="send prompts and file contents in --cwd to a non-loopback GLIMMER_BASE_URL")

    validate = sub.add_parser("validate", allow_abbrev=False)
    validate.add_argument("--input", required=True, help="read-only glimmer-run/1 packet file to check")

    validate_exec = sub.add_parser("validate-exec", allow_abbrev=False)
    validate_exec.add_argument("--input", required=True, help="glimmer-exec/1 packet file to check")
    return parser


def _read_prompt(glimmer: Any) -> str:
    data = sys.stdin.buffer.read(MAX_STDIN_BYTES + 1)
    if len(data) > MAX_STDIN_BYTES:
        raise glimmer.refusal("prompt-too-large", "the prompt on stdin exceeds 1000000 bytes")
    try:
        return data.decode("utf-8")
    except UnicodeDecodeError:
        raise glimmer.refusal("prompt-invalid", "the prompt on stdin is not valid UTF-8") from None


def main(argv: list[str] | None = None) -> int:
    raw_argv = list(sys.argv[1:] if argv is None else argv)
    try:
        glimmer = _load()
    except ImportError as error:
        print(f"GLIMMER_RUN: refused (unavailable: cannot load the runner library: {error.name})")
        return 3
    try:
        checked_argv = _prevalidate_timeouts(raw_argv, glimmer)
    except glimmer.Refused as error:
        print(f"GLIMMER_RUN: refused ({error})")
        return 3

    args = build_parser().parse_args(checked_argv)
    try:
        if args.command == "validate":
            packet = glimmer.strict_json_loads(Path(args.input).read_text(encoding="utf-8"))
            glimmer.validate_packet(packet)
            print(f"GLIMMER_RUN: valid ({packet['command']}, model {packet['model']['requested']})")
            return 0
        if args.command == "validate-exec":
            packet = glimmer.strict_json_loads(Path(args.input).read_text(encoding="utf-8"))
            glimmer.validate_exec_packet(packet)
            print(f"GLIMMER_RUN: valid (exec, model {packet['model']['requested']})")
            return 0
        if args.command == "status":
            preflight_timeout = glimmer.parse_preflight_timeout(args.preflight_timeout)
            payload = glimmer.collect_status(
                model=args.model,
                preflight_timeout=preflight_timeout,
                allow_non_loopback=args.allow_non_loopback,
            )
            if args.as_json:
                print(json.dumps(payload, indent=2, allow_nan=False))
            else:
                print(glimmer.format_status_text(payload))
            return 0 if payload["ready"] else 3
        if args.command == "exec":
            cwd = Path(args.cwd)
            raw_output: str = args.output
            raw_stream_output: str | None = args.stream_output
            env_map = dict(__import__("os").environ)
            raw_markers = glimmer._endpoint_withhold_markers(env_map.get(glimmer.BASE_URL_ENV), None)
            exec_timeout = glimmer.parse_exec_timeout(args.timeout)
            preflight_timeout = glimmer.parse_preflight_timeout(args.preflight_timeout)
            permission_mode = glimmer.resolve_permission_mode(args.permission_mode)
            if not cwd.exists() or not cwd.is_dir():
                raise glimmer.refusal("cwd-unavailable", "the exec working directory does not exist")
            resolved_cwd = Path(__import__("os").path.realpath(str(cwd)))
            discovered = glimmer._discover_git_checkout(resolved_cwd, env_map)
            git_root = discovered[1] if discovered is not None else None
            out_pair = glimmer.check_exec_output(raw_output, cwd=resolved_cwd, git_root=git_root, flag="--output")
            checked_paths = [str(resolved_cwd), str(out_pair[0] / out_pair[1])]
            if git_root is not None:
                checked_paths.append(str(git_root))
            if raw_stream_output is not None:
                stream_pair = glimmer.check_exec_output(
                    raw_stream_output, cwd=resolved_cwd, git_root=git_root, flag="--stream-output",
                )
                if stream_pair == out_pair:
                    raise glimmer.refusal("output-invalid", "--output and --stream-output must name distinct files")
                checked_paths.append(str(stream_pair[0] / stream_pair[1]))
            if any(glimmer._contains_endpoint_marker(p, raw_markers) for p in checked_paths):
                raise glimmer.refusal(
                    "endpoint-echo",
                    "an exec working or output path contains the configured endpoint address",
                )
            exec_plan = glimmer.ExecPlan(
                cwd=cwd,
                prompt_text=_read_prompt(glimmer),
                model=args.model,
                effort=args.effort,
                permission_mode=permission_mode,
                timeout=exec_timeout,
                preflight_timeout=preflight_timeout,
                allow_non_loopback=args.allow_non_loopback,
            )
            result = glimmer.run_exec(exec_plan)
            written_stream: Path | None = None
            if raw_stream_output is not None:
                written_stream = glimmer.write_exec_stream(
                    result.redacted_stream, raw_stream_output, cwd=resolved_cwd, git_root=git_root,
                )
            try:
                written = glimmer.write_exec_packet(
                    result.packet, raw_output, cwd=resolved_cwd, git_root=git_root,
                )
            except BaseException:
                if written_stream is not None:
                    written_stream.unlink(missing_ok=True)
                raise
            print(f"GLIMMER_RUN: ok ({written})")
            return 0

        root = Path(args.root)
        output = Path(args.output)
        try:
            timeout_s = glimmer.parse_timeout(args.timeout)
        except glimmer.Refused as err:
            raise glimmer.refusal("timeout-invalid", str(err)) from None
        plan = glimmer.GlimmerPlan(
            command=args.command,
            root=root,
            prompt_text=_read_prompt(glimmer),
            base=getattr(args, "base", None),
            model=args.model,
            effort=args.effort,
            timeout=timeout_s,
            preflight_timeout=glimmer.parse_preflight_timeout(args.preflight_timeout),
            allow_non_loopback=args.allow_non_loopback,
        )
        # Refuse a bad --output before anything is sent to the model.
        glimmer.check_output(output, glimmer.repo_root(root))
        packet = glimmer.run(plan)
        written = glimmer.write_packet(packet, output, glimmer.repo_root(root))
    except glimmer.Refused as error:
        err_text = str(error)
        if args.command == "exec":
            raw_m = glimmer._endpoint_withhold_markers(__import__("os").environ.get(glimmer.BASE_URL_ENV), None)
            err_text = glimmer._scrub_diagnostic(err_text, raw_m, 400)
        print(f"GLIMMER_RUN: refused ({err_text})")
        return 3
    except OSError as error:
        reason = error.strerror or "input or output failed"
        print(f"GLIMMER_RUN: refused (unavailable: {type(error).__name__}: {reason})")
        return 3
    except Exception as error:  # noqa: BLE001 - nothing is claimed, and nothing of the error is echoed
        # A shape this script did not expect is a refusal, never a traceback. Only the error's
        # type is printed: its text could quote a value this script withholds.
        print(f"GLIMMER_RUN: refused (unavailable: {type(error).__name__})")
        return 3
    print(f"GLIMMER_RUN: ok ({written})")
    return 0


if __name__ == "__main__":
    _code = 2
    try:
        _code = main()
    except SystemExit as exit_error:
        _code = exit_error.code if isinstance(exit_error.code, int) else 2
    finally:
        print(f"GLIMMER_RUN_EXIT={_code}", file=sys.stderr)
    sys.exit(_code)
