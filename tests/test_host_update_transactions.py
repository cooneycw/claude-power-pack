"""Bounded pipe handshakes pin real lock ordering, not scheduler timing."""

from __future__ import annotations

import errno
import json
import os
import select
import shutil
import stat
import subprocess
import sys
from contextlib import contextmanager
from dataclasses import replace
from pathlib import Path

import pytest

from lib.disposable_git import isolated_git_environment
from lib.host_update import scope as scope_mod
from lib.host_update import store
from lib.host_update.driver import inspect, refresh
from lib.host_update.fixture import FixtureAdapter
from lib.host_update.models import AdapterError, Revision, State
from lib.host_update.scope import Scope
from tests.test_host_update_adapters import isolated_host_update_env
from tests.test_host_update_core import Case, tree_snapshot

pytestmark = pytest.mark.skipif(shutil.which("git") is None, reason="requires git for real source binding")
ROOT = Path(__file__).absolute().parents[1]

# Events: A = attempted lock, B = actual flock EAGAIN, H = lock granted.
# The worker waits for a release byte before entering any publication code.
WORKER = r'''
import errno, fcntl, json, os, sys
from contextlib import contextmanager
from dataclasses import asdict
from pathlib import Path
from lib.host_update import store
from lib.host_update.driver import refresh
from lib.host_update.fixture import FixtureAdapter
from lib.host_update.models import Request, Revision
root, raw, revision, event, release, bypass = sys.argv[1:]
event, release = int(event), int(release)
spec = json.loads(raw)
original_flock = fcntl.flock
reported = False
def observed_flock(*args):
    global reported
    try:
        return original_flock(*args)
    except OSError as exc:
        if exc.errno in (errno.EAGAIN, errno.EACCES) and not reported:
            os.write(event, b'B')
            reported = True
        raise
fcntl.flock = observed_flock
original = store.locked
@contextmanager
def synchronized(scope, request, *, write):
    os.write(event, b'A')
    if bypass == 'yes':
        os.write(event, b'H')
        os.read(release, 1)
        yield True
    else:
        with original(scope, request, write=write) as held:
            os.write(event, b'H')
            os.read(release, 1)
            yield held
store.locked = synchronized
import lib.host_update.driver as driver
driver.locked = synchronized
request = Request(Revision(revision, Path(root)/spec['source']), lock_timeout_seconds=10)
result = refresh(FixtureAdapter(Path(root), spec), request)
print(json.dumps(asdict(result)))
'''


class Worker:
    def __init__(self, case, spec, revision, *, bypass=False):
        event_r, event_w = os.pipe()
        release_r, release_w = os.pipe()
        self.event_fd, self.release_fd = event_r, release_w
        self.proc = subprocess.Popen(
            [sys.executable, "-c", WORKER, str(case.root), json.dumps(spec), revision,
             str(event_w), str(release_r), "yes" if bypass else "no"],
            cwd=ROOT, env=isolated_host_update_env(), pass_fds=(event_w, release_r),
            stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True,
        )
        os.close(event_w)
        os.close(release_r)

    def event(self):
        ready, _, _ = select.select([self.event_fd], [], [], 10)
        assert ready, "worker did not reach synchronization point within deadline"
        event = os.read(self.event_fd, 1)
        assert event, "worker exited before synchronization point"
        return event

    def release(self):
        os.write(self.release_fd, b"R")

    def finish(self):
        output, error = self.proc.communicate(timeout=10)
        assert self.proc.returncode == 0, error
        value = json.loads(output)
        assert value["exit_code"] == 0, value
        return value

    def close(self):
        if self.proc.poll() is None:
            self.proc.kill()
            self.proc.communicate(timeout=5)
        os.close(self.event_fd)
        os.close(self.release_fd)


def ordered_pair(case, first_spec, first_revision, second_spec, second_revision, *, bypass=False):
    first = Worker(case, first_spec, first_revision, bypass=bypass)
    second = None
    try:
        assert first.event() == b"A"
        assert first.event() == b"H"
        second = Worker(case, second_spec, second_revision, bypass=bypass)
        assert second.event() == b"A"
        # First really owns the lock; B comes from the second process's actual
        # EAGAIN, not an elapsed-time assumption or a sleep in the parent.
        assert second.event() == b"B", "second copier entered without waiting for held flock"
        first.release()
        assert second.event() == b"H"
        first_result = first.finish()
        second.release()
        return first_result, second.finish()
    finally:
        first.close()
        if second:
            second.close()


def test_verify_no_lock_is_byte_identical_even_when_tree_is_unwritable(tmp_path):
    case = Case(tmp_path / "fixture")
    assert refresh(case.adapter(), case.request()).exit_code == 0
    lock = case.root / "a/.install.lock"
    lock.unlink()
    assert not lock.exists()
    parent = case.root / "a"
    parent.chmod(0o500)
    try:
        if os.geteuid() != 0:
            with pytest.raises(PermissionError):
                (parent / "write-precondition").write_bytes(b"must fail")
        before = tree_snapshot(parent)
        result = inspect(case.adapter(), case.request())
        assert result.exit_code == 0
        assert not lock.exists()
        assert tree_snapshot(parent) == before
    finally:
        parent.chmod(0o700)


def test_no_lock_control_fails_on_always_create_lock_mutation(tmp_path, monkeypatch):
    case = Case(tmp_path / "fixture")
    assert refresh(case.adapter(), case.request()).exit_code == 0
    lock = case.root / "a/.install.lock"
    lock.unlink()
    assert not lock.exists()
    before = tree_snapshot(case.root / "a")
    original = store.locked

    @contextmanager
    def bad(scope, request, *, write):
        with original(scope, request, write=True) as held:
            yield held

    monkeypatch.setattr(store, "locked", bad)
    assert inspect(case.adapter(), case.request()).exit_code == 0
    with pytest.raises(AssertionError):
        assert tree_snapshot(case.root / "a") == before
    assert lock.exists(), "the planted mutation must really have created a file"


