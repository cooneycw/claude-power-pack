"""Committed cleanup failures must not authenticate an emitted finding (#1991)."""
import re
import shutil
import sys
from pathlib import Path

import pytest

from tests.test_negative_controls import _load_harness_module

ROOT = Path(__file__).resolve().parents[1]
CONTROL = ROOT / "controls/check-negative-controls-cleanup"


@pytest.mark.parametrize("scenario", ["python-cleanup-crash", "shell-missing-cleanup", "legitimate-bad"])
def test_cleanup_boundary_qualifies_actual_case_execution(tmp_path, monkeypatch, scenario):
    if scenario.startswith("shell") and any(shutil.which(name) is None for name in ("sh", "mktemp")):
        pytest.skip("shell cleanup case needs sh and mktemp")
    case = tmp_path / "case"
    case.mkdir()
    (case / "BAD").touch()
    assert (case / "BAD").is_file()
    inherited = tmp_path / "inherited-temp"
    inherited.mkdir()
    monkeypatch.setenv("TMPDIR", str(inherited))
    wrapper = next((CONTROL / "cases" / scenario).glob("wrapper.*"))
    harness = _load_harness_module()
    code, output, diagnostic = harness._invoke(
        ["sh" if wrapper.suffix == ".sh" else sys.executable, "{gate}", "--root", "{case}"],
        wrapper, case, ROOT,
    )
    if scenario == "legitimate-bad":
        assert code == 1 and harness._observe(code, 0, output, re.compile("^TOY: finding$", re.M)) == "BAD"
    else:
        assert code is harness.UNRUNNABLE, (code, output, diagnostic)
        assert output == ""
        assert ("cleanup" in diagnostic if scenario.startswith("shell") else "traceback" in diagnostic.lower())


def test_committed_cleanup_control_and_blind_anchor_discriminate():
    if any(shutil.which(name) is None for name in ("sh", "mktemp", "python3")):
        pytest.skip("registered cleanup control needs sh, mktemp, python3")
    harness = _load_harness_module()
    result = harness.evaluate(ROOT / "scripts/check-negative-controls.py",
                              "controls/check-negative-controls-cleanup", ROOT, False)
    assert result.verdict == harness.PASS, result.details
