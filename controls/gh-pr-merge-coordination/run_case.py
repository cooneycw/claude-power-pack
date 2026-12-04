"""Real merger with a candidate coordinator and fixture-owned fake commands."""

import json
import os
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))


def main():
    if any(shutil.which(name) is None for name in ("bash", "python3")):
        print("MERGE_COORDINATION_CONTROL: unavailable (runtime)")
        return 3
    try:
        from tests import test_gh_pr_merge as merge
        from tests.test_gh_pr_merge_coordination import fake_lock
    except ImportError:
        print("MERGE_COORDINATION_CONTROL: unavailable (test harness)")
        return 3
    gate, case = map(Path, sys.argv[1:])
    condition = json.loads((case / "input.json").read_text())["scenario"]
    assert condition in {"success", "unavailable", "begin-unavailable"}
    with tempfile.TemporaryDirectory(prefix="merge-coordination-control-") as temporary:
        work = Path(temporary)
        scripts = work / "driver/scripts"
        scripts.mkdir(parents=True)
        for name in ("gh-pr-merge.sh", "coordination-admission.sh"):
            shutil.copyfile(ROOT / "scripts" / name, scripts / name)
        shutil.copyfile(gate, scripts / "gh-pr-merge-coordination.py")
        stubs = merge._make_stubs(work, merge_commit="a" * 40)
        extra = fake_lock(work, stubs["_call_log"], condition)
        extra.update(CPP_KYLE_COORDINATION_ADMISSION="1", CLAUDE_PLUGIN_ROOT=str(ROOT))
        if condition != "success":
            probe = {**os.environ, **extra, "MERGE_LOCK_LOG": str(work / "precondition.log")}
            action = (
                ["acquire", "main-merge"]
                if condition == "unavailable"
                else ["begin-merge", "main-merge", "--repo", "cooneycw/claude-power-pack", "--pr", "42"]
            )
            result = subprocess.run(
                [extra["CPP_KYLE_LOCK_BIN"], *action], env=probe, capture_output=True, text=True, check=False
            )
            assert result.returncode == 75, "negative authority condition was not planted"
        merge.SCRIPT = scripts / "gh-pr-merge.sh"
        result = merge._run(merge._linked_worktree(work), stubs, "42", "issue-2021", extra_env=extra)
        merged = any(line.startswith("gh pr merge") for line in merge._calls(stubs))
        if result.returncode == 75 and not merged:
            print("MERGE_COORDINATION_CONTROL: refused before merge")
            return 1
        if result.returncode == 0 and merged:
            print("MERGE_COORDINATION_CONTROL: merged")
            return 0
        # A nonzero after a remote merge is NOT a successful pre-merge refusal.
        if merged:
            print("MERGE_COORDINATION_CONTROL: merged without a confirmed barrier")
            return 0
        print("MERGE_COORDINATION_CONTROL: unavailable (unrecognized outcome)")
        return 3


if __name__ == "__main__":
    raise SystemExit(main())
