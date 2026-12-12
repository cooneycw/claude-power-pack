#!/usr/bin/env python3
"""Run a read-only Claude child through the session's own gateway (#2036).

The authenticated receipt endpoint awaits committed producer qualification.
Absent upstream evidence fails closed. Validation of a retained packet checks
shape only; receipt WRITE re-fetches the gateway's own-session evidence.
"""

#: NEGATIVE-CONTROL: controls/copilot-run

from __future__ import annotations

import argparse
import importlib.util
import json
import os
import subprocess
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import lib.copilot as copilot  # noqa: E402


def receipt_helper():
    source = Path(__file__).resolve().with_name("counter-model-receipt.py")
    spec = importlib.util.spec_from_file_location("copilot_receipt", source)
    if spec is None or spec.loader is None:
        raise copilot.CopilotUnavailable("paired receipt helper unavailable")
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


def write_packet(output: Path, packet: dict) -> None:
    temporary = None
    try:
        with tempfile.NamedTemporaryFile(mode="w", encoding="utf-8", dir=output.parent, delete=False) as stream:
            temporary = Path(stream.name)
            json.dump(packet, stream, indent=2)
            stream.write("\n")
        os.link(temporary, output)
    finally:
        if temporary is not None:
            temporary.unlink(missing_ok=True)


def validate_packet(path: Path) -> int:
    """Only a refusal the identity checks RAISED is BAD (exit 3).

    Anything else - a KeyError, TypeError or unreadable input - is ERROR
    (exit 4). Mapping every exception to "no receipt claimed" let a planted
    case read as refused after the guard it names was deleted, because the
    input then crashed further on instead (#2036 review, ask 3).
    """
    try:
        value = json.loads(path.read_text())
        copilot.gateway_identity(value["gateway_evidence"], value["run_id"], value["requested_model"],
                                 value["gateway_status_before"])
    except copilot.CopilotUnavailable:
        print("COPILOT_RUN: unavailable; upstream identity or read-only evidence unavailable; no receipt claimed",
              file=sys.stderr)
        return 3
    except Exception as error:  # every non-refusal is an ERROR verdict, by design
        print(f"COPILOT_RUN: error; validation did not complete ({type(error).__name__}); no verdict",
              file=sys.stderr)
        return 4
    print("COPILOT_RUN: retained gateway evidence structurally valid; not reauthenticated")
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="verb", required=True)
    for verb in ("ask", "code-review"):
        run = sub.add_parser(verb)
        run.add_argument("--model", required=True)
        run.add_argument("--root", type=Path, default=Path.cwd())
        run.add_argument("--output", type=Path, required=True)
        if verb == "code-review":
            run.add_argument("--base", default="origin/main")
    validate = sub.add_parser("validate")
    validate.add_argument("--input", type=Path, required=True)
    args = parser.parse_args(argv)
    try:
        if args.verb == "validate":
            return validate_packet(args.input)
        root = Path(copilot.git(args.root, "rev-parse", "--show-toplevel").decode().strip()).resolve()
        output = args.output.absolute()
        if output.exists() or output.is_symlink() or root in output.resolve().parents or output.resolve() == root:
            raise copilot.CopilotUnavailable("output must be a new file outside the reviewed checkout")
        if not output.parent.is_dir():
            raise copilot.CopilotUnavailable("output parent directory unavailable")
        prompt = sys.stdin.read()
        if not prompt.strip():
            raise copilot.CopilotUnavailable("question or review instructions required on stdin")
        helper = receipt_helper() if args.verb == "code-review" else None
        observation = None
        patch = None
        if helper is not None:
            # Paired receipt APIs resolve Git in cwd; no caller-owned config is
            # passed to the child, whose cwd is its private read-only snapshot.
            os.chdir(root)
            before = helper.review_tree_state(root)
            if not before["clean"]:
                raise copilot.CopilotUnavailable("commit source changes before a receipt-bound review")
            artifact, patch = helper._git_artifact(args.base, before["head"])
            prompt = (
                f"Review the full read-only committed tree at {before['head']}, focusing on this change.\n"
                "Use only Read, Grep and Glob. Report actionable defects under ## Findings, or state None.\n"
                + prompt + "\n<cpp-review-patch>\n" + patch.decode() + "</cpp-review-patch>\n"
            )
        result = copilot.run_with_evidence(root, prompt, args.model, dict(os.environ))
        result["verb"] = args.verb
        if helper is not None:
            assert patch is not None
            observation = {"version": 1, "before": before, "after": helper.review_tree_state(root),
                           "measurements": helper.measured_review_labels("full", "unverified")}
            problems = helper.review_tree_problems(observation)
            if problems:
                raise copilot.CopilotUnavailable("reviewed source changed during child review")
            artifact["method"] = "read-only-snapshot"
            artifact["snapshot_sha256"] = result["snapshot_sha256"]
            artifact["tree_observation"] = observation
            result["reviewed_artifact"] = artifact
            result["review_patch"] = patch.decode()
        write_packet(output, result)
        print(f"COPILOT_RUN: ran; evidence retained at {output}")
        return 0
    except (copilot.CopilotUnavailable, OSError, ValueError, KeyError, TypeError, subprocess.SubprocessError):
        print("COPILOT_RUN: unavailable; upstream identity or read-only evidence unavailable; no receipt claimed",
              file=sys.stderr)
        return 3


if __name__ == "__main__":
    raise SystemExit(main())
