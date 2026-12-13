#!/usr/bin/env python3
"""Per-worker busy and idle time for an xdist run (issue #1972).

WHY. CPP's CI suite spent 386-597 s on its final 3% of progress. That is a
long tail, and it MIGHT mean workers sit idle while one drains a long queue -
which `--dist worksteal` would shorten - or it might mean the last tests are
simply slow, which no scheduler fixes. A progress bar cannot tell those apart.
This records, for every test phase, which worker ran it and when, so the tail
can be split into "a worker was idle" and "every worker was busy".

TWO HALVES, ONE FILE (the underscore name is required: pytest's `-p` imports a
plugin by module name, and a hyphenated file cannot be imported):

  plugin   PYTHONPATH=scripts pytest -n 4 -p xdist_worker_profile \
               --xdist-profile=<out.jsonl> ...
           Controller-side only. Workers load the module too (xdist forwards
           `-p`), and write nothing. One JSON line per test phase:
           {"kind":"phase","node","when","worker","start","stop","outcome"},
           bracketed by {"kind":"session_start",...} and
           {"kind":"session_end",...}. `start`/`stop` are the worker's own
           wall-clock stamps from the TestReport (pytest >= 7), so they share
           a clock with the controller only on one host - which is the only
           place this is used.

  analyze  python3 scripts/xdist_worker_profile.py analyze <out.jsonl> [--json]
           Per worker:
             startup  session start -> its first phase (spawn + collection)
             busy     summed phase durations
             gaps     idle between its first phase and its last
             drain    its last phase -> session end: the worker had nothing
                      left to do while the run was still going
           Overall: wall, worker-seconds of capacity, utilisation, and the
           DRAIN WINDOW - first worker finished -> last worker finished. A
           drain window that is a large share of the tail is the case
           worksteal can help; a small one says the tail is the tests.

CONTRACT (analyze)
  exit 0  the profile was complete and is reported
  exit 2  UNKNOWN - missing or unparseable file, no session_end (the run did
          not finish, so its idle time is not knowable), or zero phases.
          NOT a measurement of zero idle: a broken recorder's zeros look
          exactly like a perfectly balanced run's.

This is a RECORDER, not a gate (controls/census.md, Excluded): the accounting
verdict a benchmark arm must meet is `pytest-parallel-differential.py`'s.
"""

from __future__ import annotations

import argparse
import json
import sys
import time
from pathlib import Path
from typing import Any


# --------------------------------------------------------------------------- #
# plugin half
# --------------------------------------------------------------------------- #
def pytest_addoption(parser: Any) -> None:
    parser.addoption(
        "--xdist-profile",
        dest="xdist_profile",
        default=None,
        help="write per-phase worker/start/stop records as JSONL (issue #1972)",
    )


class _Recorder:
    def __init__(self, path: Path, config: Any) -> None:
        self._fh = path.open("w", encoding="utf-8")
        self._config = config

    def _write(self, record: dict[str, Any]) -> None:
        self._fh.write(json.dumps(record, sort_keys=True) + "\n")
        self._fh.flush()

    def pytest_sessionstart(self, session: Any) -> None:
        opt = self._config.option
        self._write({
            "kind": "session_start",
            "t": time.time(),
            "dist": getattr(opt, "dist", None),
            "numprocesses": getattr(opt, "numprocesses", None),
        })

    def pytest_runtest_logreport(self, report: Any) -> None:
        node = getattr(report, "node", None)
        worker = getattr(getattr(node, "gateway", None), "id", None) or "main"
        start, stop = getattr(report, "start", None), getattr(report, "stop", None)
        if start is None or stop is None:
            return
        self._write({
            "kind": "phase",
            "node": report.nodeid,
            "when": report.when,
            "worker": worker,
            "start": start,
            "stop": stop,
            "outcome": report.outcome,
        })

    def pytest_sessionfinish(self, session: Any, exitstatus: int) -> None:
        self._write({"kind": "session_end", "t": time.time(), "exitstatus": int(exitstatus)})
        self._fh.close()


def pytest_configure(config: Any) -> None:
    path = config.getoption("xdist_profile", None)
    if not path or hasattr(config, "workerinput"):
        return
    config.pluginmanager.register(_Recorder(Path(path), config), "xdist-worker-profile-recorder")


# --------------------------------------------------------------------------- #
# analyze half
# --------------------------------------------------------------------------- #
class Unknown(Exception):
    """The profile cannot be read as a complete run. Never zero idle."""


