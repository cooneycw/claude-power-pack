"""Committed cleanup failures must not authenticate an emitted finding (#1991)."""
import os
import re
import shutil
import stat
import sys
from pathlib import Path

import pytest

from tests.negative_control_structure import assert_structure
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


def test_committed_cleanup_control_is_registered_and_bound_to_the_harness():
    """The end-to-end PASS is the maintained `negative-controls` gate's job (#2041);
    the per-scenario boundary above stays, executed."""
    assert_structure("controls/check-negative-controls-cleanup", "scripts/check-negative-controls.py",
                     good_signal=True, cases={"python-cleanup-crash": "BAD", "shell-missing-cleanup": "BAD",
                            "legitimate-bad": "GOOD"})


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



@pytest.mark.parametrize("explicit", [False, True])
def test_uv_cache_retains_original_warm_location_and_explicit_override(tmp_path, monkeypatch, explicit):
    import tempfile

    harness = _load_harness_module()
    original = tmp_path / "original-temp"
    original.mkdir()
    monkeypatch.setenv("TMPDIR", str(original))
    monkeypatch.setattr(tempfile, "tempdir", None)
    if explicit:
        monkeypatch.setenv("UV_CACHE_DIR", str(tmp_path / "caller-cache"))
    else:
        monkeypatch.delenv("UV_CACHE_DIR", raising=False)
    source = (f"import sys; sys.path.insert(0, {str(Path.cwd())!r}); "
              "from lib.cicd.runner import _build_step_env; print(_build_step_env()['UV_CACHE_DIR'])")
    code, output, _ = harness._run([sys.executable, "-c", source], tmp_path)
    expected = tmp_path / "caller-cache" if explicit else original / f"uv-cache-{os.getuid()}"
    assert code == 0 and output.strip() == str(expected)


@pytest.mark.parametrize("fault", ["symlink", "file", "writable", "foreign-owner"])
def test_derived_uv_cache_keeps_the_existing_ownership_guard(tmp_path, monkeypatch, fault):
    import tempfile

    harness = _load_harness_module()
    monkeypatch.setattr(tempfile, "tempdir", str(tmp_path))
    monkeypatch.delenv("UV_CACHE_DIR", raising=False)
    uid = os.getuid()
    if fault == "foreign-owner":
        monkeypatch.setattr(os, "getuid", lambda: uid + 1)
    cache = tmp_path / f"uv-cache-{os.getuid()}"
    if fault == "symlink":
        target = tmp_path / "neighbor"
        target.mkdir(mode=0o700)
        cache.symlink_to(target, target_is_directory=True)
        assert cache.is_symlink()
    elif fault == "file":
        cache.touch()
        assert cache.is_file()
    else:
        cache.mkdir(mode=0o700)
        if fault == "writable":
            cache.chmod(0o777)
            assert stat.S_IMODE(cache.stat().st_mode) == 0o777
        else:
            assert cache.stat().st_uid != os.getuid()
    code, output, diagnostic = harness._run([sys.executable, "-c", "print('must not run')"], tmp_path)
    assert code is harness.UNRUNNABLE and output == "", diagnostic


@pytest.mark.parametrize("entry", ["uv-lock", "wrong-name", "directory", "nonempty", "symlink", "nested"])
def test_uv_lock_artifact_exception_is_exact(tmp_path, entry):
    harness = _load_harness_module()
    neighbor = tmp_path / "neighbor"
    neighbor.write_text("outside fixture namespace")
    source = (
        "import os; from pathlib import Path; root=Path(os.environ['TMPDIR']); "
        f"entry={entry!r}; target=root/('uv-xyz.lock' if entry=='wrong-name' "
        "else 'uv-0123456789abcdef.lock'); "
        "target.mkdir() if entry=='directory' else "
        f"target.symlink_to({str(neighbor)!r}) if entry=='symlink' else "
        "((root/'owned').mkdir(), (root/'owned'/target.name).touch()) if entry=='nested' else "
        "target.write_text('fixture data' if entry=='nonempty' else ''); print('TOY: clean')"
    )
    code, output, diagnostic = harness._run([sys.executable, "-c", source], tmp_path)
    if entry == "uv-lock":
        assert code == 0 and "TOY: clean" in output, diagnostic
    else:
        assert code is harness.UNRUNNABLE and output == "" and "cleanup" in diagnostic
    assert neighbor.read_text() == "outside fixture namespace"
