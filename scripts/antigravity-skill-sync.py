#!/usr/bin/env python3
#: HOST-SURFACE: none - builds to --output-root or checks read-only; host writes use scripts/cpp-host-update.py
"""Build/check self-contained topic and command copies in an explicit generated directory."""
#: NEGATIVE-CONTROL: controls/antigravity-skill-build
#: NEGATIVE-CONTROL: controls/antigravity-command-skill-build
from __future__ import annotations

import argparse
import importlib.util
import json
import os
import stat
import sys
import tempfile
from dataclasses import asdict, replace
from pathlib import Path
from typing import Any

sys.dont_write_bytecode = True
_CPP_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(_CPP_ROOT))

from lib.antigravity_skills import BuildAdapter, coverage  # noqa: E402
from lib.host_update.antigravity import AntigravityAdapter  # noqa: E402
from lib.host_update.driver import _source_git, run  # noqa: E402
from lib.host_update.models import Action, AdapterResult, Inspection, Request, Revision, RunReport, State  # noqa: E402

_AGY_MANAGED_STEPS = frozenset({"agy-skills", "agy-global-rules", "agy-second-opinion", "agy-playwright"})
_MAX_RECEIPT_BYTES = 1024 * 1024
_DIR_NOFOLLOW = os.O_RDONLY | os.O_DIRECTORY | getattr(os, "O_NOFOLLOW", 0)
_FILE_NOFOLLOW = os.O_RDONLY | os.O_NONBLOCK | getattr(os, "O_NOFOLLOW", 0)


def _read_project_receipt_bounded(project_dir: Path) -> tuple[str, str | None, str]:
    """Read .claude/cpp-install.json with O_NOFOLLOW | O_NONBLOCK, S_ISREG, and a 1 MiB cap."""
    try:
        proj_fd = os.open(str(project_dir), os.O_RDONLY | os.O_DIRECTORY)
    except OSError as exc:
        return "error", None, f"cannot open project directory: {exc}"
    claude_fd: int | None = None
    try:
        try:
            claude_fd = os.open(".claude", _DIR_NOFOLLOW, dir_fd=proj_fd)
        except FileNotFoundError:
            return "absent", None, "no project install receipt"
        except OSError as exc:
            return "error", None, f"cannot safely open .claude directory: {exc}"
    finally:
        os.close(proj_fd)

    file_fd: int | None = None
    try:
        try:
            file_fd = os.open("cpp-install.json", _FILE_NOFOLLOW, dir_fd=claude_fd)
        except FileNotFoundError:
            return "absent", None, "no project install receipt"
        except OSError as exc:
            return "error", None, f"cannot safely open project install receipt: {exc}"
        try:
            info = os.fstat(file_fd)
            if not stat.S_ISREG(info.st_mode):
                return "error", None, "project install receipt is not a regular file"
            if info.st_size > _MAX_RECEIPT_BYTES:
                return "error", None, f"project install receipt exceeds {_MAX_RECEIPT_BYTES} bytes"
            with os.fdopen(file_fd, "rb", closefd=False) as handle:
                raw_bytes = handle.read(_MAX_RECEIPT_BYTES + 1)
            if len(raw_bytes) > _MAX_RECEIPT_BYTES:
                return "error", None, f"project install receipt exceeds {_MAX_RECEIPT_BYTES} bytes"
            return "ok", raw_bytes.decode("utf-8"), ""
        except (OSError, UnicodeDecodeError) as exc:
            return "error", None, f"project install receipt unreadable: {exc}"
        finally:
            if file_fd is not None:
                os.close(file_fd)
    finally:
        os.close(claude_fd)


def _load_receipt_module() -> Any:
    """Load scripts/cpp-install-receipt.py strictly by absolute CPP_DIR path, never sys.path or cwd."""
    receipt_script = Path(__file__).resolve().parent / "cpp-install-receipt.py"
    spec = importlib.util.spec_from_file_location("_cpp_install_receipt_authoritative", receipt_script)
    if spec is None or spec.loader is None:
        raise RuntimeError(f"cannot load receipt helper at {receipt_script}")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def _str_list(obj: object, key: str) -> list[str]:
    if not isinstance(obj, dict):
        return []
    val = obj.get(key)
    if isinstance(val, list) and all(isinstance(x, str) for x in val):
        return val
    return []


