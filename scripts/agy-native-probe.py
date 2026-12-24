#!/usr/bin/env python3
"""Default-refusing entry for a native AGY probe (#1889 B2b-2a, B2b-2b).

Every native AGY step (version, help, login, dedicated file-token setup, the
skill run) must pass a structured ruling record first, in both
authentication lanes. ``check`` validates the record offline. ``run`` also
verifies, through GitHub, that the cited comment is a current owner-account
ruling restating the record (lib/host_update/probe_ruling.py), then re-reads
the record, clock and executing head immediately before the callback.

B2b-2b registers measured callbacks for the ambient-session lane only:
version, help and skill-run (lib/host_update/probe_native.py). login and the
dedicated setup stay unregistered and report unknown.

Verdict lines:
  AGY_PROBE_GATE: authorized - <what was checked> (<reference>)   exit 0
  AGY_PROBE_GATE: refused - <reason>                              exit 1
  AGY_PROBE_GATE: unknown - <reason>                              exit 4
``run`` prints exactly ONE gate line, from the final decision taken just
before launch, then ``AGY_PROBE: ran <op> - <facts>`` (exit 0) or
``AGY_PROBE: failed - <reason>`` (exit 1).

``--head`` and ``--now`` are fixture inputs for ``check`` only. ``run`` refuses
them. ``run`` also refuses when any of its own files (GATE_PATHS) differs from
HEAD's blob, or when HEAD is not this CPP checkout's own.
"""
#: NEGATIVE-CONTROL: controls/agy-native-probe-gate
#: HOST-SURFACE: note - check reads only the --ruling file and git; no HOME or credential access (audited test)
#: HOST-SURFACE: note - run launches agy (ambient sign-in) and reads one installed AGY SKILL.md; no credential file

from __future__ import annotations

import argparse
import json
import os
import shutil
import subprocess
import sys
from collections.abc import Callable, Mapping
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
sys.dont_write_bytecode = True

from lib.host_update import probe_native, probe_ruling  # noqa: E402
from lib.host_update.probe_authority import (  # noqa: E402
    LANES,
    OPERATIONS,
    Binding,
    Decision,
    Verdict,
    decide,
    invoke,
)

# Real native callbacks, keyed by (lane, operation). Only measured argv is
# registered; an authorized step without one reports unknown.
NATIVE_CALLBACKS: Mapping[tuple[str, str], Callable[[Binding], Any]] = probe_native.CALLBACKS
# The files whose bytes ARE the gate and its native steps: run refuses unless
# each one's bytes equal HEAD's blob for that path (item 3). Neighbouring
# adapters in lib/host_update are deliberately not listed.
GATE_PATHS = ("scripts/agy-native-probe.py", "lib/agy_run.py", "lib/source_fingerprint.py",
              "lib/host_update/__init__.py", "lib/host_update/probe_authority.py",
              "lib/host_update/probe_ruling.py", "lib/host_update/probe_native.py")


def _git(*args: str) -> subprocess.CompletedProcess | None:
    git = shutil.which("git")
    if git is None:
        return None
    env = {key: value for key, value in os.environ.items() if not key.startswith("GIT_")}
    try:
        return subprocess.run([git, "-C", str(ROOT), *args], capture_output=True, text=True,
                              timeout=10, check=False, env=env)
    except (OSError, subprocess.SubprocessError):
        return None


def code_head() -> str | None:
    """Full HEAD of THIS checkout; inherited GIT_* overrides are dropped.

    The checkout's top level must be ROOT itself, so a copy of the script
    inside some other repository never borrows that repository's HEAD.
    """
    top = _git("rev-parse", "--show-toplevel")
    if top is None or top.returncode != 0:
        return None
    if Path(top.stdout.strip()).resolve() != ROOT:
        return None
    result = _git("rev-parse", "--verify", "HEAD^{commit}")
    if result is None or result.returncode != 0:
        return None
    head = result.stdout.strip()
    return head or None


def gate_code_state() -> Decision | None:
    """None when every gate file's bytes equal HEAD's blob; otherwise why not.

    Bytes are compared directly with ``git cat-file`` output, so index flags
    such as assume-unchanged or skip-worktree cannot hide a change.
    """
    for relative in GATE_PATHS:
        blob = _git_bytes("cat-file", "blob", f"HEAD:{relative}")
        if blob is None:
            return Decision(Verdict.UNKNOWN, "gate code state unreadable (no HEAD blob for a gate file)")
        try:
            current = (ROOT / relative).read_bytes()
        except OSError:
            return Decision(Verdict.REFUSED, f"gate code differs from HEAD ({relative} unreadable)")
        if current != blob:
            return Decision(Verdict.REFUSED, f"gate code differs from HEAD ({relative})")
    return None


