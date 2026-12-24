"""Path-safety cases for the shared source fingerprint (#2227).

Part 1 fixed these in lib/claude_run.py; part 2 moved the walker into
lib/source_fingerprint.py, and the cases moved with it. Three findings from the
#2196 agy port, which hold whatever the fingerprint binds:

1. a symlinked ANCESTOR directory lets the fingerprint read bytes outside the
   checkout (only the final path component was opened without following links);
2. path and content are not length-framed, so two different file sets hash alike;
3. root refs are read with a blocking open, so a FIFO at ORIG_HEAD hangs the run.
"""

from __future__ import annotations

import os
import shutil
import stat
import subprocess
import sys
import textwrap
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from lib import source_fingerprint as sf  # noqa: E402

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
        return sf.source_fingerprint(root)
    except sf.FingerprintRefused as exc:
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

    first = sf.source_fingerprint(root)
    secret.write_bytes(b"outside two, different length\n")
    second = sf.source_fingerprint(root)
    assert first["files"] == second["files"], (
        "bytes outside the checkout, reached through a symlinked ancestor, changed the fingerprint"
    )
    # The ancestor is still bound, as the link it is: retargeting it moves the digest.
    elsewhere = tmp_path / "elsewhere"
    elsewhere.mkdir()
    (root / "pkg").unlink()
    (root / "pkg").symlink_to(elsewhere, target_is_directory=True)
    assert sf.source_fingerprint(root)["files"] != first["files"]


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

    fp_one = sf.source_fingerprint(one)
    fp_two = sf.source_fingerprint(two)
    assert fp_one["files"] != fp_two["files"], "different untracked file sets hashed alike"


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
        from lib import source_fingerprint as sf
        try:
            sf.source_fingerprint(Path(sys.argv[2]))
        except sf.FingerprintRefused as exc:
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
    before = sf.source_fingerprint(root)
    shutil.rmtree(root / "pkg")
    (root / "pkg").write_bytes(b"a file where the directory was\n")
    # Precondition: the tracked path's parent is now a regular file.
    assert (root / "pkg").is_file()
    assert _git(root, "ls-files") == "pkg/file.txt"

    after = sf.source_fingerprint(root)
    assert after["files"] != before["files"]
    (root / "pkg").write_bytes(b"different replacement bytes\n")
    assert sf.source_fingerprint(root)["files"] != after["files"], (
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
    first = sf.source_fingerprint(root)

    # Turning the OUTSIDE directory into a repository must not reach the digest.
    _new_repo(outside, {"y.txt": b"y\n"})
    assert (outside / ".git").is_dir()
    second = sf.source_fingerprint(root)
    assert second["files"] == first["files"], "the directory walk probed through a symlink"
    assert second["files"] == first["files"]


def test_tracked_symlink_and_special_files_hash_without_following(tmp_path: Path) -> None:
    root = _new_repo(tmp_path / "repo", {"a.txt": b"a\n"})
    target = tmp_path / "target.txt"
    target.write_bytes(b"one\n")
    (root / "link").symlink_to(target)
    _git(root, "add", "link")
    _git(root, "commit", "-qm", "link")
    first = sf.source_fingerprint(root)
    target.write_bytes(b"two, longer\n")
    assert sf.source_fingerprint(root)["files"] == first["files"]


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
        from lib import source_fingerprint as sf
        sf.source_fingerprint(Path(sys.argv[2]))
        print("FINGERPRINTED")
        """
    )
    proc = subprocess.run(
        [sys.executable, "-c", probe, str(ROOT), str(root)],
        capture_output=True, text=True, timeout=DEADLINE,
    )
    assert proc.returncode == 0, proc.stderr
    assert proc.stdout.strip() == "FINGERPRINTED"
    # The claim is only "never blocks": git does not list an untracked FIFO at all,
    # so it is not part of the bound population (the binding of special files
    # is pinned on a tracked path, below).
    status = _git(root, "status", "--porcelain=v1", "--untracked-files=all")
    assert "pipe" not in status
    assert "pipe" not in _git(root, "ls-files", "--others", "--exclude-standard", "-z").split("\0")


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
    sf._hash_entry_beneath(digest, "L", root_fd, rel)
    return digest.hexdigest()


def test_open_parent_beneath_reports_absence(tree) -> None:
    _root, fd = tree
    parent, outcome, name, depth = sf._open_parent_beneath_at(fd, [b"pkg", b"data.txt"])
    assert (outcome, name, depth) == ("ok", b"data.txt", 1) and parent is not None
    try:
        assert sf._read_regular_at(parent, name) == b"inside\n"
        assert sf._read_regular_at(parent, b"nope") is None
    finally:
        os.close(parent)
    assert sf._open_parent_beneath_at(fd, [b"nope", b"data.txt"])[:2] == (None, "missing")


def test_open_parent_beneath_stops_at_a_symlinked_ancestor(tree, tmp_path: Path) -> None:
    root, fd = tree
    outside = tmp_path / "outside"
    outside.mkdir()
    (outside / "data.txt").write_bytes(b"outside\n")
    os.rename(root / "pkg", root / "pkg.real")
    (root / "pkg").symlink_to(outside, target_is_directory=True)
    assert (root / "pkg" / "data.txt").read_bytes() == b"outside\n"  # precondition
    parent, outcome, name, depth = sf._open_parent_beneath_at(fd, [b"pkg", b"data.txt"])
    assert parent is not None
    os.close(parent)
    assert (outcome, name, depth) == ("ancestor-link", b"pkg", 0)
    first = _entry_digest(fd, "pkg/data.txt")
    (outside / "data.txt").write_bytes(b"outside, changed\n")
    assert _entry_digest(fd, "pkg/data.txt") == first


def test_read_regular_at_refuses_a_final_symlink(tree) -> None:
    root, fd = tree
    (root / "link").symlink_to(root / "pkg" / "data.txt")
    with pytest.raises(sf._NotRegularFile):
        sf._read_regular_at(fd, b"link")


def test_read_regular_limit_and_prefix(tree) -> None:
    _root, fd = tree
    pkg = os.open("pkg", os.O_RDONLY | os.O_DIRECTORY, dir_fd=fd)
    try:
        with pytest.raises(sf.Refused, match="larger than"):
            sf._read_regular_at(pkg, b"data.txt", limit=3)
        assert sf._read_regular_at(pkg, b"data.txt", prefix=2) == b"in"
    finally:
        os.close(pkg)


def test_non_canonical_paths_refuse() -> None:
    for rel in ("../x", "pkg/../../x", ""):
        with pytest.raises(sf.Refused):
            sf._rel_components(rel)


def test_frame_length_prefix_separates_boundaries() -> None:
    import hashlib

    def stream(entries: list[tuple[bytes, bytes]]) -> str:
        digest = hashlib.sha256()
        for label, value in entries:
            sf._frame(digest, b"ENTRY", label)
            sf._frame(digest, b"FILE", value)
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

    first = sf.source_fingerprint(root)
    head.unlink()
    head.symlink_to("refs/heads/other")
    assert _git(root, "symbolic-ref", "HEAD") == "refs/heads/other"
    second = sf.source_fingerprint(root)
    assert first["head_state"] != second["head_state"], "the symlinked HEAD's target is part of the fingerprint"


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
    first = sf.source_fingerprint(root)
    orig.unlink()
    orig.symlink_to("refs/heads/other")
    assert sf.source_fingerprint(root)["refs"] != first["refs"]


def test_large_fetch_head_is_fingerprinted_not_refused(tmp_path: Path) -> None:
    """git fetch writes one FETCH_HEAD line per ref; many refs pass 1 MiB (native review)."""
    root = _new_repo(tmp_path / "repo", {"a.txt": b"a\n"})
    head = _git(root, "rev-parse", "HEAD")
    fetch_head = Path(_git(root, "rev-parse", "--path-format=absolute", "--git-path", "FETCH_HEAD"))
    line = f"{head}\tnot-for-merge\tbranch 'feature/%06d' of https://example.invalid/r\n"
    fetch_head.write_text("".join(line % i for i in range(12000)))
    assert fetch_head.stat().st_size > (1 << 20)  # precondition
    first = sf.source_fingerprint(root)
    fetch_head.write_text("".join(line % i for i in range(12001)))
    assert sf.source_fingerprint(root)["refs"] != first["refs"]


def test_absent_and_literal_sentinel_root_refs_differ(tmp_path: Path) -> None:
    """The root-ref value names its kind, so no file content can spell "absent"."""
    root = _new_repo(tmp_path / "repo", {"a.txt": b"a\n"})
    orig = Path(_git(root, "rev-parse", "--path-format=absolute", "--git-path", "ORIG_HEAD"))
    assert not orig.exists()  # precondition
    absent = sf.source_fingerprint(root)["refs"]
    for spelling in (b"<absent>", b"absent\0", b""):
        orig.write_bytes(spelling)
        assert sf.source_fingerprint(root)["refs"] != absent, spelling


@pytest.mark.skipif(not hasattr(os, "mkfifo"), reason="no FIFOs on this platform")
def test_read_regular_at_never_opens_a_fifo(tmp_path: Path, monkeypatch) -> None:
    """lstat first: a special file is classified without being opened (native review)."""
    fifo = tmp_path / "fifo"
    os.mkfifo(fifo)
    assert not fifo.is_file()  # precondition
    opened: list[object] = []
    real_open = os.open
    fd = real_open(tmp_path, os.O_RDONLY | os.O_DIRECTORY)
    monkeypatch.setattr(sf.os, "open", lambda *a, **k: opened.append(a[0]) or real_open(*a, **k))
    try:
        with pytest.raises(sf._NotRegularFile):
            sf._read_regular_at(fd, b"fifo")
    finally:
        monkeypatch.undo()
        os.close(fd)
    assert opened == []


def test_sibling_worktree_removal_is_released(tmp_path: Path) -> None:
    """Part 1's commondir race (native review) has no reader under design B: a
    sibling's admin dir is released entirely, so its removal at any moment passes."""
    root = _new_repo(tmp_path / "repo", {"a.txt": b"a\n"})
    sibling = tmp_path / "sibling"
    _git(root, "worktree", "add", "-q", "-b", "side", str(sibling))
    admin = Path(_git(root, "rev-parse", "--path-format=absolute", "--git-common-dir")) / "worktrees" / "sibling"
    assert (admin / "commondir").is_file()  # precondition
    baseline = sf.source_fingerprint(root)
    shutil.rmtree(admin)
    assert sf.changed_components(baseline, sf.source_fingerprint(root)) == []


# --- Codex #2227 part 1 pass 1 (ported) --------------------------------------


def _fingerprint_in_child(root: Path, timeout_seconds: int) -> subprocess.CompletedProcess[str]:
    probe = textwrap.dedent(
        """
        import sys
        from pathlib import Path
        sys.path.insert(0, sys.argv[1])
        from lib import source_fingerprint as sf
        sf.GIT_TIMEOUT_SECONDS = int(sys.argv[3])
        try:
            fp = sf.source_fingerprint(Path(sys.argv[2]))
        except sf.Refused as exc:
            print("REFUSED", exc)
        else:
            print("FINGERPRINTED")
            print("FILES", fp["files"])
        """
    )
    try:
        return subprocess.run(
            [sys.executable, "-c", probe, str(ROOT), str(root), str(timeout_seconds)],
            capture_output=True, text=True, timeout=DEADLINE,
        )
    except subprocess.TimeoutExpired:
        pytest.fail(f"source_fingerprint blocked for {DEADLINE}s")


def _files_in_child(root: Path) -> str:
    """The files digest, computed in a child the test abandons if it blocks."""
    proc = _fingerprint_in_child(root, timeout_seconds=sf.GIT_TIMEOUT_SECONDS)
    assert proc.returncode == 0, proc.stderr
    lines = proc.stdout.splitlines()
    assert lines[:1] == ["FINGERPRINTED"], proc.stdout
    return lines[1].removeprefix("FILES ")


@pytest.mark.skipif(not hasattr(os, "mkfifo"), reason="needs os.mkfifo")
def test_tracked_path_replaced_by_a_fifo_is_bound_by_type_and_mode(tmp_path: Path) -> None:
    """Codex #2227 pass 3: run in a child, so a regression to a blocking open fails, not hangs."""
    root = _new_repo(tmp_path / "repo", {"a.txt": b"a\n", "b.txt": b"b\n"})
    before = _files_in_child(root)
    (root / "b.txt").unlink()
    os.mkfifo(root / "b.txt")
    os.chmod(root / "b.txt", 0o644)  # explicit: mkfifo's mode is masked by the umask
    assert (root / "b.txt").is_fifo()  # precondition: a tracked path, now a FIFO with no writer
    as_fifo = _files_in_child(root)
    assert as_fifo != before
    os.chmod(root / "b.txt", 0o600)
    assert stat.S_IMODE(os.lstat(root / "b.txt").st_mode) == 0o600  # precondition: the mode moved
    assert _files_in_child(root) != as_fifo, "a FIFO's mode is not bound"


@pytest.mark.skipif(not hasattr(os, "mkfifo"), reason="needs os.mkfifo")
@pytest.mark.parametrize("name", ["CHERRY_PICK_HEAD", "REVERT_HEAD", "index"])
def test_a_fifo_git_itself_reads_refuses_within_the_bound(tmp_path: Path, name: str) -> None:
    """Codex #2227 pass 1: git status itself opens these, so the bound is on git, not only on our reads."""
    root = _new_repo(tmp_path / "repo", {"a.txt": b"a\n"})
    path = Path(_git(root, "rev-parse", "--path-format=absolute", "--git-path", name))
    if path.exists():
        path.unlink()
    os.mkfifo(path)
    assert path.is_fifo()  # precondition: no writer, so a blocking open never returns
    proc = _fingerprint_in_child(root, timeout_seconds=3)
    assert proc.returncode == 0, proc.stderr
    assert proc.stdout.startswith("REFUSED"), proc.stdout
    if name == "index":
        assert "git did not answer within 3 s" in proc.stdout, proc.stdout


def test_the_git_bound_is_one_named_generous_constant() -> None:
    # Measured 2026-12-24: the slowest single call was 12.3 s on a loaded host.
    assert sf.GIT_TIMEOUT_SECONDS >= 60


def test_a_directory_symlinks_target_vanishing_does_not_move_the_fingerprint(tmp_path: Path) -> None:
    """Codex #2227 pass 1 HIGH: os.walk lists a link by its TARGET's type."""
    root = _new_repo(tmp_path / "repo", {"a.txt": b"a\n"})
    outside = tmp_path / "outside"
    outside.mkdir()
    (root / "linked").symlink_to(outside, target_is_directory=True)
    assert "linked" in next(os.walk(root))[1]  # precondition: walked as a directory today
    first = sf.source_fingerprint(root)
    outside.rmdir()
    assert "linked" in next(os.walk(root))[2]  # precondition: now walked as a file
    assert sf.source_fingerprint(root) == first
    outside.write_bytes(b"now a file\n")
    assert sf.source_fingerprint(root) == first


def test_symlinked_orig_head_to_an_invalid_ref_name_refuses(tmp_path: Path) -> None:
    """Codex #2227 pass 1 HIGH: git follows a refs/ link whose name is invalid, so text cannot bind it."""
    root = _new_repo(tmp_path / "repo", {"a.txt": b"a\n"})
    orig_head = Path(_git(root, "rev-parse", "--path-format=absolute", "--git-path", "ORIG_HEAD"))
    if orig_head.exists() or orig_head.is_symlink():
        orig_head.unlink()
    orig_head.symlink_to("refs/heads/topic.lock")
    proc = subprocess.run(["git", "check-ref-format", "refs/heads/topic.lock"], check=False)
    assert proc.returncode != 0  # precondition: git itself rejects the name
    with pytest.raises(sf.Refused, match="symlink to something other than a ref"):
        sf.source_fingerprint(root)


def test_nested_repository_probes_never_open_a_checkout_path_by_name(tmp_path: Path, monkeypatch) -> None:
    """Codex #2227 passes 1-2: probes open beneath the root, and pointer targets without following links."""
    root = _new_repo(tmp_path / "repo", {"a.txt": b"a\n"})
    nested = _new_repo(root / "vendor" / "nested", {"n.txt": b"n\n"})
    external = _new_repo(tmp_path / "external", {"e.txt": b"e\n"})  # a distinct pointer target
    pointer = root / "vendor" / "pointer"
    pointer.mkdir()
    (pointer / ".git").write_text(f"gitdir: {external / '.git'}\n")
    opened: list[Path] = []
    real_open_dir = sf._open_dir

    def recording(path: Path) -> int | None:
        opened.append(Path(path))
        return real_open_dir(path)

    monkeypatch.setattr(sf, "_open_dir", recording)
    sf.source_fingerprint(root)
    # The checkout's own git dir is a location the run trusts; the working tree is not.
    in_tree = [p for p in opened if p != root and root in p.parents and root / ".git" not in (p, *p.parents)]
    assert in_tree == [], in_tree
    assert [p for p in opened if external in (p, *p.parents)] == []
    root_fd = real_open_dir(root)
    assert root_fd is not None
    try:
        assert sf._is_nested_git_repo(root, root_fd, "vendor/nested") is True  # precondition
        assert sf._is_nested_git_repo(root, root_fd, "vendor/pointer") is True  # precondition
    finally:
        os.close(root_fd)
    assert nested.is_dir()


def test_streamed_file_hash_equals_the_framed_bytes(tmp_path: Path) -> None:
    import hashlib

    (tmp_path / "f").write_bytes(b"x" * (3 << 20) + b"tail")
    fd = os.open(tmp_path, os.O_RDONLY | os.O_DIRECTORY)
    try:
        streamed = hashlib.sha256()
        sf._hash_entry_at(streamed, fd, b"f")
    finally:
        os.close(fd)
    framed = hashlib.sha256()
    sf._frame(framed, b"MODE", str(os.lstat(tmp_path / "f").st_mode).encode())
    sf._frame(framed, b"FILE", (tmp_path / "f").read_bytes())
    assert streamed.hexdigest() == framed.hexdigest()


# --- Codex #2227 part 1 pass 2 ----------------------------------------------


@pytest.mark.skipif(os.geteuid() == 0, reason="root reads mode-000 paths")
@pytest.mark.parametrize("form", ["relative", "absolute"])
def test_a_gitdir_pointer_through_a_checkout_symlink_is_never_followed(tmp_path: Path, form: str) -> None:
    """HIGH: a nested .git file naming ../alias/meta, alias a checkout symlink to outside."""
    root = _new_repo(tmp_path / "repo", {"a.txt": b"a\n"})
    outside = tmp_path / "outside"
    (outside / "meta").mkdir(parents=True)
    (outside / "meta" / "HEAD").write_text("ref: refs/heads/main\n")  # a regular HEAD, not a repository
    vendor = root / "vendor"
    (vendor / "pointer").mkdir(parents=True)
    (vendor / "alias").symlink_to(outside, target_is_directory=True)
    target = "../alias/meta" if form == "relative" else str(vendor / "alias" / "meta")
    (vendor / "pointer" / ".git").write_text(f"gitdir: {target}\n")
    (outside / "meta").chmod(0o000)  # any read through the link would refuse "unreadable"
    try:
        assert (vendor / "alias").is_symlink()  # precondition: the pointer's path crosses a checkout link
        sf.source_fingerprint(root)
        root_fd = sf._open_dir(root)
        assert root_fd is not None
        try:
            assert sf._is_nested_git_repo(root, root_fd, "vendor/pointer") is False
        finally:
            os.close(root_fd)
    finally:
        (outside / "meta").chmod(0o755)


def test_a_replaced_ancestor_is_recorded_by_its_full_prefix(tmp_path: Path) -> None:
    """HIGH: a/a/file - replacing the outer a or the inner a must not hash alike."""
    outer = _new_repo(tmp_path / "outer", {"a/a/file": b"f\n"})
    inner = _new_repo(tmp_path / "inner", {"a/a/file": b"f\n"})
    shutil.rmtree(outer / "a")
    (outer / "a").write_bytes(b"same\n")
    shutil.rmtree(inner / "a" / "a")
    (inner / "a" / "a").write_bytes(b"same\n")
    os.chmod(outer / "a", 0o644)
    os.chmod(inner / "a" / "a", 0o644)
    # Precondition: the old record (ANCESTOR-NOTDIR + the name "a" + the same file) was identical.
    assert (outer / "a").read_bytes() == (inner / "a" / "a").read_bytes()
    assert sf.source_fingerprint(outer)["files"] != sf.source_fingerprint(inner)["files"]


def test_a_directory_replaced_by_a_file_is_read_once(tmp_path: Path, monkeypatch) -> None:
    """MEDIUM: the replacement was re-read for every tracked descendant."""
    root = _new_repo(tmp_path / "repo", {f"pkg/f{i}.txt": b"x\n" for i in range(40)})
    before = sf.source_fingerprint(root)
    shutil.rmtree(root / "pkg")
    (root / "pkg").write_bytes(b"replacement\n")
    reads: list[bytes] = []
    real = sf._hash_entry_at

    def counting(digest, dir_fd, name):
        reads.append(name)
        return real(digest, dir_fd, name)

    monkeypatch.setattr(sf, "_hash_entry_at", counting)
    after = sf.source_fingerprint(root)
    assert after["files"] != before["files"]
    # Once for the tracked descendants, once as the untracked file git lists.
    assert reads.count(b"pkg") <= 2, reads.count(b"pkg")
    (root / "pkg").write_bytes(b"different replacement\n")
    monkeypatch.setattr(sf, "_hash_entry_at", real)
    assert sf.source_fingerprint(root)["files"] != after["files"]


@pytest.mark.skipif(os.geteuid() == 0, reason="root ignores directory read permission")
@pytest.mark.skipif(not hasattr(os, "O_PATH"), reason="search-only traversal needs O_PATH (Linux only)")
def test_a_searchable_unreadable_parent_does_not_block_the_fingerprint(tmp_path: Path) -> None:
    """MEDIUM: fingerprinting the root opened root.parent, which needs read permission."""
    parent = tmp_path / "parent"
    root = _new_repo(parent / "repo", {"a.txt": b"a\n"})
    # A non-ignored linked worktree inside the checkout: its .git file holds an
    # ABSOLUTE gitdir: through the search-only parent (native review MEDIUM).
    _git(root, "worktree", "add", "-q", "-b", "inner", str(root / "inner"))
    assert (root / "inner" / ".git").read_text().startswith(f"gitdir: {root}")  # precondition
    first = sf.source_fingerprint(root)
    parent.chmod(0o311)  # search, no listing
    try:
        with pytest.raises(PermissionError):
            os.listdir(parent)  # precondition
        assert sf.source_fingerprint(root) == first
    finally:
        parent.chmod(0o755)


def test_a_git_timeout_names_the_git_verb(tmp_path: Path, monkeypatch) -> None:
    """MEDIUM: the message named -C's argument, not the command."""

    def timing_out(argv, **kwargs):
        raise subprocess.TimeoutExpired(argv, kwargs.get("timeout"))

    monkeypatch.setattr(sf.subprocess, "run", timing_out)
    with pytest.raises(sf.Refused) as excinfo:
        sf._run_git(tmp_path, ("status", "--porcelain=v1"))
    message = str(excinfo.value)
    assert f"git did not answer within {sf.GIT_TIMEOUT_SECONDS} s (git status)" in message, message
    assert sf._git_verb(["git", "-c", "a=b", "-C", "/x", "--git-dir", "/y", "for-each-ref"]) == "for-each-ref"


def test_the_directory_walk_never_lists_a_directory_by_path(tmp_path: Path, monkeypatch) -> None:
    """MEDIUM: os.walk stats symlink targets to classify them; the walk is by descriptor."""
    root = _new_repo(tmp_path / "repo", {"d/e/f.txt": b"f\n"})
    (root / "link").symlink_to(tmp_path / "nowhere", target_is_directory=True)
    calls: list[object] = []
    real = os.scandir

    def recording(arg=None):
        calls.append(arg)
        return real(arg)

    monkeypatch.setattr(sf.os, "scandir", recording)
    dirs = sf._non_ignored_worktree_dirs(root)
    assert dirs == ["d", "d/e"], dirs
    assert calls and all(isinstance(arg, int) for arg in calls), calls


@pytest.mark.skipif(not hasattr(os, "fork"), reason="needs a child process with its own rlimit")
def test_a_wide_checkout_fingerprints_under_a_low_descriptor_limit(tmp_path: Path) -> None:
    """Native review HIGH: the level walk held one descriptor per directory of two levels."""
    root = _new_repo(tmp_path / "repo", {f"d{i:03d}/s/f.txt": b"x\n" for i in range(300)})
    probe = textwrap.dedent(
        """
        import resource, sys
        from pathlib import Path
        sys.path.insert(0, sys.argv[1])
        from lib import source_fingerprint as claude_run
        hard = resource.getrlimit(resource.RLIMIT_NOFILE)[1]
        resource.setrlimit(resource.RLIMIT_NOFILE, (64, hard))
        try:
            fp = claude_run.source_fingerprint(Path(sys.argv[2]))
        except claude_run.Refused as exc:
            print("REFUSED", exc)
        else:
            print("FINGERPRINTED", len(claude_run._non_ignored_worktree_dirs(Path(sys.argv[2]))))
        """
    )
    proc = subprocess.run(
        [sys.executable, "-c", probe, str(ROOT), str(root)], capture_output=True, text=True, timeout=120,
    )
    assert proc.returncode == 0, proc.stderr
    assert proc.stdout.strip() == "FINGERPRINTED 600", proc.stdout


# --- Codex #2227 part 1 pass 3 (ruled into the single PR, rev 109) ----------


def test_nested_repository_checks_never_ask_git_to_resolve_a_path(tmp_path: Path, monkeypatch) -> None:
    """HIGH 1: git resolving the .git pathname a second time could be steered by a swap."""
    root = _new_repo(tmp_path / "repo", {"a.txt": b"a\n"})
    _new_repo(root / "vendor" / "nested", {"n.txt": b"n\n"})
    external = _new_repo(tmp_path / "external", {"e.txt": b"e\n"})
    (root / "vendor" / "pointer").mkdir()
    (root / "vendor" / "pointer" / ".git").write_text(f"gitdir: {external / '.git'}\n")
    calls: list[list[str]] = []
    real = sf.subprocess.run

    def recording(argv, *args, **kwargs):
        calls.append([str(a) for a in argv])
        return real(argv, *args, **kwargs)

    monkeypatch.setattr(sf.subprocess, "run", recording)
    root_fd = sf._open_dir(root)
    assert root_fd is not None
    try:
        assert sf._is_nested_git_repo(root, root_fd, "vendor/nested") is True
        assert sf._is_nested_git_repo(root, root_fd, "vendor/pointer") is True
        assert sf._is_nested_git_repo(root, root_fd, "vendor") is False
    finally:
        os.close(root_fd)
    assert calls == [], calls


def test_a_nested_check_follows_a_commondir_beneath_its_descriptor(tmp_path: Path) -> None:
    """HIGH 1: a linked worktree's admin dir has no objects/ or refs/ of its own."""
    root = _new_repo(tmp_path / "repo", {"a.txt": b"a\n"})
    _git(root, "worktree", "add", "-q", "-b", "inner", str(root / "inner"))
    assert (root / ".git" / "worktrees" / "inner" / "commondir").is_file()  # precondition
    assert not (root / ".git" / "worktrees" / "inner" / "objects").exists()  # precondition
    root_fd = sf._open_dir(root)
    assert root_fd is not None
    try:
        assert sf._is_nested_git_repo(root, root_fd, "inner") is True
    finally:
        os.close(root_fd)


@pytest.mark.parametrize("readable", [True, False])
def test_an_unrelated_external_pointer_target_is_not_nested_and_never_refuses(
    tmp_path: Path, readable: bool
) -> None:
    """HIGH 2: a .git file may name any directory; a regular HEAD alone is not a repository."""
    root = _new_repo(tmp_path / "repo", {"a.txt": b"a\n"})
    outside = tmp_path / "outside"
    outside.mkdir()
    (outside / "HEAD").write_text("ref: refs/heads/main\n")
    assert not (outside / "objects").exists() and not (outside / "refs").exists()  # precondition
    (root / "pointer").mkdir()
    (root / "pointer" / "kept.txt").write_text("k\n")
    (root / "pointer" / ".git").write_text(f"gitdir: {outside}\n")
    if not readable:
        if os.geteuid() == 0:
            pytest.skip("root reads mode-000 files")
        (outside / "HEAD").chmod(0o000)
    try:
        sf.source_fingerprint(root)
        root_fd = sf._open_dir(root)
        assert root_fd is not None
        try:
            assert sf._is_nested_git_repo(root, root_fd, "pointer") is False
        finally:
            os.close(root_fd)
        assert "pointer" in sf._non_ignored_worktree_dirs(root)  # walked and bound as ordinary content
    finally:
        (outside / "HEAD").chmod(0o644)


@pytest.mark.parametrize("subdir,name", [("info", "exclude"), ("hooks", "pre-commit")])
def test_a_git_dir_subdirectory_replaced_by_a_link_is_never_read_through(
    tmp_path: Path, subdir: str, name: str
) -> None:
    """HIGH 3: git-dir reads walk from the held git-dir descriptor without following links."""
    root = _new_repo(tmp_path / "repo", {"a.txt": b"a\n"})
    if subdir == "hooks":
        _git(root, "config", "--unset", "core.hooksPath")  # the disposable repo points hooks at /dev/null
    outside = tmp_path / "outside"
    outside.mkdir()
    (outside / name).write_text("first\n")
    git_dir = root / ".git"
    shutil.rmtree(git_dir / subdir, ignore_errors=True)
    (git_dir / subdir).symlink_to(outside, target_is_directory=True)
    assert (git_dir / subdir / name).read_text() == "first\n"  # precondition: the path reads through
    before = sf.source_fingerprint(root)
    (outside / name).write_text("second, outside the repository\n")
    after = sf.source_fingerprint(root)
    assert after == before, sf.changed_components(before, after)
    other = tmp_path / "other"
    other.mkdir()
    (git_dir / subdir).unlink()
    (git_dir / subdir).symlink_to(other, target_is_directory=True)
    assert sf.source_fingerprint(root) != before  # the link itself is bound by its text


def test_every_git_dir_read_is_anchored_while_fingerprinting(tmp_path: Path, monkeypatch) -> None:
    """HIGH 3: no git-dir file or directory is opened by its full pathname."""
    root = _new_repo(tmp_path / "repo", {"a.txt": b"a\n"})
    (root / ".git" / "info").mkdir(exist_ok=True)
    (root / ".git" / "info" / "exclude").write_text("*.tmp\n")
    by_path: list[str] = []
    real_open = sf.os.open

    def recording(path, flags, mode=0o777, *, dir_fd=None):
        if dir_fd is None and isinstance(path, (str, Path)) and str(path) not in ("/",):
            by_path.append(str(path))
        return real_open(path, flags, mode, dir_fd=dir_fd)

    monkeypatch.setattr(sf.os, "open", recording)
    sf.source_fingerprint(root)
    # Only the trusted directories themselves are opened by name, once each.
    assert set(by_path) <= {str(root), str(root / ".git")}, sorted(set(by_path))
