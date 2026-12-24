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


def test_directory_replaced_by_file_is_hashed_not_raised(tmp_path: Path) -> None:
    root = _new_repo(tmp_path / "repo", {"pkg/file.txt": b"tracked\n"})
    before = claude_run.source_fingerprint(root)
    shutil.rmtree(root / "pkg")
    (root / "pkg").write_bytes(b"a file where the directory was\n")
    # Precondition: the tracked path's parent is now a regular file.
    assert (root / "pkg").is_file()
    assert _git(root, "ls-files") == "pkg/file.txt"

    after = claude_run.source_fingerprint(root)
    assert after["tracked"] != before["tracked"]
    (root / "pkg").write_bytes(b"different replacement bytes\n")
    assert claude_run.source_fingerprint(root)["tracked"] != after["tracked"], (
        "the file that replaced the directory is part of the fingerprint"
    )


def test_directory_symlink_is_recorded_not_probed(tmp_path: Path) -> None:
    root = _new_repo(tmp_path / "repo", {"a.txt": b"a\n"})
    outside = tmp_path / "outside"
    outside.mkdir()
    (outside / "x.txt").write_bytes(b"x\n")
    (root / "linked").symlink_to(outside, target_is_directory=True)
    # Precondition: os.walk lists the link as a directory entry of the root.
    assert "linked" in next(os.walk(root))[1]
    first = claude_run.source_fingerprint(root)

    # Turning the OUTSIDE directory into a repository must not reach the digest.
    _new_repo(outside, {"y.txt": b"y\n"})
    assert (outside / ".git").is_dir()
    second = claude_run.source_fingerprint(root)
    assert second["dirs"] == first["dirs"], "the directory walk probed through a symlink"
    assert second["untracked"] == first["untracked"]


def test_tracked_symlink_and_special_files_hash_without_following(tmp_path: Path) -> None:
    root = _new_repo(tmp_path / "repo", {"a.txt": b"a\n"})
    target = tmp_path / "target.txt"
    target.write_bytes(b"one\n")
    (root / "link").symlink_to(target)
    _git(root, "add", "link")
    _git(root, "commit", "-qm", "link")
    first = claude_run.source_fingerprint(root)
    target.write_bytes(b"two, longer\n")
    assert claude_run.source_fingerprint(root)["tracked"] == first["tracked"]


@pytest.mark.skipif(not hasattr(os, "mkfifo"), reason="needs os.mkfifo")
def test_untracked_fifo_is_recorded_without_blocking(tmp_path: Path) -> None:
    root = _new_repo(tmp_path / "repo", {"a.txt": b"a\n"})
    os.mkfifo(root / "pipe")
    assert (root / "pipe").is_fifo()  # precondition
    probe = textwrap.dedent(
        """
        import sys
        from pathlib import Path
        sys.path.insert(0, sys.argv[1])
        from lib import claude_run
        claude_run.source_fingerprint(Path(sys.argv[2]))
        print("FINGERPRINTED")
        """
    )
    proc = subprocess.run(
        [sys.executable, "-c", probe, str(ROOT), str(root)],
        capture_output=True, text=True, timeout=DEADLINE,
    )
    assert proc.returncode == 0, proc.stderr
    assert proc.stdout.strip() == "FINGERPRINTED"


# --- the helpers themselves -------------------------------------------------


@pytest.fixture
def tree(tmp_path: Path):
    root = tmp_path / "root"
    (root / "pkg").mkdir(parents=True)
    (root / "pkg" / "data.txt").write_bytes(b"inside\n")
    fd = os.open(root, os.O_RDONLY | os.O_DIRECTORY)
    yield root, fd
    os.close(fd)


def _entry_digest(root_fd: int, rel: str) -> str:
    import hashlib

    digest = hashlib.sha256()
    claude_run._hash_entry_beneath(digest, "L", root_fd, rel)
    return digest.hexdigest()


def test_read_regular_beneath_reads_and_reports_absence(tree) -> None:
    _root, fd = tree
    assert claude_run._read_regular_beneath(fd, "pkg/data.txt") == b"inside\n"
    assert claude_run._read_regular_beneath(fd, "pkg/nope") is None
    assert claude_run._read_regular_beneath(fd, "nope/data.txt") is None


