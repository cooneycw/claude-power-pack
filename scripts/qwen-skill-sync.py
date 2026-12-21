#!/usr/bin/env python3
"""Build/check self-contained Qwen Code topic and command copies in an explicit generated directory (#2078)."""
#: NEGATIVE-CONTROL: controls/qwen-skill-build
from __future__ import annotations

import argparse
import json
import os
import sys
import tempfile
from dataclasses import asdict, replace
from pathlib import Path

sys.dont_write_bytecode = True
sys.path.insert(0, str(Path(__file__).absolute().parent.parent))

from lib.host_update.driver import _error_result, _source_git, run  # noqa: E402
from lib.host_update.models import (  # noqa: E402
    Action,
    AdapterError,
    AdapterResult,
    Inspection,
    Request,
    Revision,
    RunReport,
    State,
)
from lib.host_update.qwen import QwenAdapter  # noqa: E402
from lib.qwen_skills import BuildAdapter, coverage  # noqa: E402


def _inside_root(candidate: str, root: Path) -> bool:
    """Check physical resolution of raw path BEFORE normpath, plus lexical normalization."""
    for c_path, r_path in (
        (os.path.realpath(candidate), os.path.realpath(str(root))),
        (os.path.normpath(os.path.abspath(candidate)), os.path.normpath(os.path.abspath(str(root)))),
    ):
        try:
            if os.path.commonpath([c_path, r_path]) == r_path:
                return True
        except ValueError:
            pass
    return False


_SCRATCH_FALLBACKS: tuple[str, ...] = (os.path.join(os.sep, "tmp"), os.path.join(os.sep, "var", "tmp"))


def _isolate_scratch_tmpdir(
    home: Path, source: Path, *, fallbacks: tuple[str, ...] | None = None
) -> None:
    """Keep parser scratch directories outside the inspected Qwen root and source tree (#2078)."""
    forbidden = (home / ".qwen", source)
    candidates: list[str] = []
    for var in ("TMPDIR", "TEMP", "TMP"):
        val = os.environ.get(var)
        if val and val not in candidates:
            candidates.append(val)
    for fallback in (_SCRATCH_FALLBACKS if fallbacks is None else fallbacks):
        if fallback not in candidates:
            candidates.append(fallback)
    for cand in candidates:
        if any(_inside_root(cand, root) for root in forbidden):
            continue
        if os.path.isdir(cand) and os.access(cand, os.W_OK | os.X_OK):
            os.environ["TMPDIR"] = cand
            os.environ.pop("TEMP", None)
            os.environ.pop("TMP", None)
            tempfile.tempdir = cand
            return
    raise RuntimeError("no safe writable scratch directory outside inspected Qwen root")


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--write", action="store_true")
    mode.add_argument("--check", action="store_true")
    mode.add_argument("--host-check", action="store_true")
    parser.add_argument("--source-root", type=Path, default=Path(__file__).absolute().parent.parent)
    parser.add_argument("--revision")
    parser.add_argument("--output-root", type=Path)
    parser.add_argument("--home", type=Path, default=Path.home())
    parser.add_argument("--selected", choices=("auto", "yes", "no"), default="auto")
    parser.add_argument("--json", action="store_true")
    args = parser.parse_args(argv)
    if args.host_check and args.output_root is not None:
        parser.error("--output-root cannot be combined with --host-check")
    if args.host_check:
        selection = None if args.selected == "auto" else args.selected == "yes"
        try:
            source = args.source_root.resolve()
            revision = args.revision
            if revision is None:
                result = _source_git(
                    Revision("", source),
                    ["rev-parse", "--verify", "--end-of-options", "HEAD^{commit}"],
                )
                revision = result.stdout.decode().strip() if result.returncode == 0 else "unavailable"
            home_resolved = args.home.resolve()
            _isolate_scratch_tmpdir(home_resolved, source)
            host_adapter = QwenAdapter(home_resolved, selected=selection)
            report = run(
                [host_adapter],
                Request(Revision(revision, source), selected=selection),
                verify_only=True,
            )
            cov = coverage(host_adapter._build) if host_adapter._build else "qwen-host-unexamined"
            report = replace(report, coverage=cov)
        except Exception as exc:
            reason = f"qwen host check failed ({type(exc).__name__}: {exc})"
            inspection = Inspection(State.UNKNOWN, reason=reason)
            rev = args.revision or "unavailable"
            row = AdapterResult(
                harness="qwen",
                revision=rev,
                selected=selection is not False,
                selection_evidence=(),
                before=inspection,
                action=Action.NOT_ATTEMPTED,
                after=inspection,
                exit_code=4,
                reason=reason,
            )
            report = RunReport(rev, (row,), 4, coverage="qwen-host-unexamined")
    else:
        source = args.source_root.absolute()
        revision = args.revision
        if revision is None:
            result = _source_git(Revision("", source), ["rev-parse", "--verify", "--end-of-options", "HEAD^{commit}"])
            revision = result.stdout.decode().strip() if result.returncode == 0 else "unavailable"
        output = (args.output_root or source / "qwen/skills").absolute()
        request = Request(Revision(revision, source), selected=True)
        try:
            adapter = BuildAdapter(output)
        except AdapterError as exc:
            row = _error_result("qwen-build", request, exc)
            report = RunReport(revision, (row,), row.exit_code, coverage="qwen-build-unexamined")
        else:
            report = run([adapter], request, verify_only=not args.write)
            report = replace(report, coverage=coverage(adapter.built) if adapter.built else "qwen-build-unexamined")
    print("QWEN_SKILLS: " + {0: "current", 1: "failure", 4: "unknown", 5: "not-applicable"}[report.exit_code],
          file=sys.stderr)
    if args.json:
        print(json.dumps(asdict(report), sort_keys=True, indent=2))
    else:
        for row in report.results:
            print(f"{row.harness}: {row.after.state}; expected={row.after.expected_packages}; {row.reason}")
    return report.exit_code


if __name__ == "__main__":
    raise SystemExit(main())