def _git_bytes(*args: str) -> bytes | None:
    git = shutil.which("git")
    if git is None:
        return None
    env = {key: value for key, value in os.environ.items() if not key.startswith("GIT_")}
    try:
        result = subprocess.run([git, "-C", str(ROOT), *args], capture_output=True, timeout=10,
                                check=False, env=env)
    except (OSError, subprocess.SubprocessError):
        return None
    return result.stdout if result.returncode == 0 else None


def utc_now() -> datetime:
    return datetime.now(timezone.utc)


def parse_now(value: str | None) -> datetime | None:
    if value is None:
        return utc_now()
    try:
        parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError:
        return None
    return parsed if parsed.tzinfo is not None else None


def one_line(text: str) -> str:
    """Escape control characters so a verdict can never span two lines."""
    return "".join(ch if ch.isprintable() else f"\\x{ord(ch):02x}" for ch in text)


class _Failed:
    """A launched step whose evidence was negative or unexaminable."""

    def __init__(self, reason: str):
        self.reason = reason


def _catching(callback: Callable[[Binding], Any]) -> Callable[[Binding], Any]:
    def wrapped(binding: Binding) -> Any:
        try:
            return callback(binding)
        except probe_native.ProbeFailed as failure:
            return _Failed(str(failure))
        except Exception as error:  # noqa: BLE001 - keep the one-verdict protocol
            # The step launched; whatever broke, report it as a failure with a
            # fixed reason (the type only), never a traceback with no verdict.
            return _Failed(f"native step raised {type(error).__name__}")
    return wrapped


def report(decision: Decision) -> int:
    if decision.authorized:
        print(one_line(f"AGY_PROBE_GATE: authorized - {decision.reason} ({decision.reference})"))
    else:
        print(one_line(f"AGY_PROBE_GATE: {decision.verdict.value} - {decision.reason}"))
    return decision.exit_code


def main(argv: list[str] | None = None,
         callbacks: Mapping[tuple[str, str], Callable[[Binding], Any]] | None = None,
         verifier: Callable[[Mapping[str, Any], Binding], Decision] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("mode", nargs="?", choices=("check", "run"), default="check",
                        help="check (default) only validates the record; run also verifies the "
                             "comment and invokes the step")
    parser.add_argument("--ruling", type=Path, help="structured ruling record (JSON)")
    parser.add_argument("--lane", required=True, help="|".join(sorted(LANES)))
    parser.add_argument("--operation", required=True, help="|".join(sorted(OPERATIONS)))
    parser.add_argument("--run", required=True, help="the run id the ruling names")
    parser.add_argument("--head", help="check only: code head to validate against (default: git HEAD of this checkout)")
    parser.add_argument("--now", help="check only: ISO 8601 instant with timezone (default: current UTC time)")
    args = parser.parse_args(argv)

    if args.mode == "run" and (args.head is not None or args.now is not None):
        return report(Decision(Verdict.REFUSED,
                               "run binds the real checkout head and clock; --head/--now are check-only"))

    head = args.head if args.head is not None else code_head()
    if head is None:
        return report(Decision(Verdict.UNKNOWN, "code head unavailable (git missing or not this CPP checkout)"))
    now = parse_now(args.now)
    if now is None:
        return report(Decision(Verdict.UNKNOWN, "--now is not an ISO 8601 instant with timezone"))
    binding = Binding(head=head, lane=args.lane, operation=args.operation, run=args.run, now=now)

    if args.mode == "check":
        return report(decide(args.ruling, binding))

    gate = decide(args.ruling, binding)
    if not gate.authorized:
        return report(gate)
    state = gate_code_state()
    if state is not None:
        return report(state)
    registry = NATIVE_CALLBACKS if callbacks is None else callbacks
    check_comment = verifier if verifier is not None else probe_ruling.verify
    # invoke() re-reads the record, clock and head immediately before the
    # callback; the ONE gate line below is that final decision (item 7).
    def head_with_clean_code() -> str | Decision | None:
        # Read at launch, AFTER the slow comment lookup: the gate files must
        # still equal HEAD's blobs then, not only before it (pass-3 F1).
        return gate_code_state() or code_head()

    decision, result = invoke(args.ruling, binding, {key: _catching(fn) for key, fn in registry.items()},
                              clock=utc_now, head=head_with_clean_code, verify=check_comment)
    code = report(decision)
    if not decision.authorized:
        return code
    if isinstance(result, _Failed):
        print(one_line(f"AGY_PROBE: failed - {result.reason}"))
        return 1
    print(one_line(f"AGY_PROBE: ran {args.operation} - {json.dumps(result, sort_keys=True, default=repr)}"))
    return 0


if __name__ == "__main__":
    sys.exit(main())