def load(path: Path) -> tuple[dict[str, Any], dict[str, Any], list[dict[str, Any]]]:
    if not path.is_file():
        raise Unknown(f"{path} does not exist")
    start: dict[str, Any] | None = None
    end: dict[str, Any] | None = None
    phases: list[dict[str, Any]] = []
    for lineno, line in enumerate(path.read_text(encoding="utf-8").splitlines(), 1):
        if not line.strip():
            continue
        try:
            rec = json.loads(line)
        except json.JSONDecodeError as exc:
            raise Unknown(f"{path}:{lineno} is not JSON: {exc}") from exc
        kind = rec.get("kind")
        if kind == "session_start":
            start = rec
        elif kind == "session_end":
            end = rec
        elif kind == "phase":
            phases.append(rec)
    if start is None:
        raise Unknown(f"{path} has no session_start record")
    if end is None:
        raise Unknown(f"{path} has no session_end record; the run did not finish, so its idle time is not knowable")
    if not phases:
        raise Unknown(f"{path} carries zero phases; 0 recorded is not 0 idle")
    return start, end, phases


def analyze(start: dict[str, Any], end: dict[str, Any], phases: list[dict[str, Any]]) -> dict[str, Any]:
    t0, t1 = float(start["t"]), float(end["t"])
    wall = t1 - t0
    workers: dict[str, dict[str, Any]] = {}
    for ph in phases:
        w = workers.setdefault(ph["worker"], {"busy": 0.0, "first": None, "last": None, "nodes": set()})
        s, e = float(ph["start"]), float(ph["stop"])
        w["busy"] += max(0.0, e - s)
        w["first"] = s if w["first"] is None else min(w["first"], s)
        w["last"] = e if w["last"] is None else max(w["last"], e)
        w["nodes"].add(ph["node"])
    rows = {}
    for name, w in sorted(workers.items()):
        span = w["last"] - w["first"]
        rows[name] = {
            "tests": len(w["nodes"]),
            "startup": round(w["first"] - t0, 3),
            "busy": round(w["busy"], 3),
            "gaps": round(max(0.0, span - w["busy"]), 3),
            "drain": round(max(0.0, t1 - w["last"]), 3),
        }
    lasts = [w["last"] for w in workers.values()]
    busy_total = sum(w["busy"] for w in workers.values())
    capacity = wall * len(workers)
    return {
        "dist": start.get("dist"),
        "numprocesses": start.get("numprocesses"),
        "exitstatus": end.get("exitstatus"),
        "wall": round(wall, 3),
        "workers": len(workers),
        "tests": len({ph["node"] for ph in phases}),
        "busy_total": round(busy_total, 3),
        "capacity": round(capacity, 3),
        "utilisation": round(busy_total / capacity, 4) if capacity > 0 else None,
        "drain_window": round(max(lasts) - min(lasts), 3),
        "drain_total": round(sum(r["drain"] for r in rows.values()), 3),
        "per_worker": rows,
    }


def _print(result: dict[str, Any]) -> None:
    for key in ("dist", "numprocesses", "exitstatus", "wall", "workers", "tests",
                "busy_total", "capacity", "utilisation", "drain_window", "drain_total"):
        print(f"XDIST_PROFILE_{key.upper()}: {result[key]}")
    print(f"{'worker':<8} {'tests':>6} {'startup':>9} {'busy':>10} {'gaps':>9} {'drain':>9}")
    for name, r in result["per_worker"].items():
        print(f"{name:<8} {r['tests']:>6} {r['startup']:>9.1f} {r['busy']:>10.1f} {r['gaps']:>9.1f} {r['drain']:>9.1f}")


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    sub = parser.add_subparsers(dest="cmd", required=True)
    a = sub.add_parser("analyze", help="report per-worker busy/idle from a profile")
    a.add_argument("profile", type=Path)
    a.add_argument("--json", action="store_true", help="print the result as JSON")
    args = parser.parse_args(argv)
    try:
        result = analyze(*load(args.profile))
    except Unknown as exc:
        print(f"XDIST_PROFILE: unknown - {exc}", file=sys.stderr)
        print("XDIST_PROFILE: unknown is not zero idle.", file=sys.stderr)
        return 2
    if args.json:
        print(json.dumps(result, indent=2, sort_keys=True))
    else:
        _print(result)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