def test_real_exclusive_holder_makes_verify_unknown_without_writes(tmp_path):
    case = Case(tmp_path / "fixture")
    assert refresh(case.adapter(), case.request()).exit_code == 0
    worker = Worker(case, case.spec(), case.revision)
    try:
        assert worker.event() == b"A" and worker.event() == b"H"
        before = tree_snapshot(case.root / "a")
        result = inspect(case.adapter(), case.request(lock_timeout_seconds=0.05))
        assert result.exit_code == 4 and "deadline" in result.reason
        assert tree_snapshot(case.root / "a") == before
        worker.release()
        worker.finish()
    finally:
        worker.close()


@pytest.mark.parametrize("reverse", [False, True])
def test_same_package_two_revisions_end_in_one_complete_revision(tmp_path, reverse):
    case = Case(tmp_path / "fixture")
    revision_one = case.revision
    snapshot_one = case.root / "source-v1"
    subprocess.run(["git", "clone", "-q", "--no-hardlinks", str(case.source), str(snapshot_one)],
                   env=isolated_git_environment(), check=True, timeout=10)
    (case.source / "topic/SKILL.md").write_bytes(b"skill v2\n")
    (case.source / "topic/guide.md").write_bytes(b"guide v2\n")
    revision_two = case.commit()
    assert (snapshot_one / "topic/SKILL.md").read_bytes() != (case.source / "topic/SKILL.md").read_bytes()
    assert (snapshot_one / "topic/guide.md").read_bytes() != (case.source / "topic/guide.md").read_bytes()
    one = dict(case.spec(), source="source-v1")
    two = case.spec()
    order = [(one, revision_one), (two, revision_two)]
    if reverse:
        order.reverse()
    first, second = ordered_pair(case, *order[0], *order[1])
    assert first["revision"] == order[0][1] and second["revision"] == order[1][1]
    spec, revision = order[1]
    request = replace(case.request(), revision=Revision(revision, case.root / spec["source"]))
    assert inspect(FixtureAdapter(case.root, spec), request).exit_code == 0
    installed = case.root / "a/skills/topic"
    expected_root = case.root / spec["source"] / "topic"
    assert (installed / "SKILL.md").read_bytes() == (expected_root / "SKILL.md").read_bytes()
    assert (installed / "references/guide.md").read_bytes() == (expected_root / "guide.md").read_bytes()
    ledger = json.loads((case.root / "a/skills/.managed/ownership.json").read_bytes())
    assert ledger["adapters"]["fixture-a"]["topic"]["revision"] == revision


def test_concurrency_handshake_rejects_unlocked_copier_mutation(tmp_path):
    case = Case(tmp_path / "fixture")
    # The bad worker emits H without ever seeing EAGAIN. This deterministic
    # failure occurs before either worker is released into publication.
    with pytest.raises(AssertionError, match="without waiting"):
        ordered_pair(case, case.spec(), case.revision, case.spec(), case.revision, bypass=True)


def test_different_packages_shared_lock_and_ledger_preserve_both_updates(tmp_path):
    case = Case(tmp_path / "fixture", second_package=True)
    first = dict(case.spec(), packages=case.rows[:1])
    second = dict(case.spec(), harness="fixture-b", packages=case.rows[1:])
    assert first["packages"][0]["name"] != second["packages"][0]["name"]
    assert first["lock"] == second["lock"] and first["ledger"] == second["ledger"]
    ordered_pair(case, first, case.revision, second, case.revision)
    for spec in (first, second):
        assert inspect(FixtureAdapter(case.root, spec), case.request()).exit_code == 0
    ledger = json.loads((case.root / "a/skills/.managed/ownership.json").read_bytes())
    assert set(ledger["adapters"]) == {"fixture-a", "fixture-b"}
    assert (case.root / "a/skills/topic/SKILL.md").is_file()
    assert (case.root / "a/skills/old/SKILL.md").is_file()


def test_shared_ledger_different_policy_locks_cannot_lose_record(tmp_path, monkeypatch):
    case = Case(tmp_path / "fixture", second_package=True)
    first = dict(case.spec(), packages=case.rows[:1])
    second = dict(case.spec(), harness="fixture-b", packages=case.rows[1:],
                  lock="a/second.lock", work="a/skills/.managed/work-b")
    assert first["ledger"] == second["ledger"] and first["lock"] != second["lock"]
    original = store._ledger_bytes
    interleaved = []

    def capture_then_interleave(scope, build):
        captured = original(scope, build)
        if scope.owner == "fixture-b" and not interleaved:
            result = refresh(FixtureAdapter(case.root, first), case.request(lock_timeout_seconds=0.05))
            interleaved.append(result)
        return captured

    monkeypatch.setattr(store, "_ledger_bytes", capture_then_interleave)
    result = refresh(FixtureAdapter(case.root, second), case.request())
    assert result.exit_code == 0 and len(interleaved) == 1
    if interleaved[0].exit_code:
        assert "deadline" in interleaved[0].reason, interleaved[0]
        assert refresh(FixtureAdapter(case.root, first), case.request()).exit_code == 0
    ledger = json.loads((case.root / "a/skills/.managed/ownership.json").read_bytes())
    assert set(ledger["adapters"]) == {"fixture-a", "fixture-b"}, "successful update lost its ownership record"
    for spec in (first, second):
        assert inspect(FixtureAdapter(case.root, spec), case.request()).exit_code == 0


