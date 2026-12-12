"""Committed cases for #2039's two test-speed instruments.

* ``tests/install_home.py`` decides whether a host-update test's scratch HOME
  may live on tmpfs. Each refusal branch, the accepting branch, the fixture's
  teardown and its leftover assertion are exercised here.
* ``tests/shared_tree_integrity.py`` and the ``readonly_source`` fixture let
  several tests share one source tree READ-ONLY. Each integrity dimension is
  planted as a real mutation and must be named by path; the untouched tree
  and a private writable derivative must read clean.
"""
from __future__ import annotations

import os
import shutil
import stat
from pathlib import Path

import pytest

import tests.install_home as install_home_module
from tests.conftest import install_home as install_home_fixture
from tests.install_home import PREFIX, tmpfs_root
from tests.shared_tree_integrity import baseline, drift
from tests.test_host_update_adapters import readonly_source as readonly_source_fixture


def _mounts(tmp_path: Path, root: Path, kind: str) -> Path:
    table = tmp_path / "mounts"
    table.write_text(f"rootfs / ext4 rw 0 0\nnone {os.path.realpath(root)} {kind} rw 0 0\n", encoding="utf-8")
    return table


# --- the tmpfs guard -------------------------------------------------------

def test_a_tmpfs_root_with_room_is_accepted(tmp_path):
    root = tmp_path / "shm"
    root.mkdir()
    chosen, reason = tmpfs_root(root, mounts=_mounts(tmp_path, root, "tmpfs"), floor=0)
    assert chosen == root and "is tmpfs" in reason


def test_a_missing_root_falls_back_to_disk(tmp_path):
    root = tmp_path / "absent"
    assert not root.exists(), "precondition: the root is missing"
    assert tmpfs_root(root, mounts=_mounts(tmp_path, root, "tmpfs"), floor=0) == (
        None, f"{root} does not exist")


def test_a_root_that_is_not_a_mount_point_falls_back(tmp_path):
    root = tmp_path / "plain"
    root.mkdir()
    table = tmp_path / "mounts"
    table.write_text("rootfs / ext4 rw 0 0\n", encoding="utf-8")
    chosen, reason = tmpfs_root(root, mounts=table, floor=0)
    assert chosen is None and reason == f"{root} is not a mount point"


def test_a_mounted_root_that_is_not_tmpfs_falls_back(tmp_path):
    root = tmp_path / "disk"
    root.mkdir()
    chosen, reason = tmpfs_root(root, mounts=_mounts(tmp_path, root, "ext4"), floor=0)
    assert chosen is None and reason == f"{root} is ext4, not tmpfs"


def test_a_tmpfs_under_the_floor_falls_back(tmp_path):
    """CI containers' 64 MB /dev/shm is this case: tmpfs, but too small."""
    root = tmp_path / "small"
    root.mkdir()
    huge = 1 << 60
    chosen, reason = tmpfs_root(root, mounts=_mounts(tmp_path, root, "tmpfs"), floor=huge)
    assert chosen is None and f"under the {huge}-byte floor" in reason


def test_an_unreadable_mount_table_is_not_read_as_tmpfs(tmp_path):
    root = tmp_path / "shm"
    root.mkdir()
    missing = tmp_path / "no-mounts"
    assert not missing.exists(), "precondition: the mount table is unreadable"
    chosen, reason = tmpfs_root(root, mounts=missing, floor=0)
    assert chosen is None and "unreadable" in reason


# --- the install_home fixture ----------------------------------------------

def _drive_install_home(tmp_path, monkeypatch, root):
    monkeypatch.setattr(install_home_module, "tmpfs_root", lambda *a, **k: (root, "forced for the test"))
    return install_home_fixture.__wrapped__(tmp_path)


def test_install_home_uses_the_chosen_tmpfs_root_and_leaves_nothing(tmp_path, monkeypatch):
    fake = tmp_path / "fake-shm"
    fake.mkdir()
    driver = _drive_install_home(tmp_path / "test", monkeypatch, fake)
    home = next(driver)
    assert home.parent.parent == fake and home.parent.name.startswith(PREFIX) and not home.exists()
    (home / "locked").mkdir(parents=True)
    (home / "locked" / "file").write_text("x", encoding="utf-8")
    (home / "locked").chmod(0o555)  # tests leave read-only trees; teardown must still remove them
    with pytest.raises(StopIteration):
        next(driver)
    assert list(fake.iterdir()) == [], "teardown left something on the tmpfs root"


def test_install_home_falls_back_to_tmp_path(tmp_path, monkeypatch):
    (tmp_path / "test").mkdir()
    driver = _drive_install_home(tmp_path / "test", monkeypatch, None)
    assert next(driver) == tmp_path / "test" / "home"