def test_read_regular_beneath_refuses_a_symlinked_ancestor(tree, tmp_path: Path) -> None:
    root, fd = tree
    outside = tmp_path / "outside"
    outside.mkdir()
    (outside / "data.txt").write_bytes(b"outside\n")
    os.rename(root / "pkg", root / "pkg.real")
    (root / "pkg").symlink_to(outside, target_is_directory=True)
    assert (root / "pkg" / "data.txt").read_bytes() == b"outside\n"  # precondition
    with pytest.raises(claude_run._NotRegularFile, match="ancestor-link"):
        claude_run._read_regular_beneath(fd, "pkg/data.txt")
    first = _entry_digest(fd, "pkg/data.txt")
    (outside / "data.txt").write_bytes(b"outside, changed\n")
    assert _entry_digest(fd, "pkg/data.txt") == first


def test_read_regular_beneath_refuses_a_final_symlink(tree, tmp_path: Path) -> None:
    root, fd = tree
    (root / "link").symlink_to(root / "pkg" / "data.txt")
    with pytest.raises(claude_run._NotRegularFile):
        claude_run._read_regular_beneath(fd, "link")


def test_read_regular_limit_and_prefix(tree) -> None:
    _root, fd = tree
    with pytest.raises(claude_run.Refused, match="larger than"):
        claude_run._read_regular_beneath(fd, "pkg/data.txt", limit=3)
    pkg = os.open("pkg", os.O_RDONLY | os.O_DIRECTORY, dir_fd=fd)
    try:
        assert claude_run._read_regular_at(pkg, b"data.txt", prefix=2) == b"in"
    finally:
        os.close(pkg)


def test_non_canonical_paths_refuse(tree) -> None:
    _root, fd = tree
    for rel in ("../x", "pkg/../../x", ""):
        with pytest.raises(claude_run.Refused):
            claude_run._read_regular_beneath(fd, rel)


def test_frame_length_prefix_separates_boundaries() -> None:
    import hashlib

    def stream(entries: list[tuple[bytes, bytes]]) -> str:
        digest = hashlib.sha256()
        for label, value in entries:
            claude_run._frame(digest, b"ENTRY", label)
            claude_run._frame(digest, b"FILE", value)
        return digest.hexdigest()

    assert stream([(b"ab", b"")]) != stream([(b"a", b"b")])
    assert stream([(b"a", b"x"), (b"b", b"y")]) != stream([(b"a", b"x" + b"\0" * 9 + b"b")])


def test_symlinked_head_is_bound_by_link_text_not_refused(tmp_path: Path) -> None:
    """Git still writes HEAD as a symlink under core.preferSymlinkRefs (#2227)."""
    root = _new_repo(tmp_path / "repo", {"a.txt": b"a\n"})
    _git(root, "branch", "other")
    head = Path(_git(root, "rev-parse", "--path-format=absolute", "--git-path", "HEAD"))
    head.unlink()
    head.symlink_to("refs/heads/main")
    # Precondition: git accepts the symlinked HEAD and resolves it to main.
    assert head.is_symlink()
    assert _git(root, "symbolic-ref", "HEAD") == "refs/heads/main"

    first = claude_run.source_fingerprint(root)
    head.unlink()
    head.symlink_to("refs/heads/other")
    assert _git(root, "symbolic-ref", "HEAD") == "refs/heads/other"
    second = claude_run.source_fingerprint(root)
    assert first["git_meta"] != second["git_meta"], "the symlinked HEAD's target is part of the fingerprint"


def test_symlinked_orig_head_to_a_non_ref_refuses_and_is_never_read(tmp_path: Path) -> None:
    """Git follows a root-ref link whose text is not a ref name, so binding the
    text alone would miss its target moving; it refuses, reading nothing behind it."""
    root = _new_repo(tmp_path / "repo", {"a.txt": b"a\n"})
    outside = tmp_path / "outside-ref"
    outside.write_text("0" * 40 + "\n")
    orig = Path(_git(root, "rev-parse", "--path-format=absolute", "--git-path", "ORIG_HEAD"))
    orig.symlink_to(outside)
    assert orig.is_symlink() and not os.readlink(orig).startswith("refs/")  # precondition
    outcome = _fingerprint_or_refusal(root)
    assert isinstance(outcome, str) and "symlink to something other than a ref" in outcome, outcome