@pytest.mark.parametrize("shared", ["ledger", "work"])
def test_shared_resource_serializes_different_policy_locks(tmp_path, shared):
    case = Case(tmp_path / "fixture", second_package=True)
    first = dict(case.spec(), packages=case.rows[:1])
    second = dict(case.spec(), harness="fixture-b", packages=case.rows[1:], lock="a/second.lock")
    if shared == "ledger":
        second["work"] = "a/skills/.managed/work-b"
    else:
        second["ledger"] = "a/skills/.managed/second-ledger.json"
    assert first["lock"] != second["lock"]
    assert first[shared] == second[shared]
    ordered_pair(case, first, case.revision, second, case.revision)
    for spec in (first, second):
        assert inspect(FixtureAdapter(case.root, spec), case.request()).exit_code == 0


def test_interrupted_publication_retains_backup_and_reports_unknown(tmp_path, monkeypatch):
    case = Case(tmp_path / "fixture")
    assert refresh(case.adapter(), case.request()).exit_code == 0
    original_bytes = (case.root / "a/skills/topic/SKILL.md").read_bytes()
    (case.source / "topic/SKILL.md").write_bytes(b"replacement\n")
    case.commit()
    original = Scope.rename

    def interrupted(self, source, target):
        original(self, source, target)
        if target == case.root / "a/skills/topic":
            raise OSError("fixture interruption after replacement")

    monkeypatch.setattr(Scope, "rename", interrupted)
    result = refresh(case.adapter(), case.request())
    assert result.exit_code == 1 and result.after.state == State.UNKNOWN
    pending = case.root / "a/skills/.managed/work/pending.json"
    assert pending.is_file()
    backups = list(pending.parent.glob("transaction-*/backup/topic/SKILL.md"))
    assert len(backups) == 1 and backups[0].read_bytes() == original_bytes
    observed = inspect(case.adapter(), case.request())
    assert observed.exit_code == 4 and observed.after.state == State.UNKNOWN


def test_mixed_revision_bytes_cannot_verify_current(tmp_path):
    case = Case(tmp_path / "fixture")
    assert refresh(case.adapter(), case.request()).exit_code == 0
    old_skill = (case.source / "topic/SKILL.md").read_bytes()
    (case.source / "topic/SKILL.md").write_bytes(b"new skill\n")
    (case.source / "topic/guide.md").write_bytes(b"new guide\n")
    case.commit()
    assert refresh(case.adapter(), case.request()).exit_code == 0
    installed = case.root / "a/skills/topic/SKILL.md"
    installed.write_bytes(old_skill)
    assert installed.read_bytes() != (case.source / "topic/SKILL.md").read_bytes()
    assert inspect(case.adapter(), case.request()).after.state == State.HAND_EDITED


def _fd_identity(fd: int) -> tuple[str, tuple[int, int]]:
    """Identify an open descriptor portably via POSIX fstat (no Linux procfs)."""
    info = os.fstat(fd)
    kind = "fsync_dir" if stat.S_ISDIR(info.st_mode) else "fsync_file"
    return kind, (info.st_dev, info.st_ino)


def _path_identity(path: Path) -> tuple[int, int]:
    """Return the stable POSIX (st_dev, st_ino) identity of a path without following symlinks."""
    info = os.lstat(path)
    return info.st_dev, info.st_ino


def _assert_publish_durability_order(
    events: list[tuple[str, object, object]],
    *,
    install_root_id: tuple[int, int],
    ledger_path: Path,
    pending_path: Path,
    expected_staged_files: set[tuple[int, int]],
    expected_staged_dirs: set[tuple[int, int]],
    expected_rename_parents: set[tuple[int, int]],
) -> None:
    """Assert strict POSIX durability barrier order across one store.publish() run.

    1. Every staged file is written and then os.fsync'd (w_idx < f_idx) BEFORE the first package rename.
    2. Every staged directory is os.fsync'd BEFORE the first package rename.
    3. Every rename parent directory (including newly created backup's parent) is os.fsync'd
       EXACTLY ONCE AFTER the last package rename and BEFORE ownership.json is written.
    4. ownership.json is written BEFORE pending.json is unlinked.
    """
    rename_indices = [idx for idx, ev in enumerate(events) if ev[0] == "rename"]
    assert rename_indices, "expected at least one package rename event"
    first_rename = rename_indices[0]
    last_rename = rename_indices[-1]

    ledger_indices = [idx for idx, ev in enumerate(events) if ev[0] == "write" and ev[1] == ledger_path]
    assert len(ledger_indices) == 1, f"expected 1 ledger write, got {ledger_indices}"
    ledger_idx = ledger_indices[0]

    unlink_indices = [idx for idx, ev in enumerate(events) if ev[0] == "unlink" and ev[1] == pending_path]
    assert len(unlink_indices) == 1, f"expected 1 pending unlink, got {unlink_indices}"
    unlink_idx = unlink_indices[0]

    assert last_rename < ledger_idx < unlink_idx, (
        f"expected last_rename({last_rename}) < ledger({ledger_idx}) < unlink({unlink_idx})"
    )

    write_idx_by_file: dict[tuple[int, int], int] = {}
    for idx, ev in enumerate(events):
        if ev[0] == "stage_write":
            assert isinstance(ev[1], tuple)
            write_idx_by_file[ev[1]] = idx

    missing_writes = expected_staged_files - write_idx_by_file.keys()
    assert not missing_writes, f"staged files missing stage_write event: {sorted(missing_writes)}"

    fsynced_after_write_before_rename: set[tuple[int, int]] = set()
    for idx, ev in enumerate(events):
        if ev[0] == "fsync_file" and idx < first_rename and isinstance(ev[1], tuple):
            write_idx = write_idx_by_file.get(ev[1])
            if write_idx is not None and write_idx < idx:
                fsynced_after_write_before_rename.add(ev[1])

    missing_files = expected_staged_files - fsynced_after_write_before_rename
    assert not missing_files, (
        f"staged files not fsync'd after write and before first rename: {sorted(missing_files)}"
    )

    fsynced_dirs_before_rename: set[tuple[int, int]] = {
        ev[1]
        for idx, ev in enumerate(events)
        if idx < first_rename and ev[0] == "fsync_dir" and isinstance(ev[1], tuple)
    }
    missing_staged_dirs = expected_staged_dirs - fsynced_dirs_before_rename
    assert not missing_staged_dirs, f"staged dirs not fsync'd before first rename: {sorted(missing_staged_dirs)}"

    assert install_root_id in expected_rename_parents, "install_root must be in expected_rename_parents"
    between_counts: dict[tuple[int, int], int] = {}
    for idx, ev in enumerate(events):
        if last_rename < idx < ledger_idx and ev[0] == "fsync_dir" and isinstance(ev[1], tuple):
            between_counts[ev[1]] = between_counts.get(ev[1], 0) + 1

    missing_parents = expected_rename_parents - between_counts.keys()
    assert not missing_parents, (
        f"rename parent dirs not fsync'd between last rename and ledger write: {sorted(missing_parents)}"
    )
    wrong_counts = {pid: between_counts[pid] for pid in expected_rename_parents if between_counts[pid] != 1}
    assert not wrong_counts, f"expected exactly 1 batched fsync per rename parent, got {wrong_counts}"