def test_install_home_refuses_to_leave_its_holder_behind(tmp_path, monkeypatch):
    """The leftover assertion can fail: with removal disabled it must fire."""
    fake = tmp_path / "fake-shm"
    fake.mkdir()
    monkeypatch.setattr(install_home_module, "remove_tree", lambda path: None)
    driver = _drive_install_home(tmp_path / "test", monkeypatch, fake)
    next(driver).mkdir()
    with pytest.raises(AssertionError, match="left .* behind on tmpfs"):
        next(driver)
    shutil.rmtree(fake)


def test_install_home_follows_the_real_guard_on_this_host(install_home, tmp_path):
    root, _reason = tmpfs_root()
    if root is None:
        assert install_home == tmp_path / "home"
    else:
        assert install_home.parent.parent == root and install_home.parent.name.startswith(PREFIX)


# --- the shared-tree integrity check --------------------------------------

def _tree(root: Path) -> Path:
    (root / "pkg").mkdir(parents=True)
    (root / "pkg" / "data.txt").write_text("shared bytes\n", encoding="utf-8")
    (root / "pkg" / "tool.sh").write_text("#!/bin/sh\n", encoding="utf-8")
    (root / "pkg" / "tool.sh").chmod(0o755)
    (root / "pkg" / "alias").symlink_to("data.txt")
    return root


def _mutations(root: Path):
    def add():
        (root / "pkg" / "planted.txt").write_text("new\n", encoding="utf-8")

    def remove():
        (root / "pkg" / "data.txt").unlink()

    def retype():
        (root / "pkg" / "tool.sh").unlink()
        (root / "pkg" / "tool.sh").mkdir()

    def remode():
        (root / "pkg" / "tool.sh").chmod(0o644)

    def retarget():
        (root / "pkg" / "alias").unlink()
        (root / "pkg" / "alias").symlink_to("tool.sh")

    def rewrite():
        (root / "pkg" / "data.txt").write_text("changed bytes\n", encoding="utf-8")

    return [(add, "pkg/planted.txt: added"), (remove, "pkg/data.txt: removed"),
            (retype, "pkg/tool.sh: type file -> dir"), (remode, "pkg/tool.sh: mode 755 -> 644"),
            (retarget, "pkg/alias: symlink target changed"), (rewrite, "pkg/data.txt: content changed")]


def test_an_untouched_shared_tree_reads_clean(tmp_path):
    root = _tree(tmp_path / "shared")
    assert drift(root, baseline(root)) == []


@pytest.mark.parametrize("index", range(6), ids=["membership-add", "membership-remove", "type",
                                                   "mode", "symlink-target", "content"])
def test_each_planted_mutation_is_named_by_path(tmp_path, index):
    root = _tree(tmp_path / "shared")
    expected = baseline(root)
    mutate, message = _mutations(root)[index]
    mutate()  # the shared tree is writable (as it is for uid 0 in CI); the check, not chmod, guards it
    assert baseline(root) != expected, "precondition: the planted mutation landed"
    assert message in drift(root, expected)


def test_a_private_writable_derivative_leaves_the_shared_tree_intact(tmp_path):
    root = _tree(tmp_path / "shared")
    expected = baseline(root)
    private = tmp_path / "private"
    shutil.copytree(root, private, symlinks=True)
    for mutate, _message in _mutations(private):
        mutate()
    assert baseline(private) != expected, "precondition: the derivative really changed"
    assert drift(root, expected) == []


def test_readonly_source_fails_a_consumer_that_writes_to_it(tmp_path):
    """The fixture itself, not just the helper: a consumer that mutates the
    shared source must fail at teardown with the path."""
    template = _tree(tmp_path / "template")
    driver = readonly_source_fixture.__wrapped__(template, baseline(template))
    source = next(driver)
    (source / "pkg" / "data.txt").write_text("a consumer wrote here\n", encoding="utf-8")
    assert stat.S_ISREG(os.lstat(source / "pkg" / "data.txt").st_mode), "precondition: the write landed"
    with pytest.raises(AssertionError, match="pkg/data.txt: content changed"):
        next(driver)


def test_readonly_source_passes_a_consumer_that_only_reads(tmp_path):
    template = _tree(tmp_path / "template")
    driver = readonly_source_fixture.__wrapped__(template, baseline(template))
    source = next(driver)
    assert (source / "pkg" / "data.txt").read_text(encoding="utf-8") == "shared bytes\n"
    with pytest.raises(StopIteration):
        next(driver)
