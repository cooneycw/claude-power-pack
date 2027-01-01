#!/usr/bin/env python3
"""glimmer-run.py - read-only Glimmer second opinions for /glimmer:ask and /glimmer:code_review (#2255).

    glimmer-run.py ask         --output PACKET [--root DIR] [--effort LEVEL] < question
    glimmer-run.py code-review --output PACKET [--root DIR] [--base REF] [--effort LEVEL] < context
    glimmer-run.py validate    --input PACKET

The endpoint comes from GLIMMER_BASE_URL and must be a loopback address unless
--allow-non-loopback is passed. The session's ANTHROPIC_BASE_URL is never read.

Exit 0: answered, packet written outside the checkout (mode 0600).
Exit 3: refused; the first line names the refusal. Nothing is claimed.
Exit 2: usage error.

Runs from a CPP checkout: it imports lib/glimmer_run.py and lib/claude_run.py
from beside itself. Installing it elsewhere is #2259.
"""
#: NEGATIVE-CONTROL: controls/glimmer-run
from __future__ import annotations

import argparse
import sys
from pathlib import Path

sys.dont_write_bytecode = True

ROOT = Path(__file__).resolve().parent.parent
MAX_STDIN_BYTES = 1_000_000


def _load():
    if str(ROOT) not in sys.path:
        sys.path.insert(0, str(ROOT))
    from lib import glimmer_run

    return glimmer_run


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
    validate = sub.add_parser("validate", allow_abbrev=False)
    validate.add_argument("--input", required=True, help="packet file to check")
    return parser


def _read_prompt() -> str:
    data = sys.stdin.buffer.read(MAX_STDIN_BYTES + 1)
    if len(data) > MAX_STDIN_BYTES:
        raise ValueError("the prompt on stdin is too large")
    return data.decode("utf-8")


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    try:
        glimmer = _load()
    except ImportError as error:
        print(f"GLIMMER_RUN: refused (unavailable: cannot load the runner library: {error.name})")
        return 3
    try:
        if args.command == "validate":
            packet = glimmer.strict_json_loads(Path(args.input).read_text(encoding="utf-8"))
            glimmer.validate_packet(packet)
            # Both values were just checked against a closed vocabulary and a plain-identifier pattern.
            print(f"GLIMMER_RUN: valid ({packet['command']}, model {packet['model']['requested']})")
            return 0
        root = Path(args.root)
        output = Path(args.output)
        plan = glimmer.GlimmerPlan(
            command=args.command,
            root=root,
            prompt_text=_read_prompt(),
            base=getattr(args, "base", None),
            model=args.model,
            effort=args.effort,
            timeout=glimmer.parse_timeout(args.timeout),
            preflight_timeout=glimmer.parse_preflight_timeout(args.preflight_timeout),
            allow_non_loopback=args.allow_non_loopback,
        )
        # Refuse a bad --output before anything is sent to the model.
        glimmer.check_output(output, glimmer.repo_root(root))
        packet = glimmer.run(plan)
        written = glimmer.write_packet(packet, output, glimmer.repo_root(root))
    except glimmer.Refused as error:
        print(f"GLIMMER_RUN: refused ({error})")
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