def _install_publish_tracer(
    monkeypatch: pytest.MonkeyPatch,
    install_root: Path,
) -> tuple[
    list[tuple[str, object, object]],
    set[tuple[int, int]],
    set[tuple[int, int]],
    set[tuple[int, int]],
    dict[str, int],
    list[tuple[int, int]],
]:
    """Attach POSIX inode-based tracers to Scope durability primitives."""
    events: list[tuple[str, object, object]] = []
    staged_files: set[tuple[int, int]] = set()
    staged_dirs: set[tuple[int, int]] = set()
    rename_parents: set[tuple[int, int]] = set()
    counters = {"per_rename_dir_fsyncs": 0}
    created_backup_parents: list[tuple[int, int]] = []

    real_fsync = os.fsync
    real_stage_write = Scope.stage_write
    real_rename = Scope.rename
    real_write = Scope.write
    real_unlink = Scope.unlink

    def traced_fsync(fd: int) -> None:
        real_fsync(fd)
        kind, identity = _fd_identity(fd)
        events.append((kind, identity, None))

    def traced_stage_write(self: Scope, path: Path, content: bytes, mode: int = 0o644) -> None:
        # Record stage_write immediately after the file is created and written (before any batch fsync).
        before_events = len(events)
        real_stage_write(self, path, content, mode)
        fid = _path_identity(path)
        staged_files.add(fid)
        cur = path.parent
        work_root = self.policy.work_root
        while cur != work_root and cur.is_relative_to(work_root):
            if cur.name == "staged" or cur.parent.name == "staged" or "staged" in cur.parts:
                staged_dirs.add(_path_identity(cur))
            if cur.name == "staged":
                break
            cur = cur.parent
        # Insert stage_write before any batch flush that may have triggered at the end of stage_write.
        events.insert(before_events, ("stage_write", fid, path))

    def traced_rename(self: Scope, source: Path, target: Path) -> None:
        created_dst = not target.parent.exists()
        before_fsyncs = sum(1 for ev in events if ev[0] == "fsync_dir")
        real_rename(self, source, target)
        after_fsyncs = sum(1 for ev in events if ev[0] == "fsync_dir")
        counters["per_rename_dir_fsyncs"] += after_fsyncs - before_fsyncs
        rename_parents.add(_path_identity(source.parent))
        rename_parents.add(_path_identity(target.parent))
        if created_dst and target.parent.resolve() != install_root.resolve():
            parent_of_created = _path_identity(target.parent.parent)
            rename_parents.add(parent_of_created)
            created_backup_parents.append(parent_of_created)
        events.append(("rename", source.resolve(), target.resolve()))

    def traced_write(self: Scope, path: Path, content: bytes, mode: int = 0o644) -> None:
        events.append(("write", path.resolve(), None))
        real_write(self, path, content, mode)

    def traced_unlink(self: Scope, path: Path) -> None:
        events.append(("unlink", path.resolve(), None))
        real_unlink(self, path)

    monkeypatch.setattr(scope_mod.os, "fsync", traced_fsync)
    monkeypatch.setattr(Scope, "stage_write", traced_stage_write)
    monkeypatch.setattr(Scope, "rename", traced_rename)
    monkeypatch.setattr(Scope, "write", traced_write)
    monkeypatch.setattr(Scope, "unlink", traced_unlink)
    return events, staged_files, staged_dirs, rename_parents, counters, created_backup_parents