def test_symlinked_orig_head_to_a_ref_name_is_bound_by_text(tmp_path: Path) -> None:
    root = _new_repo(tmp_path / "repo", {"a.txt": b"a\n"})
    _git(root, "branch", "other")
    orig = Path(_git(root, "rev-parse", "--path-format=absolute", "--git-path", "ORIG_HEAD"))
    orig.symlink_to("refs/heads/main")
    assert orig.is_symlink()  # precondition
    first = claude_run.source_fingerprint(root)
    orig.unlink()
    orig.symlink_to("refs/heads/other")
    assert claude_run.source_fingerprint(root)["git_meta"] != first["git_meta"]


def test_large_fetch_head_is_fingerprinted_not_refused(tmp_path: Path) -> None:
    """git fetch writes one FETCH_HEAD line per ref; many refs pass 1 MiB (native review)."""
    root = _new_repo(tmp_path / "repo", {"a.txt": b"a\n"})
    head = _git(root, "rev-parse", "HEAD")
    fetch_head = Path(_git(root, "rev-parse", "--path-format=absolute", "--git-path", "FETCH_HEAD"))
    line = f"{head}\tnot-for-merge\tbranch 'feature/%06d' of https://example.invalid/r\n"
    fetch_head.write_text("".join(line % i for i in range(12000)))
    assert fetch_head.stat().st_size > (1 << 20)  # precondition
    first = claude_run.source_fingerprint(root)
    fetch_head.write_text("".join(line % i for i in range(12001)))
    assert claude_run.source_fingerprint(root)["git_meta"] != first["git_meta"]


def test_absent_and_literal_sentinel_root_refs_differ(tmp_path: Path) -> None:
    """The root-ref value names its kind, so no file content can spell "absent"."""
    root = _new_repo(tmp_path / "repo", {"a.txt": b"a\n"})
    orig = Path(_git(root, "rev-parse", "--path-format=absolute", "--git-path", "ORIG_HEAD"))
    assert not orig.exists()  # precondition
    absent = claude_run._root_refs_digest(root)
    for spelling in (b"<absent>", b"absent\0", b""):
        orig.write_bytes(spelling)
        assert claude_run._root_refs_digest(root) != absent, spelling


@pytest.mark.skipif(not hasattr(os, "mkfifo"), reason="no FIFOs on this platform")
def test_read_regular_at_never_opens_a_fifo(tmp_path: Path, monkeypatch) -> None:
    """lstat first: a special file is classified without being opened (native review)."""
    fifo = tmp_path / "fifo"
    os.mkfifo(fifo)
    assert not fifo.is_file()  # precondition
    opened: list[object] = []
    real_open = os.open
    fd = real_open(tmp_path, os.O_RDONLY | os.O_DIRECTORY)
    monkeypatch.setattr(claude_run.os, "open", lambda *a, **k: opened.append(a[0]) or real_open(*a, **k))
    try:
        with pytest.raises(claude_run._NotRegularFile):
            claude_run._read_regular_at(fd, b"fifo")
    finally:
        monkeypatch.undo()
        os.close(fd)
    assert opened == []


def test_worktree_removed_between_lstat_and_commondir_read_is_released(tmp_path: Path, monkeypatch) -> None:
    """A sibling removed mid-walk is an ordinary removal, not a MISSING record (native review)."""
    root = _new_repo(tmp_path / "repo", {"a.txt": b"a\n"})
    sibling = tmp_path / "sibling"
    _git(root, "worktree", "add", "-q", "-b", "side", str(sibling))
    admin = Path(_git(root, "rev-parse", "--path-format=absolute", "--git-common-dir")) / "worktrees" / "sibling"
    assert (admin / "commondir").is_file()  # precondition
    baseline = claude_run.source_fingerprint(root)
    real = claude_run._read_git_entry

    def racing(path: Path, what: str):
        if path.name == "commondir" and path.parent == admin and admin.exists():
            shutil.rmtree(admin)
        return real(path, what)

    monkeypatch.setattr(claude_run, "_read_git_entry", racing)
    raced = claude_run.source_fingerprint(root)
    monkeypatch.undo()
    assert not admin.exists()  # precondition: the race really removed it
    # #2211 releases a sibling's removal, so the raced run reads like the baseline.
    assert raced["git_meta"] == baseline["git_meta"]
