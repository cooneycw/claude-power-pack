"""A fixture gate's own scratch parent and budget (issue #2073).

The finish gate's free-space floor (scripts/gate-tmp.sh, #2048) charges every
LIVE gate root under the same parent - the gate's TMPDIR, else /tmp. A fixture
gate that inherits the shared /tmp is therefore charged for every real gate and
every parallel fixture running on the host at that moment, and a no-op test's
verdict turns on host free space. #2073 saw 63 and then 58 such failures.

``fixture_gate_tmp`` gives ONE gate call a fresh private parent (mode 0700,
nothing else can create a root in it) and the small budget, so the floor stays
active - still read, still printed - but sees only the gate under test. The
production floor is unchanged: a real gate still starts from the caller's
TMPDIR and is charged every neighbour.
"""

from __future__ import annotations

import atexit
import os
import shutil
import tempfile
from pathlib import Path

#: The budget a fixture gate is charged: the gate under test writes kilobytes.
FIXTURE_BUDGET = {"CPP_GATE_TMP_BUDGET_GIB": "1", "CPP_GATE_TMP_INODE_BUDGET": "1000"}

_SESSION: str | None = None


def _session_dir() -> str:
    """One directory per test process, removed when the process exits. Short
    names: the gate's root lands two levels below it."""
    global _SESSION
    if _SESSION is None or not os.path.isdir(_SESSION):
        _SESSION = tempfile.mkdtemp(prefix="gf")
        atexit.register(shutil.rmtree, _SESSION, True)
    return _SESSION


def fixture_gate_tmp(base: Path | str | None = None) -> dict[str, str]:
    """TMPDIR set to a fresh 0700 parent under ``base`` (default: this process's
    session directory), plus the fixture budget. Call it once per gate run."""
    parent = tempfile.mkdtemp(prefix="g", dir=str(base) if base is not None else _session_dir())
    os.chmod(parent, 0o700)
    return {"TMPDIR": parent, **FIXTURE_BUDGET}
