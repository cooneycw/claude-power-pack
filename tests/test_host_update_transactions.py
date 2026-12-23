"""Bounded pipe handshakes pin real lock ordering, not scheduler timing."""

from __future__ import annotations

import errno
import json
import os
import select
import shutil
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


def _resolve_fd_path(fd: int) -> Path | None:
    """Resolve an open file descriptor to its path on Linux via /proc/self/fd."""
    try:
        return Path(os.readlink(f"/proc/self/fd/{fd}"))
    except OSError:
        return None


def _assert_publish_durability_order(
    events: list[tuple[str, Path, Path | None]],
    *,
    install_root: Path,
    ledger_path: Path,
    pending_path: Path,
    expected_staged_files: set[Path],
    expected_staged_dirs: set[Path],
    expected_rename_parents: set[Path],
) -> None:
    """Assert strict POSIX durability barrier order across one store.publish() run.

    1. Every staged file and staged directory is os.fsync'd BEFORE the first package rename.
    2. Every rename parent directory is os.fsync'd AFTER the last package rename and BEFORE
       ownership.json is written or pending.json is unlinked.
    3. ownership.json is written BEFORE pending.json is unlinked.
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

    fsynced_files_before_rename = {
        ev[1] for idx, ev in enumerate(events) if idx < first_rename and ev[0] == "fsync_file"
    }
    missing_files = expected_staged_files - fsynced_files_before_rename
    assert not missing_files, f"staged files not fsync'd before first rename: {sorted(missing_files)}"

    fsynced_dirs_before_rename = {
        ev[1] for idx, ev in enumerate(events) if idx < first_rename and ev[0] == "fsync_dir"
    }
    missing_staged_dirs = expected_staged_dirs - fsynced_dirs_before_rename
    assert not missing_staged_dirs, f"staged dirs not fsync'd before first rename: {sorted(missing_staged_dirs)}"

    fsynced_dirs_between_rename_and_ledger = {
        ev[1]
        for idx, ev in enumerate(events)
        if last_rename < idx < ledger_idx and ev[0] == "fsync_dir"
    }
    missing_parents = expected_rename_parents - fsynced_dirs_between_rename_and_ledger
    assert not missing_parents, (
        f"rename parent dirs not fsync'd between last rename and ledger write: {sorted(missing_parents)}"
    )
    assert install_root in fsynced_dirs_between_rename_and_ledger


@pytest.mark.parametrize("kick_enabled", [True, False], ids=["kick-on", "kick-off"])
def test_batched_publish_enforces_strict_fsync_barrier_ordering(tmp_path, monkeypatch, kick_enabled):
    """Every staged file/dir is fsync'd before package rename; rename parents fsync'd before ledger & pending unlink."""
    case = Case(tmp_path / "fixture", second_package=True)
    # Seed an initial install so the second refresh exercises BOTH backup and staged renames.
    assert refresh(case.adapter(), case.request()).exit_code == 0
    (case.source / "topic/SKILL.md").write_bytes(b"skill v2\n")
    (case.source / "old/SKILL.md").write_bytes(b"old v2\n")
    case.commit()

    if not kick_enabled:
        monkeypatch.setattr(scope_mod, "_SYNC_FILE_RANGE", None)

    events: list[tuple[str, Path, Path | None]] = []
    staged_files: set[Path] = set()
    staged_dirs: set[Path] = set()
    rename_parents: set[Path] = set()
    per_rename_dir_fsyncs = 0

    real_fsync = os.fsync
    real_stage_write = Scope.stage_write
    real_rename = Scope.rename
    real_write = Scope.write
    real_unlink = Scope.unlink

    def traced_fsync(fd: int) -> None:
        real_fsync(fd)
        target = _resolve_fd_path(fd)
        if target is not None:
            resolved = target.resolve()
            kind = "fsync_dir" if resolved.is_dir() else "fsync_file"
            events.append((kind, resolved, None))

    def traced_stage_write(self: Scope, path: Path, content: bytes, mode: int = 0o644) -> None:
        real_stage_write(self, path, content, mode)
        resolved = path.resolve()
        staged_files.add(resolved)
        cur = resolved.parent
        work_root = self.policy.work_root.resolve()
        while cur != work_root and cur.is_relative_to(work_root):
            if cur.name == "staged" or cur.parent.name == "staged" or "staged" in cur.parts:
                staged_dirs.add(cur)
            if cur.name == "staged":
                break
            cur = cur.parent
        events.append(("stage_write", resolved, None))

    def traced_rename(self: Scope, source: Path, target: Path) -> None:
        nonlocal per_rename_dir_fsyncs
        before_fsyncs = sum(1 for ev in events if ev[0] == "fsync_dir")
        real_rename(self, source, target)
        after_fsyncs = sum(1 for ev in events if ev[0] == "fsync_dir")
        per_rename_dir_fsyncs += after_fsyncs - before_fsyncs
        rename_parents.add(source.parent.resolve())
        rename_parents.add(target.parent.resolve())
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

    result = refresh(case.adapter(), case.request())
    assert result.exit_code == 0, result
    assert inspect(case.adapter(), case.request()).exit_code == 0
    assert len(staged_files) >= 3, f"expected staged files recorded, got {staged_files}"
    assert per_rename_dir_fsyncs == 0, "Scope.rename must defer parent dir fsyncs inside deferred_dir_sync()"

    install_root = (case.root / "a/skills").resolve()
    ledger_path = (case.root / "a/skills/.managed/ownership.json").resolve()
    pending_path = (case.root / "a/skills/.managed/work/pending.json").resolve()
    _assert_publish_durability_order(
        events,
        install_root=install_root,
        ledger_path=ledger_path,
        pending_path=pending_path,
        expected_staged_files=staged_files,
        expected_staged_dirs=staged_dirs,
        expected_rename_parents=rename_parents,
    )

    # Batched rename parents are flushed ONCE each (not once per rename call).
    last_rename = max(idx for idx, ev in enumerate(events) if ev[0] == "rename")
    ledger_idx = next(idx for idx, ev in enumerate(events) if ev[0] == "write" and ev[1] == ledger_path)
    install_root_flushes = [
        idx for idx, ev in enumerate(events)
        if last_rename < idx < ledger_idx and ev[0] == "fsync_dir" and ev[1] == install_root
    ]
    assert len(install_root_flushes) == 1, f"expected 1 batched install_root fsync, got {len(install_root_flushes)}"


def test_ordering_assertion_rejects_reordered_sync_after_rename(tmp_path, monkeypatch):
    """Negative mutation: deferring sync_tree until after package rename MUST fail the ordering check."""
    case = Case(tmp_path / "fixture")
    events: list[tuple[str, Path, Path | None]] = []
    staged_files: set[Path] = set()
    staged_dirs: set[Path] = set()
    rename_parents: set[Path] = set()

    real_fsync = os.fsync
    real_stage_write = Scope.stage_write
    real_sync_tree = Scope.sync_tree
    real_rename = Scope.rename
    real_write = Scope.write
    real_unlink = Scope.unlink
    deferred_root: list[Path] = []

    def traced_fsync(fd: int) -> None:
        real_fsync(fd)
        target = _resolve_fd_path(fd)
        if target is not None:
            resolved = target.resolve()
            events.append(("fsync_dir" if resolved.is_dir() else "fsync_file", resolved, None))

    def traced_stage_write(self: Scope, path: Path, content: bytes, mode: int = 0o644) -> None:
        real_stage_write(self, path, content, mode)
        resolved = path.resolve()
        staged_files.add(resolved)
        staged_dirs.add(resolved.parent)
        events.append(("stage_write", resolved, None))

    def skipped_sync_tree(self: Scope, root: Path) -> None:
        # Planted reordering bug: do NOT sync staged files before package rename!
        deferred_root.append(root)

    def traced_rename(self: Scope, source: Path, target: Path) -> None:
        real_rename(self, source, target)
        rename_parents.add(source.parent.resolve())
        rename_parents.add(target.parent.resolve())
        events.append(("rename", source.resolve(), target.resolve()))
        if deferred_root:
            # Flush AFTER rename instead of before -- violates POSIX crash-consistency order.
            real_sync_tree(self, target)
            deferred_root.clear()

    def traced_write(self: Scope, path: Path, content: bytes, mode: int = 0o644) -> None:
        events.append(("write", path.resolve(), None))
        real_write(self, path, content, mode)

    def traced_unlink(self: Scope, path: Path) -> None:
        events.append(("unlink", path.resolve(), None))
        real_unlink(self, path)

    monkeypatch.setattr(scope_mod.os, "fsync", traced_fsync)
    monkeypatch.setattr(Scope, "stage_write", traced_stage_write)
    monkeypatch.setattr(Scope, "sync_tree", skipped_sync_tree)
    monkeypatch.setattr(Scope, "rename", traced_rename)
    monkeypatch.setattr(Scope, "write", traced_write)
    monkeypatch.setattr(Scope, "unlink", traced_unlink)

    result = refresh(case.adapter(), case.request())
    assert result.exit_code == 0, result
    with pytest.raises(AssertionError, match="not fsync'd before first rename"):
        _assert_publish_durability_order(
            events,
            install_root=(case.root / "a/skills").resolve(),
            ledger_path=(case.root / "a/skills/.managed/ownership.json").resolve(),
            pending_path=(case.root / "a/skills/.managed/work/pending.json").resolve(),
            expected_staged_files=staged_files,
            expected_staged_dirs=staged_dirs,
            expected_rename_parents=rename_parents,
        )


@pytest.mark.parametrize("fail_phase", ["sync_tree_file", "deferred_rename_dir"])
def test_fsync_fault_mid_publish_retains_pending_skips_ledger_and_recovers(tmp_path, monkeypatch, fail_phase):
    """An os.fsync failure mid-publish leaves pending.json, writes no ledger, and recovery refresh succeeds."""
    case = Case(tmp_path / "fixture")
    assert refresh(case.adapter(), case.request()).exit_code == 0
    old_revision = case.revision
    old_ledger = (case.root / "a/skills/.managed/ownership.json").read_bytes()
    old_skill = (case.root / "a/skills/topic/SKILL.md").read_bytes()

    (case.source / "topic/SKILL.md").write_bytes(b"skill v2 after fault\n")
    new_revision = case.commit()
    assert new_revision != old_revision

    real_fsync = os.fsync
    injected = {"hit": False}
    install_root = (case.root / "a/skills").resolve()

    def failing_fsync(fd: int) -> None:
        target = _resolve_fd_path(fd)
        if target is not None and not injected["hit"]:
            resolved = target.resolve()
            if fail_phase == "sync_tree_file" and resolved.is_file() and "/staged/" in str(resolved):
                injected["hit"] = True
                raise OSError(errno.EIO, "simulated staged file fsync EIO")
            if fail_phase == "deferred_rename_dir" and resolved == install_root:
                injected["hit"] = True
                raise OSError(errno.EIO, "simulated rename parent dir fsync EIO")
        real_fsync(fd)

    with monkeypatch.context() as patch:
        patch.setattr(scope_mod.os, "fsync", failing_fsync)
        failed = refresh(case.adapter(), case.request())

    assert injected["hit"], f"fault injection for {fail_phase} was never reached"
    assert failed.exit_code == 1 and failed.action == "failed" and failed.after.state == State.UNKNOWN
    pending = case.root / "a/skills/.managed/work/pending.json"
    assert pending.is_file(), "pending.json must remain on mid-publish fsync failure"
    assert (case.root / "a/skills/.managed/ownership.json").read_bytes() == old_ledger, (
        "ownership.json must NOT be updated when fsync fails before ledger publication"
    )
    if fail_phase == "sync_tree_file":
        assert (case.root / "a/skills/topic/SKILL.md").read_bytes() == old_skill, (
            "staged fsync failure must leave live install tree untouched"
        )
    # While pending.json remains, both inspect and refresh refuse with UNKNOWN (exit 4).
    blocked = inspect(case.adapter(), case.request())
    assert blocked.exit_code == 4 and blocked.after.state == State.UNKNOWN
    blocked_refresh = refresh(case.adapter(), case.request())
    assert blocked_refresh.exit_code == 4 and blocked_refresh.after.state == State.UNKNOWN

    # Once recovery clears the retained pending marker (and restores backup if swapped), next refresh converges.
    pending.unlink()
    if fail_phase == "deferred_rename_dir":
        # Swapped files without ledger mismatch old ledger -> restore backup or clean partial swap as recovery.
        backups = list((case.root / "a/skills/.managed/work").glob("transaction-*/backup/topic"))
        assert len(backups) == 1
        shutil.rmtree(case.root / "a/skills/topic")
        backups[0].rename(case.root / "a/skills/topic")
    recovered = refresh(case.adapter(), case.request())
    assert recovered.exit_code == 0, recovered
    assert inspect(case.adapter(), case.request()).exit_code == 0
    assert (case.root / "a/skills/topic/SKILL.md").read_bytes() == b"skill v2 after fault\n"
    ledger = json.loads((case.root / "a/skills/.managed/ownership.json").read_bytes())
    assert ledger["adapters"]["fixture-a"]["topic"]["revision"] == new_revision


def test_advisory_sync_file_range_swallows_call_error(tmp_path, monkeypatch):
    """sync_file_range is advisory only: call failure is swallowed and publish still succeeds with os.fsync."""
    case = Case(tmp_path / "fixture")
    calls = {"kick": 0, "fsync": 0}

    def broken_kick(fd: int, offset: int, nbytes: int, flags: int) -> int:
        calls["kick"] += 1
        raise OSError("simulated ENOSYS from sync_file_range")

    real_fsync = os.fsync

    def count_fsync(fd: int) -> None:
        calls["fsync"] += 1
        real_fsync(fd)

    monkeypatch.setattr(scope_mod, "_SYNC_FILE_RANGE", broken_kick)
    monkeypatch.setattr(scope_mod.os, "fsync", count_fsync)
    result = refresh(case.adapter(), case.request())
    assert result.exit_code == 0, result
    assert calls["kick"] >= 2, "advisory kick should be attempted for staged files"
    assert calls["fsync"] >= 4, "os.fsync must still execute when advisory kick fails"
    assert inspect(case.adapter(), case.request()).exit_code == 0


def test_stage_write_and_sync_tree_confinement_refusals(tmp_path):
    """stage_write refuses outside work_root, existing files (O_EXCL), and symlinks; sync_tree refuses symlinks."""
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

    # 2. stage_write inside work_root succeeds once, then refuses overwrite (O_EXCL) and symlink target (O_NOFOLLOW).
    staged_dir = policy.work_root / "tx-confinement/staged/topic"
    staged_file = staged_dir / "SKILL.md"
    scope.stage_write(staged_file, b"first", 0o644)
    assert staged_file.read_bytes() == b"first"
    with pytest.raises(FileExistsError):
        scope.stage_write(staged_file, b"second", 0o644)
    assert staged_file.read_bytes() == b"first"

    outside = tmp_path / "outside-secret.txt"
    outside.write_bytes(b"untouched")
    sym_target = staged_dir / "link.md"
    sym_target.symlink_to(outside)
    with pytest.raises(FileExistsError):
        scope.stage_write(sym_target, b"clobber", 0o644)
    assert outside.read_bytes() == b"untouched"

    # 3. sync_tree refuses a symlink planted inside the staged tree without following it.
    with pytest.raises(AdapterError, match="unsupported member"):
        scope.sync_tree(policy.work_root / "tx-confinement/staged")
    assert outside.read_bytes() == b"untouched"

    # 4. Removing the planted symlink allows sync_tree to succeed cleanly.
    sym_target.unlink()
    scope.sync_tree(policy.work_root / "tx-confinement/staged")
