"""Bounded pipe handshakes pin real lock ordering, not scheduler timing."""

from __future__ import annotations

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

from lib.host_update import store
from lib.host_update.driver import inspect, refresh
from lib.host_update.fixture import FixtureAdapter
from lib.host_update.models import Revision, State
from lib.host_update.scope import Scope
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
            cwd=ROOT, pass_fds=(event_w, release_r), stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True,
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
                   check=True, timeout=10)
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


def test_staged_writes_batch_directory_flushes(tmp_path, monkeypatch):
    import stat

    case = Case(tmp_path / "fixture")
    for index in range(24):
        (case.source / "topic" / f"member-{index}.md").write_text("member\n")
        case.rows[0]["members"][f"member-{index}.md"] = {"source": f"topic/member-{index}.md"}
    case.commit()
    directories = []
    real_sync = os.fsync

    def synced(fd):
        if stat.S_ISDIR(os.fstat(fd).st_mode):
            directories.append(os.fstat(fd).st_ino)
        real_sync(fd)

    monkeypatch.setattr(os, "fsync", synced)
    assert refresh(case.adapter(), case.request()).exit_code == 0
    assert len(directories) < 24, directories


def _durability_trace(monkeypatch):
    """Observe real completed syscalls using directory device/inode identities."""
    import stat

    events = []
    real_sync, real_rename, real_mkdir, real_unlink = os.fsync, os.rename, os.mkdir, os.unlink

    def identity(fd):
        row = os.fstat(fd)
        return row.st_dev, row.st_ino

    def synced(fd):
        real_sync(fd)
        if stat.S_ISDIR(os.fstat(fd).st_mode):
            events.append(("sync", identity(fd)))
        else:
            events.append(("file-sync", identity(fd)))

    def renamed(src, dst, *, src_dir_fd=None, dst_dir_fd=None):
        real_rename(src, dst, src_dir_fd=src_dir_fd, dst_dir_fd=dst_dir_fd)
        if src_dir_fd is not None:
            row = os.stat(dst, dir_fd=dst_dir_fd, follow_symlinks=False)
            file_id = (row.st_dev, row.st_ino) if stat.S_ISREG(row.st_mode) else None
            events.append(("rename", identity(src_dir_fd), identity(dst_dir_fd), str(dst), file_id))

    def created(path, mode=0o777, *, dir_fd=None):
        real_mkdir(path, mode, dir_fd=dir_fd)
        if dir_fd is not None:
            events.append(("mkdir", identity(dir_fd)))

    def unlinked(path, *, dir_fd=None):
        real_unlink(path, dir_fd=dir_fd)
        if str(path) == "pending.json":
            events.append(("commit", identity(dir_fd)))

    monkeypatch.setattr(os, "fsync", synced)
    monkeypatch.setattr(os, "rename", renamed)
    monkeypatch.setattr(os, "mkdir", created)
    monkeypatch.setattr(os, "unlink", unlinked)
    return events


def _check_durability(events):
    dirty, synced_files = set(), set()
    journal_parent = None
    journal_durable = False
    committed = False
    first_swap = True
    for event in events:
        if event[0] == "sync":
            dirty.discard(event[1])
            if event[1] == journal_parent:
                journal_durable = True
        elif event[0] == "file-sync":
            synced_files.add(event[1])
        elif event[0] == "mkdir":
            dirty.add(event[1])
        elif event[0] == "rename":
            if event[4] is not None:
                assert event[4] in synced_files, "file data must be synced before rename"
            if event[3] == "topic" and first_swap:
                assert journal_durable, "journal must precede the first live rename"
                assert not dirty, "staging and ancestors must precede the first live rename"
                first_swap = False
            dirty.update(event[1:3])
            if event[3] == "pending.json":
                journal_parent = event[2]
        elif event[0] == "commit":
            assert journal_durable, "journal was never made durable"
            assert not dirty, "pending journal removed before publication barrier"
            committed = True
            dirty.add(event[1])
    assert committed, "no commit observed"
    assert not dirty, "final work directory sync missing"


@pytest.mark.parametrize("mutation", ["ordinary", "early-unlink", "missing-ancestor"])
def test_durability_order_and_committed_negative_controls(tmp_path, monkeypatch, mutation):
    case = Case(tmp_path / "fixture")
    scope = Scope(case.adapter().preflight(case.request()))
    pending = scope.policy.work_root / "pending.json"
    assert not scope.root.exists()
    events = _durability_trace(monkeypatch)
    if mutation == "early-unlink":
        original = Scope.write

        def early(self, path, content, mode=0o644):
            if path == self.policy.ledger_path:
                assert pending.exists()
                # Real mutation: erase recovery evidence before publishing the ledger.
                self.unlink(pending)
            return original(self, path, content, mode)

        monkeypatch.setattr(Scope, "write", early)
    elif mutation == "missing-ancestor":
        original = Scope._sync_directory

        def missing(self, fd, path):
            if path == scope.root.parent:
                assert path.is_dir() and scope.root.exists()
                return
            original(self, fd, path)

        monkeypatch.setattr(Scope, "_sync_directory", missing)
    result = refresh(case.adapter(), case.request())
    if mutation == "ordinary":
        assert result.exit_code == 0
        _check_durability(events)
    else:
        assert any(event[0] == "commit" for event in events)
        with pytest.raises(AssertionError, match="before publication barrier|ancestors must precede"):
            _check_durability(events)


@pytest.mark.parametrize("phase", ["journal", "publication", "commit"])
def test_failed_directory_barrier_retains_journal(tmp_path, monkeypatch, phase):
    import stat

    case = Case(tmp_path / "fixture")
    real_sync = os.fsync
    pending = case.root / "a/skills/.managed/work/pending.json"
    injected, swaps = [], []
    real_rename = Scope.rename

    def renamed(self, source, target):
        real_rename(self, source, target)
        swaps.append(target)

    def failed(fd):
        selected = (pending.exists() if phase == "journal" else
                    bool(swaps) and (pending.exists() if phase == "publication" else not pending.exists()))
        if selected and not injected and stat.S_ISDIR(os.fstat(fd).st_mode):
            injected.append(True)
            raise OSError("injected directory fsync failure")
        real_sync(fd)

    with monkeypatch.context() as patch:
        patch.setattr(os, "fsync", failed)
        patch.setattr(Scope, "rename", renamed)
        result = refresh(case.adapter(), case.request())
    assert injected and result.exit_code == 1
    assert pending.exists()
    assert inspect(case.adapter(), case.request()).after.state == State.UNKNOWN
