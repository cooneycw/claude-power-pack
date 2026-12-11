"""#1939: a deferred surface covers its descendants and symlink aliases, at the seam.

Every case builds an owned temporary HOME; no real host surface is read or written.
"""
import os
import shutil
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
SEAM = ROOT / "scripts/cpp-host-write.sh"
pytestmark = [pytest.mark.skipif(not shutil.which("bash"), reason="bash required"),
              pytest.mark.skipif(not shutil.which("python3"), reason="python3 required by the seam")]


def seam(home, *args, defer="~/.claude/scripts", cwd=None, stdin=None):
    env = dict(os.environ, HOME=str(home), CPP_DEFER_SURFACES=defer)
    return subprocess.run(["bash", str(SEAM), *args], env=env, cwd=cwd, input=stdin,
                          capture_output=True, text=True, timeout=30)


@pytest.fixture
def home(tmp_path):
    h = tmp_path / "home"
    (h / ".claude/scripts").mkdir(parents=True)
    return h


def test_ensure_dir_beneath_a_deferred_directory_is_refused(home):
    child = home / ".claude/scripts/nested"
    assert not child.exists()
    got = seam(home, "ensure-dir", str(child))
    assert got.returncode == 3, got
    assert "DEFERRED ~/.claude/scripts/nested (owner=cpp) - not written, by request" in got.stdout
    assert "(covered by ~/.claude/scripts)" in got.stdout
    assert not child.exists()


def test_file_write_through_a_symlink_alias_is_refused(home):
    alias = home / "link"
    alias.symlink_to(home / ".claude/scripts")
    assert alias.is_symlink()
    got = seam(home, "file-write", str(alias / "f"), "content")
    assert got.returncode == 3, got
    assert not (home / ".claude/scripts/f").exists()


def test_a_symlinked_defer_entry_covers_its_referent(home):
    # The ENTRY is the alias here; the target is spelled through the real path.
    (home / "managed").symlink_to(home / ".claude/scripts")
    got = seam(home, "file-write", str(home / ".claude/scripts/f"), "x", defer="~/managed")
    assert got.returncode == 3, got
    assert not (home / ".claude/scripts/f").exists()


def test_the_ancestor_of_a_deferred_directory_is_still_written(home):
    got = seam(home, "ensure-dir", str(home / ".claude"))
    assert got.returncode == 0, got
    assert "DEFERRED" not in got.stdout


def test_a_string_prefix_sibling_is_still_written(home):
    target = home / ".claude/scripts2/f"
    got = seam(home, "file-write", str(target), "x")
    assert got.returncode == 0, got
    assert target.read_text() == "x\n"


def test_a_relative_target_resolves_against_the_callers_directory(home):
    # Run location: invoked from another directory, target spelled relatively.
    got = seam(home, "file-write", "scripts/f", "x", cwd=home / ".claude")
    assert got.returncode == 3, got
    assert not (home / ".claude/scripts/f").exists()


def test_an_exact_entry_keeps_its_original_refusal_line(home):
    got = seam(home, "ensure-dir", str(home / ".claude/scripts"))
    assert got.returncode == 3, got
    assert got.stdout.strip() == "cpp-host-write: DEFERRED ~/.claude/scripts (owner=cpp) - not written, by request"


def test_an_empty_defer_set_writes_beneath_the_same_directory(home):
    child = home / ".claude/scripts/nested"
    got = seam(home, "ensure-dir", str(child), defer="")
    assert got.returncode == 0, got
    assert child.is_dir()
