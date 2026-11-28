"""Committed cleanup failures must not authenticate an emitted finding (#1991)."""
import os
import re
import shutil
import stat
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
    elif scenario.startswith("shell"):
        assert code is harness.UNRUNNABLE, (code, output, diagnostic)
        assert output == "" and "cleanup" in diagnostic
    else:
        observed = harness._observe(code, 0, output, re.compile("^TOY: finding$", re.M),
                                    diagnostic=diagnostic)
        assert observed == "UNSIGNALLED" and "Traceback" in diagnostic


def test_committed_cleanup_control_and_blind_anchor_discriminate():
    if any(shutil.which(name) is None for name in ("sh", "mktemp", "python3")):
        pytest.skip("registered cleanup control needs sh, mktemp, python3")
    harness = _load_harness_module()
    result = harness.evaluate(ROOT / "scripts/check-negative-controls.py",
                              "controls/check-negative-controls-cleanup", ROOT, False)
    assert result.verdict == harness.PASS, result.details


@pytest.mark.parametrize("signal,exit_code", [("TOY: finding", 1), ("TOY: unknown", 4), ("TOY: clean", 0)])
def test_leftover_invalidates_each_declared_signal(tmp_path, monkeypatch, signal, exit_code):
    monkeypatch.setenv("TMPDIR", str(tmp_path))
    harness = _load_harness_module()
    source = ("import tempfile,sys; tempfile.mkdtemp(); "
              f"print({signal!r}); sys.exit({exit_code})")
    code, output, diagnostic = harness._run([sys.executable, "-c", source], tmp_path)
    assert code is harness.UNRUNNABLE, (code, output, diagnostic)
    assert output == "" and "cleanup" in diagnostic


def test_cleanup_restores_owned_directory_permissions_without_following_symlinks(tmp_path):
    harness = _load_harness_module()
    neighbor = tmp_path / "neighbor"
    neighbor.mkdir(mode=0o500)
    record = tmp_path / "sandbox-path"
    source = (
        "import os,sys; from pathlib import Path; root=Path(os.environ['TMPDIR']); "
        f"Path({str(record)!r}).write_text(str(root)); "
        f"(root/'neighbor').symlink_to({str(neighbor)!r},target_is_directory=True); "
        "owned=root/'owned'; owned.mkdir(); owned.chmod(0); print('TOY: finding'); sys.exit(1)"
    )
    try:
        code, _, diagnostic = harness._run([sys.executable, "-c", source], tmp_path)
        assert code is harness.UNRUNNABLE and "cleanup" in diagnostic
        assert not Path(record.read_text()).exists()
        assert stat.S_IMODE(neighbor.stat().st_mode) == 0o500
    finally:
        neighbor.chmod(0o700)


@pytest.mark.skipif(os.geteuid() != 0, reason="requires real root for fixture UID demotion")
@pytest.mark.parametrize("leave_entry", [False, True])
def test_root_sandbox_qualifies_tempfiles_from_a_demoted_fixture(tmp_path, leave_entry):
    harness = _load_harness_module()
    source = (
        "import os,tempfile; os.setgroups([]); os.setgid(65534); os.setuid(65534); "
        "owned=tempfile.TemporaryDirectory(); "
        "assert os.path.dirname(owned.name)==os.environ['TMPDIR']; "
        + ("owned._finalizer.detach(); print('TOY: finding')" if leave_entry
         else "owned.cleanup(); print('TOY: clean')")
    )
    code, output, diagnostic = harness._run([sys.executable, "-c", source], ROOT)
    if leave_entry:
        assert code is harness.UNRUNNABLE and "cleanup" in diagnostic
    else:
        assert code == 0 and "TOY: clean" in output, diagnostic



@pytest.mark.parametrize("marker,exit_code,expected", [
    ("TOY: finding", 1, "UNSIGNALLED"),
    ("TOY: unknown", 4, "UNSIGNALLED"),
    ("silent crash", 1, "UNSIGNALLED"),
    ("TOY: clean", 0, "GOOD"),
    ("TOY: unavailable", 1, "UNAVAILABLE"),
])
def test_traceback_qualification_preserves_other_existing_verdicts(tmp_path, marker, exit_code, expected):
    harness = _load_harness_module()
    source = (f"import sys; print({marker!r}); "
              "print('Traceback (most recent call last):',file=sys.stderr); "
              f"sys.exit({exit_code})")
    code, output, diagnostic = harness._run([sys.executable, "-c", source], tmp_path)
    observed = harness._observe(code, 0, output, re.compile("^TOY: finding$", re.M),
                                re.compile("^TOY: unavailable$", re.M), re.compile("^TOY: unknown$", re.M),
                                re.compile("^TOY: clean$", re.M), diagnostic=diagnostic)
    assert observed == expected