def _receipt_selects_antigravity(raw: object) -> bool:
    if not isinstance(raw, dict):
        return False
    selected = raw.get("selected")
    capabilities = raw.get("capabilities")
    names = {
        item
        for seq in (
            _str_list(selected, "capabilities"),
            _str_list(selected, "requested"),
            _str_list(capabilities, "resolved"),
            _str_list(capabilities, "requested"),
        )
        for item in seq
    }
    return "antigravity" in names


def _reject_json_constant(token: str) -> Any:
    raise ValueError(f"non-standard JSON constant {token!r}")


def _resolve_agy_drift_selection(project_dir: Path, home: Path) -> tuple[str, str, int]:
    """Compute /cpp:status Step 8b AGY_SELECTED (yes|auto|no|unknown) without writing anything."""
    status, raw_text, detail = _read_project_receipt_bounded(project_dir)
    if status == "absent":
        return "auto", detail, 0
    if status != "ok" or raw_text is None:
        return "unknown", detail, 4

    try:
        raw = json.loads(raw_text, parse_constant=_reject_json_constant)
    except (ValueError, RecursionError):
        return "unknown", "project install receipt is not valid JSON", 4

    if not isinstance(raw, dict):
        return "unknown", "project install receipt root is not a JSON object", 4

    if not _receipt_selects_antigravity(raw):
        return "auto", "antigravity not selected in project receipt", 0

    try:
        receipt_mod = _load_receipt_module()
    except Exception as exc:
        return "unknown", f"authoritative receipt reader unavailable: {exc}", 4

    try:
        validated = receipt_mod.validate(raw)
    except (ValueError, TypeError, KeyError):
        return "yes", "antigravity selected in partial or unvalidated project receipt", 0

    absent_caps = set(receipt_mod.absent_capabilities(validated))
    managed_installed = any(
        step.get("step") in _AGY_MANAGED_STEPS and step.get("outcome") in {"installed", "already"}
        for step in validated.get("steps", [])
    )
    if "antigravity" not in absent_caps or managed_installed:
        return "yes", "antigravity selected or managed in project receipt", 0

    from lib.host_update.antigravity import inspect_home_ownership

    ownership = inspect_home_ownership(home)
    if ownership.state == "unknown":
        detail = "; ".join(ownership.unknowns) or "shared HOME ownership unexaminable"
        return "unknown", detail, 4
    if ownership.state == "owned":
        ev = ", ".join(ownership.evidence)
        return "auto", f"shared HOME carries CPP Antigravity ownership ({ev})", 0
    return "no", "receipt confirms absent agy with no CPP ownership in HOME", 0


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
    mode.add_argument("--drift-selection", action="store_true")
    parser.add_argument("--source-root", type=Path, default=_CPP_ROOT)
    parser.add_argument("--project-dir", type=Path, default=Path.cwd())
    parser.add_argument("--revision")
    parser.add_argument("--output-root", type=Path)
    parser.add_argument("--home", type=Path, default=Path.home())
    parser.add_argument("--selected", choices=("auto", "yes", "no", "unknown"), default="auto")
    parser.add_argument("--json", action="store_true")
    args = parser.parse_args(argv)
    if args.drift_selection:
        if args.output_root is not None:
            parser.error("--output-root cannot be combined with --drift-selection")
        selection, reason, code = _resolve_agy_drift_selection(args.project_dir, args.home)
        if args.json:
            print(json.dumps({"selection": selection, "reason": reason, "exit_code": code}, sort_keys=True))
        else:
            print(f"AGY_DRIFT_SELECTION: {selection}")
            print(f"AGY_DRIFT_SELECTION_REASON: {reason.replace(chr(10), ' ')}")
        return code
    if args.host_check and args.output_root is not None:
        parser.error("--output-root cannot be combined with --host-check")
    if args.host_check:
        if args.selected == "unknown":
            reason = (
                "Antigravity selection/ownership is unknown (--selected unknown); "
                "refusing to classify as absent or not-applicable"
            )
            inspection = Inspection(State.UNKNOWN, reason=reason)
            rev = args.revision or "unavailable"
            row = AdapterResult(
                harness="antigravity",
                revision=rev,
                selected=True,
                selection_evidence=(),
                before=inspection,
                action=Action.NOT_ATTEMPTED,
                after=inspection,
                exit_code=4,
                reason=reason,
            )
            report = RunReport(rev, (row,), 4, coverage="antigravity-host-unexamined")
            print("AGY_SKILLS: unknown", file=sys.stderr)
            if args.json:
                print(json.dumps(asdict(report), sort_keys=True, indent=2))
            else:
                print(f"{row.harness}: {row.after.state}; expected={row.after.expected_packages}; {row.reason}")
            return 4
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
