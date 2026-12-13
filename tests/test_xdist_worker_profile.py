"""`scripts/xdist_worker_profile.py` - the recorder and its analyzer (issue #1972).

The question that matters for a profiler is the absence-of-signal one: a
recorder that drops every record, or an analyzer that never sees idle time,
reports "perfectly balanced" in exactly the bytes a real balanced run would.
So the headline test drives a DELIBERATELY UNBALANCED run through real xdist
and requires the idle time it must contain to show up.
"""

from __future__ import annotations

import json
import os
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
SCRIPT = ROOT / "scripts" / "xdist_worker_profile.py"


def _analyze(profile: Path, *extra: str) -> subprocess.CompletedProcess:
    return subprocess.run(
        [sys.executable, str(SCRIPT), "analyze", str(profile), *extra],
        capture_output=True, text=True, timeout=60,
    )


def _write(path: Path, records: list[dict]) -> Path:
    path.write_text("".join(json.dumps(r) + "\n" for r in records), encoding="utf-8")
    return path


def _phase(node: str, worker: str, start: float, stop: float) -> dict:
    return {"kind": "phase", "node": node, "when": "call", "worker": worker,
            "start": start, "stop": stop, "outcome": "passed"}


# --------------------------------------------------------------------------- #
# The negative control: a real, unbalanced xdist run must show its idle time
# --------------------------------------------------------------------------- #
def test_an_unbalanced_real_xdist_run_shows_drain_idle(tmp_path: Path) -> None:
    """One 2 s test and four instant ones under `-n 2 --dist load`.

    Whichever worker gets the slow test finishes ~2 s after the other, so the
    other worker MUST show roughly that much drain. A recorder that captured
    nothing, or an analyzer that summed the wrong thing, reports ~0 here.
    """
    suite = tmp_path / "suite"
    suite.mkdir()
    (suite / "test_unbalanced.py").write_text(
        "import time\n"
        "def test_slow():\n    time.sleep(2.0)\n"
        + "".join(f"def test_fast_{i}():\n    pass\n" for i in range(4)),
        encoding="utf-8",
    )
    profile = tmp_path / "profile.jsonl"
    env = dict(os.environ, PYTHONPATH=str(ROOT / "scripts"))
    run = subprocess.run(
        [sys.executable, "-m", "pytest", "-q", "-n", "2", "--dist", "load",
         "-p", "no:cacheprovider", "-p", "xdist_worker_profile",
         f"--xdist-profile={profile}", "--rootdir", str(suite), str(suite)],
        capture_output=True, text=True, timeout=120, cwd=suite, env=env,
    )
    assert run.returncode == 0, run.stdout + run.stderr

    result = _analyze(profile, "--json")
    assert result.returncode == 0, result.stderr
    data = json.loads(result.stdout)
    assert data["tests"] == 5, f"the recorder lost tests: {data}"
    assert data["workers"] == 2, data
    assert data["dist"] == "load"
    assert data["drain_window"] >= 1.0, (
        f"an unbalanced run reported a drain window of {data['drain_window']} s; "
        f"the fast worker idled ~2 s while the slow test ran, so the profiler is "
        f"blind to the very idle time it exists to measure: {data}"
    )
    assert max(r["drain"] for r in data["per_worker"].values()) >= 1.0, data


def test_workers_write_nothing_and_a_plain_run_records_main(tmp_path: Path) -> None:
    """Without xdist the controller is the only process, named `main`."""
    suite = tmp_path / "suite"
    suite.mkdir()
    (suite / "test_one.py").write_text("def test_a():\n    pass\n", encoding="utf-8")
    profile = tmp_path / "p.jsonl"
    env = dict(os.environ, PYTHONPATH=str(ROOT / "scripts"))
    run = subprocess.run(
        [sys.executable, "-m", "pytest", "-q", "-p", "no:cacheprovider",
         "-p", "xdist_worker_profile", f"--xdist-profile={profile}",
         "--rootdir", str(suite), str(suite)],
        capture_output=True, text=True, timeout=120, cwd=suite, env=env,
    )
    assert run.returncode == 0, run.stdout + run.stderr
    phases = [json.loads(line) for line in profile.read_text().splitlines()
              if json.loads(line)["kind"] == "phase"]
    assert {p["worker"] for p in phases} == {"main"}
    assert {p["when"] for p in phases} == {"setup", "call", "teardown"}


# --------------------------------------------------------------------------- #
# The arithmetic, on synthetic profiles
# --------------------------------------------------------------------------- #
def test_analyze_splits_startup_busy_gaps_and_drain(tmp_path: Path) -> None:
    profile = _write(tmp_path / "p.jsonl", [
        {"kind": "session_start", "t": 100.0, "dist": "load", "numprocesses": 2},
        _phase("t::a", "gw0", 101.0, 104.0),
        _phase("t::b", "gw0", 105.0, 106.0),   # 1 s gap on gw0
        _phase("t::c", "gw1", 102.0, 110.0),
        {"kind": "session_end", "t": 110.0, "exitstatus": 0},
    ])
    data = json.loads(_analyze(profile, "--json").stdout)
    gw0, gw1 = data["per_worker"]["gw0"], data["per_worker"]["gw1"]
    assert gw0 == {"tests": 2, "startup": 1.0, "busy": 4.0, "gaps": 1.0, "drain": 4.0}
    assert gw1 == {"tests": 1, "startup": 2.0, "busy": 8.0, "gaps": 0.0, "drain": 0.0}
    assert data["wall"] == 10.0
    assert data["capacity"] == 20.0
    assert data["utilisation"] == 0.6
    assert data["drain_window"] == 4.0


@pytest.mark.parametrize(
    ("records", "needle"),
    [
        ([], "no session_start"),
        ([{"kind": "session_start", "t": 1.0}, _phase("t::a", "gw0", 1, 2)], "no session_end"),
        ([{"kind": "session_start", "t": 1.0}, {"kind": "session_end", "t": 2.0}], "zero phases"),
    ],
)
def test_an_incomplete_profile_is_unknown_never_zero_idle(
    tmp_path: Path, records: list[dict], needle: str
) -> None:
    result = _analyze(_write(tmp_path / "p.jsonl", records))
    assert result.returncode == 2, result.stdout
    assert needle in result.stderr
    assert "unknown is not zero idle" in result.stderr


def test_a_missing_or_corrupt_profile_is_unknown(tmp_path: Path) -> None:
    assert _analyze(tmp_path / "absent.jsonl").returncode == 2
    bad = tmp_path / "bad.jsonl"
    bad.write_text("{not json\n", encoding="utf-8")
    result = _analyze(bad)
    assert result.returncode == 2
    assert "not JSON" in result.stderr
