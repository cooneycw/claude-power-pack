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


def test_a_symlink_is_followed_before_a_later_dotdot(home):
    # ~/a/alias -> ~/managed/subdir, so ~/a/alias/.. is ~/managed on disk,
    # while the lexical spelling collapses to ~/a, which does NOT contain the
    # target - only the physical form can cover it (#1939 review, HIGH).
    managed = home / "managed"
    (managed / "subdir").mkdir(parents=True)
    (home / "a").mkdir()
    (home / "a/alias").symlink_to(managed / "subdir")
    assert os.path.realpath(home / "a/alias/..") == os.path.realpath(managed)
    assert not str(managed / "f").startswith(os.path.normpath(home / "a/alias/..") + "/")
    got = seam(home, "file-write", str(managed / "f"), "x", defer="~/a/alias/..")
    assert got.returncode == 3, got
    assert not (managed / "f").exists()


def test_a_glob_character_in_the_env_entry_is_literal(tmp_path, home):
    # Without pathname expansion, `managed[1]` defers itself, not `managed1`.
    work = tmp_path / "work"
    (work / "managed[1]").mkdir(parents=True)
    (work / "managed1").mkdir()
    literal = seam(home, "file-write", "managed[1]/f", "x", defer="managed[1]", cwd=work)
    neighbour = seam(home, "file-write", "managed1/f", "x", defer="managed[1]", cwd=work)
    assert literal.returncode == 3, literal
    assert not (work / "managed[1]/f").exists()
    assert neighbour.returncode == 0, neighbour
    assert (work / "managed1/f").read_text() == "x\n"


def test_an_interpreter_that_dies_before_comparing_fails_closed(tmp_path, home):
    stub = tmp_path / "bin"
    stub.mkdir()
    (stub / "python3").write_text("#!/bin/sh\nexit 1\n")
    (stub / "python3").chmod(0o755)
    target = home / ".claude/scripts/f"
    env = dict(os.environ, HOME=str(home), CPP_DEFER_SURFACES="~/.claude/scripts",
               PATH=f"{stub}{os.pathsep}{os.environ['PATH']}")
    got = subprocess.run(["bash", str(SEAM), "file-write", str(target), "x"], env=env,
                         capture_output=True, text=True, timeout=30)
    assert got.returncode == 1, got
    assert "could not check" in got.stderr
    assert not target.exists()


def test_a_symlinked_temporary_parent_is_one_surface(tmp_path):
    # Home and temporary paths lane: HOME spelled through a symlinked TMPDIR,
    # the target through the real directory (and the reverse).
    real = tmp_path / "real-tmp"
    (real / "home/.claude/scripts").mkdir(parents=True)
    link = tmp_path / "tmp-link"
    link.symlink_to(real)
    assert (link / "home").resolve() == (real / "home").resolve()
    via_link = seam(link / "home", "file-write", str(real / "home/.claude/scripts/f"), "x")
    via_real = seam(real / "home", "file-write", str(link / "home/.claude/scripts/g"), "x")
    assert via_link.returncode == 3, via_link
    assert via_real.returncode == 3, via_real
    assert not list((real / "home/.claude/scripts").iterdir())


def test_entries_after_an_embedded_newline_are_kept(tmp_path, home):
    # A newline is an ordinary path character; only `:` separates entries.
    work = tmp_path / "work"
    (work / "managed\nteam").mkdir(parents=True)
    (work / "protected").mkdir()
    for rel in ("managed\nteam/f", "protected/f"):
        got = seam(home, "file-write", rel, "x", defer="unrelated:managed\nteam:protected", cwd=work)
        assert got.returncode == 3, (rel, got)
        assert not (work / rel).exists()


def test_a_doubled_slash_after_tilde_stays_under_home(home):
    target = home / ".claude/scripts/f"
    got = seam(home, "file-write", str(target), "x", defer="~//.claude/scripts")
    assert got.returncode == 3, got
    assert not target.exists()
