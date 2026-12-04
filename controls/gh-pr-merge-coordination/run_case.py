"""Stdlib-only projection of the real coordinator's pre-merge callback.

Full shell lifecycle evidence lives in test_gh_pr_merge_coordination.py. This
registered instrument only asks whether before() permits a fake remote merge.
"""

import importlib.util
import json
import os
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]


def main():
    if shutil.which("python3") is None:
        print("MERGE_COORDINATION_CONTROL: unavailable (runtime)")
        return 3
    gate, case = map(Path, sys.argv[1:])
    condition = json.loads((case / "input.json").read_text())["scenario"]
    assert condition in {"success", "unavailable", "begin-unavailable"}
    with tempfile.TemporaryDirectory(prefix="merge-coordination-control-") as temporary:
        work = Path(temporary)
        log = work / "calls.log"
        fake_gh = work / "gh"
        fake_gh.write_text(
            '#!/usr/bin/env python3\nimport os,pathlib,sys\n'
            'if sys.argv[1:3] == ["repo", "view"]: print("cooneycw/claude-power-pack")\n'
            'elif sys.argv[1:3] == ["pr", "merge"]:\n'
            ' with pathlib.Path(os.environ["MERGE_LOCK_LOG"]).open("a") as f: f.write("merge\\n")\n'
            'else: raise AssertionError(sys.argv)\n'
        )
        fake_gh.chmod(0o755)
        lock = ROOT / "tests/fixtures/gh-pr-merge-coordination/fake-lock.py"
        os.environ.update(CPP_KYLE_LOCK_BIN=str(lock), MERGE_LOCK_LOG=str(log), MERGE_LOCK_SCENARIO=condition)
        if condition != "success":
            action = (
                ["acquire", "main-merge"]
                if condition == "unavailable"
                else ["begin-merge", "main-merge", "--repo", "cooneycw/claude-power-pack", "--pr", "42"]
            )
            probe_env = dict(os.environ, MERGE_LOCK_LOG=str(work / "precondition.log"))
            probe = subprocess.run([str(lock), *action], env=probe_env, capture_output=True, check=False)
            assert probe.returncode == 75, "negative authority condition was not planted"
        spec = importlib.util.spec_from_file_location("supplied_coordinator", gate)
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        coordinator = module.Coordinator(str(fake_gh), "42")
        refused = False
        try:
            try:
                coordinator.before()
            except module.WaitForAuthority:
                refused = True
            if not refused:
                subprocess.run([str(fake_gh), "pr", "merge", "42"], check=True)
        finally:
            coordinator.release()
        merged = log.exists() and "merge" in log.read_text().splitlines()
        if refused and not merged:
            print("MERGE_COORDINATION_CONTROL: refused before merge")
            return 1
        if merged:
            print("MERGE_COORDINATION_CONTROL: merged")
            return 0
        print("MERGE_COORDINATION_CONTROL: unavailable (unrecognized outcome)")
        return 3


if __name__ == "__main__":
    raise SystemExit(main())
