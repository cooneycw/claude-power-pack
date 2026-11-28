"""The root refresh fixture stays within the harness-owned TMPDIR (#1991)."""
import os
import shutil
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]


@pytest.mark.parametrize("inherited", [False, True])
def test_refresh_root_temp_location_honors_harness_or_standalone_default(tmp_path, monkeypatch, inherited):
    import runpy
    import tempfile

    if any(shutil.which(name) is None for name in ("git", "bash", "python3")):
        pytest.skip("refresh wrapper needs git, bash and python3")
    wrapper = ROOT / "controls/cpp-update-host-refresh/run-case.py"
    main = runpy.run_path(str(wrapper), run_name="fixture_location_probe")["main"]
    case = ROOT / "controls/cpp-update-host-refresh/cases/good-stale-refresh"
    monkeypatch.setattr(sys, "argv", [str(wrapper), str(case)])
    monkeypatch.setattr(os, "geteuid", lambda: 0)
    if inherited:
        monkeypatch.setenv("TMPDIR", str(tmp_path))
    else:
        monkeypatch.delenv("TMPDIR", raising=False)
    observed = []

    class ReachedLocation(Exception):
        pass

    class CaptureDirectory:
        def __init__(self, **kwargs):
            observed.append(kwargs["dir"])

        def __enter__(self):
            raise ReachedLocation

        def __exit__(self, *args):
            return False

    monkeypatch.setattr(tempfile, "TemporaryDirectory", CaptureDirectory)
    with pytest.raises(ReachedLocation):
        main()
    assert observed == [str(tmp_path) if inherited else "/tmp"]


@pytest.mark.skipif(os.geteuid() != 0, reason="requires real root for refresh fixture UID demotion")
def test_root_refresh_leftover_cannot_escape_harness_scan(tmp_path):
    from tests.test_negative_controls import _load_harness_module

    if any(shutil.which(name) is None for name in ("git", "bash", "python3")):
        pytest.skip("refresh fixture needs git, bash and python3")
    wrapper = ROOT / "controls/cpp-update-host-refresh/run-case.py"
    case = ROOT / "controls/cpp-update-host-refresh/cases/bad-unwritable"
    record = tmp_path / "retained-fixture"
    bootstrap = tmp_path / "retain.py"
    bootstrap.write_text(
        "import inspect,runpy,sys,tempfile\nfrom pathlib import Path\n"
        f"target=Path({str(wrapper)!r})\nrecord=Path({str(record)!r})\n"
        "original=tempfile.TemporaryDirectory\n"
        "class Retain(original):\n"
        " def __enter__(self):\n"
        "  value=super().__enter__()\n"
        "  self.retain=Path(inspect.currentframe().f_back.f_code.co_filename)==target\n"
        "  if self.retain:\n"
        "   self._finalizer.detach();record.write_text(value)\n"
        "  return value\n"
        " def __exit__(self,*args):\n"
        "  if self.retain:return False\n"
        "  return super().__exit__(*args)\n"
        "tempfile.TemporaryDirectory=Retain\n"
        f"sys.argv=[str(target),{str(case)!r}]\n"
        "runpy.run_path(str(target),run_name='__main__')\n"
    )
    try:
        harness = _load_harness_module()
        code, output, diagnostic = harness._run([sys.executable, str(bootstrap)], ROOT)
        assert record.is_file(), "the actual refresh fixture must reach its temporary context"
        assert code is harness.UNRUNNABLE and output == "" and "cleanup" in diagnostic
    finally:
        if record.exists():
            retained = Path(record.read_text())
            if retained.exists():
                shutil.rmtree(retained)