@pytest.mark.parametrize("kick_enabled", [True, False], ids=["kick-on", "kick-off"])
def test_batched_publish_enforces_strict_fsync_barrier_ordering(tmp_path, monkeypatch, kick_enabled):
    """Every staged file/dir is fsync'd before package rename; rename parents fsync'd once before ledger."""
    case = Case(tmp_path / "fixture", second_package=True)
    # Seed an initial install so the second refresh exercises BOTH backup (newly created) and staged renames.
    assert refresh(case.adapter(), case.request()).exit_code == 0
    (case.source / "topic/SKILL.md").write_bytes(b"skill v2\n")
    (case.source / "old/SKILL.md").write_bytes(b"old v2\n")
    case.commit()

    kick_calls = 0
    native_kick = scope_mod._SYNC_FILE_RANGE
    if kick_enabled:
        if native_kick is not None:
            def counting_kick(fd: int, offset: int, nbytes: int, flags: int) -> int:
                nonlocal kick_calls
                kick_calls += 1
                return native_kick(fd, offset, nbytes, flags)

            monkeypatch.setattr(scope_mod, "_SYNC_FILE_RANGE", counting_kick)
    else:
        monkeypatch.setattr(scope_mod, "_SYNC_FILE_RANGE", None)

    install_root = (case.root / "a/skills").resolve()
    events, staged_files, staged_dirs, rename_parents, counters, created_backup_parents = _install_publish_tracer(
        monkeypatch, install_root
    )

    result = refresh(case.adapter(), case.request())
    assert result.exit_code == 0, result
    assert inspect(case.adapter(), case.request()).exit_code == 0
    assert len(staged_files) >= 3, f"expected staged files recorded, got {staged_files}"
    assert counters["per_rename_dir_fsyncs"] == 0, "Scope.rename must defer parent dir fsyncs inside deferred_dir_sync"
    assert created_backup_parents, "expected newly created transaction/backup directory to require parent barrier"
    if kick_enabled and sys.platform == "linux" and native_kick is not None:
        assert kick_calls >= len(staged_files), f"expected native sync_file_range exercised, got {kick_calls}"
    if not kick_enabled:
        assert kick_calls == 0

    install_root_id = _path_identity(install_root)
    ledger_path = (case.root / "a/skills/.managed/ownership.json").resolve()
    pending_path = (case.root / "a/skills/.managed/work/pending.json").resolve()
    _assert_publish_durability_order(
        events,
        install_root_id=install_root_id,
        ledger_path=ledger_path,
        pending_path=pending_path,
        expected_staged_files=staged_files,
        expected_staged_dirs=staged_dirs,
        expected_rename_parents=rename_parents,
    )

    # Negative mutation: dropping the newly created backup directory's parent (transaction dir) barrier must fail.
    tx_dir_id = created_backup_parents[0]
    last_rename = max(idx for idx, ev in enumerate(events) if ev[0] == "rename")
    ledger_idx = next(idx for idx, ev in enumerate(events) if ev[0] == "write" and ev[1] == ledger_path)
    mutated_events = [
        ev for idx, ev in enumerate(events)
        if not (last_rename < idx < ledger_idx and ev[0] == "fsync_dir" and ev[1] == tx_dir_id)
    ]
    assert len(mutated_events) == len(events) - 1
    with pytest.raises(AssertionError, match="rename parent dirs not fsync'd"):
        _assert_publish_durability_order(
            mutated_events,
            install_root_id=install_root_id,
            ledger_path=ledger_path,
            pending_path=pending_path,
            expected_staged_files=staged_files,
            expected_staged_dirs=staged_dirs,
            expected_rename_parents=rename_parents,
        )


def test_ordering_assertion_rejects_reordered_sync_after_rename(tmp_path, monkeypatch):
    """Negative mutation: moving sync_tree after rename keeps identical inodes and MUST fail strictly on order."""
    case = Case(tmp_path / "fixture")
    install_root = (case.root / "a/skills").resolve()
    events, staged_files, staged_dirs, rename_parents, _counters, _created = _install_publish_tracer(
        monkeypatch, install_root
    )

    real_sync_tree = Scope.sync_tree
    traced_rename = Scope.rename
    deferred_root: list[Path] = []

    def skipped_sync_tree(self: Scope, root: Path) -> None:
        # Planted reordering bug: do NOT sync staged files before package rename!
        deferred_root.append(root)

    def rename_then_sync(self: Scope, source: Path, target: Path) -> None:
        traced_rename(self, source, target)
        if deferred_root:
            # Flush AFTER rename instead of before -- identical (st_dev, st_ino), wrong order.
            real_sync_tree(self, target)
            deferred_root.clear()

    monkeypatch.setattr(Scope, "sync_tree", skipped_sync_tree)
    monkeypatch.setattr(Scope, "rename", rename_then_sync)

    result = refresh(case.adapter(), case.request())
    assert result.exit_code == 0, result
    assert len(staged_files) >= 2
    all_fsynced_files = {ev[1] for ev in events if ev[0] == "fsync_file"}
    assert staged_files <= all_fsynced_files, (
        "mutation must still observe identical staged-file inode fsyncs so rejection isolates ordering"
    )
    with pytest.raises(AssertionError, match="not fsync'd after write and before first rename"):
        _assert_publish_durability_order(
            events,
            install_root_id=_path_identity(install_root),
            ledger_path=(case.root / "a/skills/.managed/ownership.json").resolve(),
            pending_path=(case.root / "a/skills/.managed/work/pending.json").resolve(),
            expected_staged_files=staged_files,
            expected_staged_dirs=staged_dirs,
            expected_rename_parents=rename_parents,
        )


