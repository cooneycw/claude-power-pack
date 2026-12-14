#!/usr/bin/env python3
#: HOST-SURFACE: none - builds to --output-root or checks read-only; host writes use scripts/cpp-host-update.py
"""Build/check self-contained topic and command copies in an explicit generated directory."""
#: NEGATIVE-CONTROL: controls/antigravity-skill-build
#: NEGATIVE-CONTROL: controls/antigravity-command-skill-build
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

from lib.antigravity_skills import BuildAdapter, coverage  # noqa: E402
from lib.host_update.antigravity import AntigravityAdapter  # noqa: E402
from lib.host_update.driver import _source_git, run  # noqa: E402
from lib.host_update.models import Action, AdapterResult, Inspection, Request, Revision, RunReport, State  # noqa: E402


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
    """Keep parser scratch directories outside the inspected AGY root and source tree (#1892).

    Selects an explicit verified scratch directory without calling tempfile.gettempdir()
    first (which can probe cwd by creating/deleting a file). Fails closed if none exists.
    """
    forbidden = (home / ".gemini", source)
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
    raise RuntimeError("no safe writable scratch directory outside inspected Antigravity root")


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
            host_adapter = AntigravityAdapter(home_resolved, selected=selection)
            report = run([host_adapter], Request(Revision(revision, source), selected=selection),
                         verify_only=True)
            cov = coverage(host_adapter._build) if host_adapter._build else "antigravity-host-unexamined"
            report = replace(report, coverage=cov)
        except Exception as exc:
            reason = f"antigravity host check failed ({type(exc).__name__}: {exc})"
            inspection = Inspection(State.UNKNOWN, reason=reason)
            rev = args.revision or "unavailable"
            row = AdapterResult(
                harness="antigravity",
                revision=rev,
                selected=selection is not False,
                selection_evidence=(),
                before=inspection,
                action=Action.NOT_ATTEMPTED,
                after=inspection,
                exit_code=4,
                reason=reason,
            )
            report = RunReport(rev, (row,), 4, coverage="antigravity-host-unexamined")
    else:
        source = args.source_root.absolute()
        revision = args.revision
        if revision is None:
            result = _source_git(Revision("", source), ["rev-parse", "--verify", "--end-of-options", "HEAD^{commit}"])
            revision = result.stdout.decode().strip() if result.returncode == 0 else "unavailable"
        output = (args.output_root or source / "antigravity/skills").absolute()
        adapter = BuildAdapter(output)
        report = run([adapter], Request(Revision(revision, source), selected=True),
                     verify_only=not args.write)
        # Claim command coverage only when commands were actually built (#2056).
        report = replace(report, coverage=coverage(adapter.built) if adapter.built else "antigravity-build-unexamined")
    print("AGY_SKILLS: " + {0: "current", 1: "failure", 4: "unknown", 5: "not-applicable"}[report.exit_code],
          file=sys.stderr)
    if args.json:
        print(json.dumps(asdict(report), sort_keys=True, indent=2))
    else:
        for row in report.results:
            print(f"{row.harness}: {row.after.state}; expected={row.after.expected_packages}; {row.reason}")
    return report.exit_code


if __name__ == "__main__":
    raise SystemExit(main())
