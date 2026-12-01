"""Actual finish/CI entries refuse omitted captures and undeclared branches."""
from __future__ import annotations

import os
import shutil
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
HELPER = Path(os.environ.get("CPP_CAPTURE_TEST_HELPER", ROOT / "scripts/counter-model-receipt.py"))
CASES = ("bad-old-shape-ran-schema1", "bad-old-shape-ran-schema5",
         "bad-reused-branch-old-shape", "bad-detached-without-declared-branch",
         "bad-delegated-old-shape-without-scope")
pytestmark = pytest.mark.skipif(
    any(shutil.which(tool) is None for tool in ("bash", "git", "python3")),
    reason="capture admission requires bash, git and python3",
)


@pytest.mark.parametrize("mode", ["gate", "enrolment"])
@pytest.mark.parametrize("case", CASES)
def test_real_gate_refuses_capture_and_branch_dodges(tmp_path, mode, case):
    control = "counter-model-enrolment" + ("-ci" if mode == "enrolment" else "")
    source = ROOT / "controls" / control / "cases" / case
    repo = tmp_path / "repo"
    shutil.copytree(source, repo)
    env = {**os.environ, "FLOW_GATE_CPP_DIR": "", "CM_RECEIPT_HELPER": str(HELPER),
           "CPP_COORDINATION_ADMISSION_FILE": str(tmp_path / "no-coordination")}
    setup = subprocess.run(["bash", "setup.sh"], cwd=repo, env=env, capture_output=True, text=True)
    assert setup.returncode == 0, setup.stdout + setup.stderr
    args = (repo / "args.txt").read_text().split()
    result = subprocess.run(["bash", str(ROOT / "scripts/flow-finish-gate.sh"), *args],
                            cwd=repo, env=env, capture_output=True, text=True)
    assert result.returncode == 1, result.stdout + result.stderr
    if "delegated" in case and mode == "enrolment":
        assert "FLOW_FINISH_GATE: fail (counter-model line receipt-without-scope)" in result.stdout
    else:
        assert "FLOW_FINISH_GATE: fail (counter-model line unknown)" in result.stdout
    if "detached" in case:
        assert "branch not comparable" in result.stdout
    elif "delegated" not in case or mode == "gate":
        assert "missing before/after tree observation" in result.stdout