def test_stage_write_fsyncs_original_writable_descriptor_in_bounded_batches(tmp_path, monkeypatch):
    """Staged files are fsync'd on their original writable fd in bounded batches before close/rename."""
    case = Case(tmp_path / "fixture", second_package=True)
    assert refresh(case.adapter(), case.request()).exit_code == 0
    old_ledger = (case.root / "a/skills/.managed/ownership.json").read_bytes()
    old_skill = (case.root / "a/skills/topic/SKILL.md").read_bytes()

    (case.source / "topic/SKILL.md").write_bytes(b"skill v2 delayed writeback\n")
    (case.source / "topic/extra1.md").write_bytes(b"extra 1\n")
    (case.source / "topic/extra2.md").write_bytes(b"extra 2\n")
    case.rows[0]["members"]["extra1.md"] = {"source": "topic/extra1.md"}
    case.rows[0]["members"]["extra2.md"] = {"source": "topic/extra2.md"}
    (case.source / "old/SKILL.md").write_bytes(b"old v2\n")
    case.commit()

    # Part A: delayed writeback EIO bound specifically to an original writable staged fd is caught by publish().
    real_open = os.open
    real_close = os.close
    real_fsync = os.fsync
    writable_staged_fds: set[int] = set()
    injected = {"hit": False}

    def track_open(path, flags, *args, **kwargs):
        fd = real_open(path, flags, *args, **kwargs)
        if (flags & os.O_WRONLY) and (flags & os.O_CREAT) and (flags & os.O_EXCL) and str(path) == "SKILL.md":
            writable_staged_fds.add(fd)
        return fd

    def track_close(fd: int) -> None:
        writable_staged_fds.discard(fd)
        real_close(fd)

    def fail_original_writable_fsync(fd: int) -> None:
        if fd in writable_staged_fds and not injected["hit"]:
            injected["hit"] = True
            raise OSError(errno.EIO, "simulated delayed writeback error on original writable fd")
        real_fsync(fd)

    with monkeypatch.context() as patch:
        patch.setattr(scope_mod.os, "open", track_open)
        patch.setattr(scope_mod.os, "close", track_close)
        patch.setattr(scope_mod.os, "fsync", fail_original_writable_fsync)
        failed = refresh(case.adapter(), case.request())

    assert injected["hit"], "publish() must fsync the original writable staged fd before closing it"
    assert not writable_staged_fds, f"staged writable fds leaked on EIO: {writable_staged_fds}"
    assert failed.exit_code == 1 and failed.action == "failed" and failed.after.state == State.UNKNOWN
    assert (case.root / "a/skills/.managed/work/pending.json").is_file()
    assert (case.root / "a/skills/.managed/ownership.json").read_bytes() == old_ledger
    assert (case.root / "a/skills/topic/SKILL.md").read_bytes() == old_skill

    # Part B: with a tight batch limit of 2, open staged fds never exceed 2 and recovery converges cleanly.
    (case.root / "a/skills/.managed/work/pending.json").unlink()
    open_staged: set[int] = set()
    peak_open = 0
    fsynced_writable_fds = 0

    def track_batch_open(path, flags, *args, **kwargs):
        nonlocal peak_open
        fd = real_open(path, flags, *args, **kwargs)
        if (flags & os.O_WRONLY) and (flags & os.O_CREAT) and (flags & os.O_EXCL) and not str(path).startswith(".cpp-"):
            open_staged.add(fd)
            peak_open = max(peak_open, len(open_staged))
        return fd

    def track_batch_close(fd: int) -> None:
        open_staged.discard(fd)
        real_close(fd)

    def track_batch_fsync(fd: int) -> None:
        nonlocal fsynced_writable_fds
        if fd in open_staged:
            fsynced_writable_fds += 1
        real_fsync(fd)

    with monkeypatch.context() as patch:
        patch.setattr(scope_mod, "_stage_batch_limit", lambda: 2)
        patch.setattr(scope_mod.os, "open", track_batch_open)
        patch.setattr(scope_mod.os, "close", track_batch_close)
        patch.setattr(scope_mod.os, "fsync", track_batch_fsync)
        ok = refresh(case.adapter(), case.request())

    assert ok.exit_code == 0, ok
    assert peak_open == 2, f"expected bounded open staged fd batch of 2, got peak {peak_open}"
    assert fsynced_writable_fds >= 5, (
        f"expected all 5 staged files fsync'd on original writable fds, got {fsynced_writable_fds}"
    )
    assert not open_staged, f"staged fds leaked after refresh: {open_staged}"
    assert inspect(case.adapter(), case.request()).exit_code == 0


