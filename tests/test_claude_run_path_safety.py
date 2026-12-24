"""Path-safety red cases for claude_run's source fingerprint (#2227).

Three findings from the #2196 agy port apply unchanged to lib/claude_run.py as
merged in #2211, and hold whichever fingerprint design #2227 settles on:

1. a symlinked ANCESTOR directory lets the fingerprint read bytes outside the
   checkout (only the final path component was opened without following links);
2. path and content are not length-framed, so two different file sets hash alike;
3. root refs are read with a blocking open, so a FIFO at ORIG_HEAD hangs the run.
"""

from __future__ import annotations

import os
import shutil
import subprocess
import sys
import textwrap
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from lib import claude_run  # noqa: E402

pytestmark = pytest.mark.skipif(
    shutil.which("git") is None,
    reason="git absent in the CI validate image",
)

#: Seconds a fingerprint may take before a blocked read counts as a hang.
DEADLINE = 20


def _git(repo: Path, *args: str) -> str:
    from lib.disposable_git import isolated_git_environment

    return subprocess.run(
        ["git", "-C", str(repo), *args],
        check=True,
        text=True,
        capture_output=True,
        env=isolated_git_environment(),
    ).stdout.strip()


def _new_repo(root: Path, files: dict[str, bytes]) -> Path:
    from lib.disposable_git import init_disposable_repository

    init_disposable_repository(root, initial_branch="main")
    _git(root, "config", "user.email", "t@example.invalid")
    _git(root, "config", "user.name", "t")
    for rel, data in files.items():
        path = root / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(data)
    _git(root, "add", "-A")
    _git(root, "commit", "-qm", "base")
    return root


def _fingerprint_or_refusal(root: Path) -> dict | str:
    try:
        return claude_run.source_fingerprint(root)
    except claude_run.Refused as exc:
        return f"refused: {exc}"


def test_symlinked_ancestor_never_reads_outside_bytes(tmp_path: Path) -> None:
    root = _new_repo(tmp_path / "repo", {"pkg/data.txt": b"inside\n"})
    outside = tmp_path / "outside"
    outside.mkdir()
    secret = outside / "data.txt"
    secret.write_bytes(b"outside one\n")
    shutil.rmtree(root / "pkg")
    (root / "pkg").symlink_to(outside, target_is_directory=True)
    # Precondition: the tracked path now resolves through the link to the outside file.
    assert (root / "pkg").is_symlink()
    assert (root / "pkg" / "data.txt").resolve() == secret.resolve()

    first = _fingerprint_or_refusal(root)
    secret.write_bytes(b"outside two, different length\n")
    second = _fingerprint_or_refusal(root)

    if isinstance(first, str) or isinstance(second, str):
        assert isinstance(first, str) and isinstance(second, str), (first, second)
        return
    assert first["tracked"] == second["tracked"], (
        "bytes outside the checkout, reached through a symlinked ancestor, changed the fingerprint"
    )


def test_untracked_digest_frames_path_and_content(tmp_path: Path) -> None:
    probe = tmp_path / "probe"
    probe.write_bytes(b"x")
    mode = os.lstat(probe).st_mode
    # One untracked file whose bytes spell the old framing of a second entry...
    forged = b"x\0UNTRACKED:b\0" + f"{mode}\0".encode() + b"Fy"
    one = _new_repo(tmp_path / "one", {"tracked.txt": b"t\n"})
    (one / "a").write_bytes(forged)
    # ...against two genuine untracked files.
    two = _new_repo(tmp_path / "two", {"tracked.txt": b"t\n"})
    (two / "a").write_bytes(b"x")
    (two / "b").write_bytes(b"y")
    # Precondition: the two checkouts really hold different untracked sets.
    assert sorted(p.name for p in one.iterdir() if p.name in "ab") == ["a"]
    assert sorted(p.name for p in two.iterdir() if p.name in "ab") == ["a", "b"]
    assert os.lstat(one / "a").st_mode == os.lstat(two / "a").st_mode == mode

    fp_one = claude_run.source_fingerprint(one)
    fp_two = claude_run.source_fingerprint(two)
    assert fp_one["untracked"] != fp_two["untracked"], "different untracked file sets hashed alike"


@pytest.mark.skipif(not hasattr(os, "mkfifo"), reason="needs os.mkfifo")
def test_fifo_at_orig_head_refuses_within_deadline(tmp_path: Path) -> None:
    root = _new_repo(tmp_path / "repo", {"a.txt": b"a\n"})
    orig_head = Path(_git(root, "rev-parse", "--path-format=absolute", "--git-path", "ORIG_HEAD"))
    os.mkfifo(orig_head)
    # Precondition: ORIG_HEAD is a FIFO with no writer, so a blocking open never returns.
    assert orig_head.is_fifo()

    probe = textwrap.dedent(
        """
        import sys
        from pathlib import Path
        sys.path.insert(0, sys.argv[1])
        from lib import claude_run
        try:
            claude_run.source_fingerprint(Path(sys.argv[2]))
        except claude_run.Refused as exc:
            print("REFUSED", exc)
        else:
            print("FINGERPRINTED")
        """
    )
    try:
        proc = subprocess.run(
            [sys.executable, "-c", probe, str(ROOT), str(root)],
            capture_output=True,
            text=True,
            timeout=DEADLINE,
        )
    except subprocess.TimeoutExpired:
        pytest.fail(f"source_fingerprint blocked on a FIFO at ORIG_HEAD for {DEADLINE}s")
    assert proc.returncode == 0, proc.stderr
    assert proc.stdout.startswith("REFUSED"), proc.stdout