@pytest.mark.parametrize("fail_phase", ["sync_tree_file", "deferred_rename_dir"])
def test_fsync_fault_mid_publish_retains_pending_skips_ledger_and_recovers(tmp_path, monkeypatch, fail_phase):
    """An os.fsync failure mid-publish drains remaining parents, retains pending.json, and recovers safely."""
    case = Case(tmp_path / "fixture", second_package=True)
    assert refresh(case.adapter(), case.request()).exit_code == 0
    old_revision = case.revision
    old_ledger = (case.root / "a/skills/.managed/ownership.json").read_bytes()
    old_skill = (case.root / "a/skills/topic/SKILL.md").read_bytes()
    old_other = (case.root / "a/skills/old/SKILL.md").read_bytes()

    (case.source / "topic/SKILL.md").write_bytes(b"skill v2 after fault\n")
    (case.source / "old/SKILL.md").write_bytes(b"old v2 after fault\n")
    new_revision = case.commit()
    assert new_revision != old_revision

    real_fsync = os.fsync
    real_stage_write = Scope.stage_write
    real_rename = Scope.rename
    staged_file_ids: set[tuple[int, int]] = set()
    first_backup_dir_id: list[tuple[int, int]] = []
    expected_deferred_dirs: set[tuple[int, int]] = set()
    attempted_deferred_dirs: set[tuple[int, int]] = set()
    injected = {"hit": False}
    install_root = (case.root / "a/skills").resolve()

    def record_stage(self: Scope, path: Path, content: bytes, mode: int = 0o644) -> None:
        real_stage_write(self, path, content, mode)
        staged_file_ids.add(_path_identity(path))

    def record_rename(self: Scope, source: Path, target: Path) -> None:
        created_dst = not target.parent.exists()
        real_rename(self, source, target)
        expected_deferred_dirs.add(_path_identity(source.parent))
        expected_deferred_dirs.add(_path_identity(target.parent))
        if created_dst and target.parent.resolve() != install_root:
            expected_deferred_dirs.add(_path_identity(target.parent.parent))
            first_backup_dir_id.append(_path_identity(target.parent))

    def failing_fsync(fd: int) -> None:
        kind, identity = _fd_identity(fd)
        if kind == "fsync_dir" and identity in expected_deferred_dirs:
            attempted_deferred_dirs.add(identity)
        if not injected["hit"]:
            if fail_phase == "sync_tree_file" and kind == "fsync_file" and identity in staged_file_ids:
                injected["hit"] = True
                raise OSError(errno.EIO, "simulated staged file fsync EIO")
            if fail_phase == "deferred_rename_dir" and kind == "fsync_dir" and identity in first_backup_dir_id:
                injected["hit"] = True
                raise OSError(errno.EIO, "simulated first deferred rename parent dir fsync EIO")
        real_fsync(fd)

    with monkeypatch.context() as patch:
        patch.setattr(Scope, "stage_write", record_stage)
        patch.setattr(Scope, "rename", record_rename)
        patch.setattr(scope_mod.os, "fsync", failing_fsync)
        failed = refresh(case.adapter(), case.request())

    assert injected["hit"], f"fault injection for {fail_phase} was never reached"
    assert failed.exit_code == 1 and failed.action == "failed" and failed.after.state == State.UNKNOWN
    pending = case.root / "a/skills/.managed/work/pending.json"
    assert pending.is_file(), "pending.json must remain on mid-publish fsync failure"
    assert (case.root / "a/skills/.managed/ownership.json").read_bytes() == old_ledger, (
        "ownership.json must NOT be updated when fsync fails before ledger publication"
    )
    # While pending.json remains, both inspect and refresh refuse with UNKNOWN (exit 4).
    blocked = inspect(case.adapter(), case.request())
    assert blocked.exit_code == 4 and blocked.after.state == State.UNKNOWN
    blocked_refresh = refresh(case.adapter(), case.request())
    assert blocked_refresh.exit_code == 4 and blocked_refresh.after.state == State.UNKNOWN

    if fail_phase == "sync_tree_file":
        # Pre-rename failure leaves live tree untouched and creates no backups; clearing pending.json alone recovers.
        assert (case.root / "a/skills/topic/SKILL.md").read_bytes() == old_skill
        assert (case.root / "a/skills/old/SKILL.md").read_bytes() == old_other
        assert not list((case.root / "a/skills/.managed/work").glob("transaction-*/backup"))
        pending.unlink()
    else:
        # Deferred flush failure on backup dir must STILL attempt every remaining rename parent (incl. install_root).
        assert expected_deferred_dirs <= attempted_deferred_dirs, (
            f"deferred_dir_sync skipped remaining parents after first EIO: "
            f"missing {expected_deferred_dirs - attempted_deferred_dirs}"
        )
        assert _path_identity(install_root) in attempted_deferred_dirs
        # Live tree holds swapped v2 bytes; backup holds complete v1 bytes; ledger still holds v1.
        assert (case.root / "a/skills/topic/SKILL.md").read_bytes() == b"skill v2 after fault\n"
        assert (case.root / "a/skills/old/SKILL.md").read_bytes() == b"old v2 after fault\n"
        backup_roots = list((case.root / "a/skills/.managed/work").glob("transaction-*/backup"))
        assert len(backup_roots) == 1
        assert (backup_roots[0] / "topic/SKILL.md").read_bytes() == old_skill
        assert (backup_roots[0] / "old/SKILL.md").read_bytes() == old_other
        # Safe manual recovery keeps pending.json intact WHILE restoring backups, then clears pending.json last.
        for pkg in ("topic", "old"):
            assert pending.is_file(), "pending.json guard must stay in place throughout backup restoration"
            shutil.rmtree(case.root / "a/skills" / pkg)
            (backup_roots[0] / pkg).rename(case.root / "a/skills" / pkg)
        pending.unlink()
        # After backup restore + pending removal, live v1 matches v1 ledger cleanly as STALE (not HAND_EDITED).
        pre_retry = inspect(case.adapter(), case.request())
        assert pre_retry.after.state == State.STALE

    recovered = refresh(case.adapter(), case.request())
    assert recovered.exit_code == 0, recovered
    assert inspect(case.adapter(), case.request()).exit_code == 0
    assert (case.root / "a/skills/topic/SKILL.md").read_bytes() == b"skill v2 after fault\n"
    assert (case.root / "a/skills/old/SKILL.md").read_bytes() == b"old v2 after fault\n"
    ledger = json.loads((case.root / "a/skills/.managed/ownership.json").read_bytes())
    assert ledger["adapters"]["fixture-a"]["topic"]["revision"] == new_revision


def test_advisory_loader_handles_non_linux_missing_ctypes_and_missing_symbol(monkeypatch):
    """_load_sync_file_range degrades cleanly to None on non-Linux, missing _ctypes, or absent symbol."""
    with monkeypatch.context() as patch:
        patch.setattr(scope_mod.sys, "platform", "darwin")
        assert scope_mod._load_sync_file_range() is None

    with monkeypatch.context() as patch:
        patch.setattr(scope_mod.sys, "platform", "linux")
        patch.setitem(sys.modules, "ctypes", None)
        assert scope_mod._load_sync_file_range() is None

    class _NoSymbolLibc:
        pass

    class _FakeCtypes:
        c_int = int
        c_int64 = int
        c_uint = int

        @staticmethod
        def CDLL(*_args, **_kwargs):
            return _NoSymbolLibc()

    with monkeypatch.context() as patch:
        patch.setattr(scope_mod.sys, "platform", "linux")
        patch.setitem(sys.modules, "ctypes", _FakeCtypes)
        assert scope_mod._load_sync_file_range() is None


@pytest.mark.parametrize("failure_mode", ["raise-oserror", "return-minus-one"])
def test_advisory_sync_file_range_swallows_call_error(tmp_path, monkeypatch, failure_mode):
    """Advisory kick failures (OSError or libc -1) are ignored and full per-file fsync ordering still holds."""
    case = Case(tmp_path / "fixture", second_package=True)
    assert refresh(case.adapter(), case.request()).exit_code == 0
    (case.source / "topic/SKILL.md").write_bytes(b"skill v2 kick fail\n")
    case.commit()

    kick_calls = 0

    def broken_kick(fd: int, offset: int, nbytes: int, flags: int) -> int:
        nonlocal kick_calls
        kick_calls += 1
        if failure_mode == "raise-oserror":
            raise OSError(errno.ENOSYS, "simulated ENOSYS from sync_file_range")
        return -1

    install_root = (case.root / "a/skills").resolve()
    events, staged_files, staged_dirs, rename_parents, _counters, _created = _install_publish_tracer(
        monkeypatch, install_root
    )
    monkeypatch.setattr(scope_mod, "_SYNC_FILE_RANGE", broken_kick)

    result = refresh(case.adapter(), case.request())
    assert result.exit_code == 0, result
    assert kick_calls >= len(staged_files), "advisory kick should be attempted for every staged file"
    _assert_publish_durability_order(
        events,
        install_root_id=_path_identity(install_root),
        ledger_path=(case.root / "a/skills/.managed/ownership.json").resolve(),
        pending_path=(case.root / "a/skills/.managed/work/pending.json").resolve(),
        expected_staged_files=staged_files,
        expected_staged_dirs=staged_dirs,
        expected_rename_parents=rename_parents,
    )
    assert inspect(case.adapter(), case.request()).exit_code == 0


def test_stage_write_and_sync_tree_confinement_refusals(tmp_path, monkeypatch):
    """stage_write enforces work_root confinement, O_EXCL, and O_NOFOLLOW; sync_tree & context guards reject abuse."""
    case = Case(tmp_path / "fixture")
    adapter = case.adapter()
    policy = adapter.preflight(case.request())
    scope = Scope(policy, owner=adapter.harness)

    # 1. stage_write outside policy.work_root (live package path & work_root itself) is refused.
    live_path = scope.package("topic") / "SKILL.md"
    with pytest.raises(AdapterError, match="outside transaction work scope"):
        scope.stage_write(live_path, b"live bypass", 0o644)
    assert not live_path.exists()
    with pytest.raises(AdapterError, match="outside transaction work scope"):
        scope.stage_write(policy.work_root, b"work root bypass", 0o644)

    # 2. stage_write passes O_NOFOLLOW + O_EXCL on the real os.open call and refuses overwrite / leaf symlink.
    staged_root = policy.work_root / "tx-confinement/staged"
    staged_dir = staged_root / "topic"
    staged_file = staged_dir / "SKILL.md"
    observed_flags: list[int] = []
    real_open = os.open

    def spy_open(path, flags, *args, **kwargs):
        if str(path) == "SKILL.md" and (flags & os.O_WRONLY):
            observed_flags.append(flags)
        return real_open(path, flags, *args, **kwargs)

    with monkeypatch.context() as patch:
        patch.setattr(scope_mod.os, "open", spy_open)
        scope.stage_write(staged_file, b"first", 0o644)
    assert observed_flags and all(
        (fl & os.O_NOFOLLOW) and (fl & os.O_EXCL) and (fl & os.O_CREAT) for fl in observed_flags
    ), f"stage_write must pass O_NOFOLLOW|O_CREAT|O_EXCL, saw {observed_flags}"
    assert staged_file.read_bytes() == b"first"

    with pytest.raises(FileExistsError):
        scope.stage_write(staged_file, b"second", 0o644)
    assert staged_file.read_bytes() == b"first"

    outside_dir = tmp_path / "outside-dir"
    outside_dir.mkdir()
    outside = outside_dir / "outside-secret.txt"
    outside.write_bytes(b"untouched")
    sym_target = staged_dir / "link.md"
    sym_target.symlink_to(outside)
    with pytest.raises(FileExistsError):
        scope.stage_write(sym_target, b"clobber", 0o644)
    assert outside.read_bytes() == b"untouched"

    # 3. Symlinked intermediate dir outside work_root is refused by O_NOFOLLOW (no external file created).
    escape_dir = staged_root / "escape"
    escape_dir.symlink_to(outside_dir)
    with pytest.raises(AdapterError, match="symlink or non-directory ancestor refused"):
        scope.stage_write(escape_dir / "escaped.md", b"escape payload", 0o644)
    assert not (outside_dir / "escaped.md").exists()
    escape_dir.unlink()

    # 4. sync_tree refuses a symlink or non-regular file (FIFO) planted inside the staged tree.
    with pytest.raises(AdapterError, match="unsupported member"):
        scope.sync_tree(staged_root)
    assert outside.read_bytes() == b"untouched"
    sym_target.unlink()

    fifo = staged_dir / "pipe.fifo"
    os.mkfifo(fifo)
    try:
        with pytest.raises(AdapterError, match="unsupported member"):
            scope.sync_tree(staged_root)
    finally:
        fifo.unlink()

    # 5. Removing invalid members allows sync_tree to succeed cleanly; nested context managers are refused.
    scope.sync_tree(staged_root)
    with scope.deferred_dir_sync():
        with pytest.raises(AdapterError, match="nested deferred_dir_sync"):
            with scope.deferred_dir_sync():
                pass
    with scope.staged_batch():
        with pytest.raises(AdapterError, match="nested staged_batch"):
            with scope.staged_batch():
                pass
