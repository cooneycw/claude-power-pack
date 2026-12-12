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

import json
import os
import re
import shutil
import stat
import sys
from pathlib import Path

import pytest

import tests.install_home as install_home_module
import tests.shared_tree_integrity as integrity_module
from tests.conftest import install_home as install_home_fixture
from tests.install_home import PREFIX, scratch_home, tmpfs_root
from tests.shared_tree_integrity import baseline, checked_consumer, drift
from tests.test_host_update_adapters import readonly_source as readonly_source_fixture


def _mounts(tmp_path: Path, root: Path, kind: str, options: str = "rw") -> Path:
    table = tmp_path / "mounts"
    table.write_text(f"rootfs / ext4 rw 0 0\nnone {os.path.realpath(root)} {kind} {options} 0 0\n",
                     encoding="utf-8")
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


def test_a_read_only_tmpfs_falls_back(tmp_path):
    """Review finding: a sandbox mounted /dev/shm read-only with plenty free."""
    root = tmp_path / "ro-shm"
    root.mkdir()
    chosen, reason = tmpfs_root(root, mounts=_mounts(tmp_path, root, "tmpfs", "ro,nosuid,nodev"), floor=0)
    assert chosen is None and reason == f"{root} is mounted read-only"


def test_a_free_space_query_that_fails_falls_back(tmp_path, monkeypatch):
    """Review pass 2: statvfs can fail after the mount check passed (the mount
    vanished); that must fall back to disk, not error the test's setup."""
    root = tmp_path / "shm"
    root.mkdir()
    table = _mounts(tmp_path, root, "tmpfs")

    def vanished(path):
        raise FileNotFoundError(2, "No such file or directory", str(path))

    monkeypatch.setattr(install_home_module.os, "statvfs", vanished)
    chosen, reason = tmpfs_root(root, mounts=table, floor=0)
    assert chosen is None and reason.startswith(f"{root} free space unreadable"), reason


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


def test_install_home_falls_back_to_tmp_path(tmp_path, monkeypatch, capsys):
    (tmp_path / "test").mkdir()
    driver = _drive_install_home(tmp_path / "test", monkeypatch, None)
    assert next(driver) == tmp_path / "test" / "home"
    # It says where it went, not what the storage is: the basetemp may itself be tmpfs.
    printed = capsys.readouterr().out
    assert printed.startswith("install_home: pytest tmp_path (") and "disk" not in printed, printed


def test_install_home_falls_back_when_no_holder_can_be_created(tmp_path, monkeypatch):
    """An accepted root where the private holder cannot be made (here: not a
    directory, which fails for every uid) must fall back to disk, not error."""
    not_a_dir = tmp_path / "not-a-dir"
    not_a_dir.write_text("x", encoding="utf-8")
    (tmp_path / "test").mkdir()
    driver = _drive_install_home(tmp_path / "test", monkeypatch, not_a_dir)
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


def test_a_changed_root_mode_is_named(tmp_path):
    root = _tree(tmp_path / "shared")
    expected = baseline(root)
    root.chmod(0o700 if stat.S_IMODE(root.stat().st_mode) != 0o700 else 0o755)
    assert any(p.startswith(".: mode") for p in drift(root, expected))


def test_a_root_swapped_for_a_symlink_is_refused(tmp_path):
    root = _tree(tmp_path / "shared")
    expected = baseline(root)
    moved = tmp_path / "moved"
    root.rename(moved)
    root.symlink_to(moved)
    assert root.is_symlink() and drift(moved, expected) == [], "precondition: identical content behind the link"
    assert drift(root, expected) == [f"{root}: is a symlink, not the shared directory itself"]


def test_a_missing_root_is_unexamined_not_empty(tmp_path):
    missing = tmp_path / "gone"
    assert not missing.exists(), "precondition: nothing to examine"
    with pytest.raises(OSError, match="cannot be examined"):
        baseline(missing)
    assert drift(missing, {}) and "cannot be examined" in drift(missing, {})[0]


def test_a_walk_error_is_raised_with_its_path(tmp_path, monkeypatch):
    """os.walk swallows errors by default; the scanner must not (uid-independent)."""
    root = _tree(tmp_path / "shared")
    real_walk = os.walk

    def failing_walk(top, **kwargs):
        kwargs["onerror"](PermissionError(13, "Permission denied", str(top / "pkg")))
        yield from real_walk(top, **kwargs)

    monkeypatch.setattr(integrity_module.os, "walk", failing_walk)
    with pytest.raises(OSError, match="pkg: cannot be examined"):
        baseline(root)


def test_a_root_swapped_for_a_link_to_an_intact_neighbour_poisons_only_the_root(tmp_path):
    """Review pass 2: shared tree A replaced by a symlink to intact tree B must
    poison A (its given path), leave B usable, and keep A refused after the
    link is changed again."""
    a_root, b_root = _tree(tmp_path / "a"), _tree(tmp_path / "b")
    a_expected, b_expected = baseline(a_root), baseline(b_root)
    writer = checked_consumer(a_root, a_expected, "tree A")
    next(writer)
    shutil.rmtree(a_root)
    a_root.symlink_to(b_root)
    assert a_root.is_symlink(), "precondition: A is now a link to B"
    with pytest.raises(AssertionError, match="is a symlink"):
        next(writer)
    reader_b = checked_consumer(b_root, b_expected, "tree B")
    assert next(reader_b) == b_root, "B is intact and must not inherit A's failure"
    with pytest.raises(StopIteration):
        next(reader_b)
    a_root.unlink()
    _tree(a_root)  # A restored to identical content: still refused, the blame stays
    with pytest.raises(AssertionError, match="already changed by an earlier test(.|\n)*is a symlink"):
        next(checked_consumer(a_root, a_expected, "tree A"))


def test_the_second_consumer_refuses_and_names_the_first_damage(tmp_path):
    root = _tree(tmp_path / "shared")
    expected = baseline(root)
    first = checked_consumer(root, expected, "the shared tree")
    (next(first) / "pkg" / "data.txt").write_text("first consumer wrote\n", encoding="utf-8")
    with pytest.raises(AssertionError, match="changed during this test"):
        next(first)
    second = checked_consumer(root, expected, "the shared tree")
    with pytest.raises(AssertionError, match="already changed by an earlier test(.|\n)*pkg/data.txt: content"):
        next(second)


def test_the_real_fixtures_fail_through_pytest_and_keep_the_blame(pytester, monkeypatch):
    """The fixtures under pytest's own lifecycle: a writer errors at teardown by
    path, and a later reader and a later clone refuse at setup."""
    root = Path(__file__).resolve().parents[1]
    monkeypatch.setenv("PYTHONPATH", str(root) + os.pathsep + os.environ.get("PYTHONPATH", ""))
    pytester.makepyfile(test_shared="""
        import pytest
        from tests.test_host_update_adapters import readonly_source, readonly_source_baseline, source

        @pytest.fixture(scope="session")
        def source_template(tmp_path_factory):
            root = tmp_path_factory.mktemp("tpl") / "repo"
            (root / "pkg").mkdir(parents=True)
            (root / "pkg" / "data.txt").write_text("shared\\n")
            return root

        def test_a_writes(readonly_source):
            (readonly_source / "pkg" / "data.txt").write_text("written\\n")

        def test_b_reads(readonly_source):
            assert (readonly_source / "pkg" / "data.txt").exists()

        def test_c_clones(source):
            pass
    """)
    result = pytester.runpytest_subprocess("-p", "no:randomly", "-p", "no:cacheprovider", "-n", "0")
    out = result.stdout.str()
    assert result.ret != 0, out
    assert "changed during this test" in out and "pkg/data.txt: content changed" in out, out
    assert "already changed by an earlier test" in out, out
    assert "the source template was changed by an earlier test" in out, out
    assert result.parseoutcomes().get("errors") == 3, out


def test_readonly_source_fails_a_consumer_that_writes_to_it(tmp_path):
    """The fixture itself, not just the helper: a consumer that mutates the
    shared source must fail at teardown with the path."""
    template = _tree(tmp_path / "template")
    driver = readonly_source_fixture.__wrapped__(template, baseline(template))
    source = next(driver)
    (source / "pkg" / "data.txt").write_text("a consumer wrote here\n", encoding="utf-8")
    assert stat.S_ISREG(os.lstat(source / "pkg" / "data.txt").st_mode), "precondition: the write landed"
    with pytest.raises(AssertionError, match="changed during this test:\npkg/data.txt: content changed"):
        next(driver)


def test_readonly_source_passes_a_consumer_that_only_reads(tmp_path):
    template = _tree(tmp_path / "template")
    driver = readonly_source_fixture.__wrapped__(template, baseline(template))
    source = next(driver)
    assert (source / "pkg" / "data.txt").read_text(encoding="utf-8") == "shared bytes\n"
    with pytest.raises(StopIteration):
        next(driver)


# --- scratch_home, the shared helper (#2052) --------------------------------



def test_scratch_home_passes_the_callers_floor_to_the_one_guard(tmp_path, monkeypatch):
    fake = tmp_path / "fake-shm"
    fake.mkdir()
    asked = {}

    def guard(*args, **kwargs):
        asked.update(kwargs)
        return fake, "forced for the test"

    monkeypatch.setattr(install_home_module, "tmpfs_root", guard)
    with scratch_home(tmp_path / "base", floor=32 * 1024 ** 2, prefix="cpp-control-home-") as (home, route):
        assert asked == {"floor": 32 * 1024 ** 2}, asked
        assert home.parent.parent == fake and home.parent.name.startswith("cpp-control-home-")
        assert route.startswith("tmpfs ") and not home.exists()
        home.mkdir()
    assert list(fake.iterdir()) == [], "the holder was not removed"


def test_scratch_home_falls_back_when_the_guard_refuses(tmp_path, monkeypatch):
    monkeypatch.setattr(install_home_module, "tmpfs_root", lambda *a, **k: (None, "under the floor"))
    with scratch_home(tmp_path, floor=32 * 1024 ** 2) as (home, route):
        assert home == tmp_path / "home" and route == "pytest tmp_path (under the floor)"


def test_scratch_home_falls_back_when_no_holder_can_be_created(tmp_path, monkeypatch):
    not_a_dir = tmp_path / "not-a-dir"
    not_a_dir.write_text("x", encoding="utf-8")
    monkeypatch.setattr(install_home_module, "tmpfs_root", lambda *a, **k: (not_a_dir, "forced"))
    with scratch_home(tmp_path, floor=0) as (home, route):
        assert home == tmp_path / "home" and "no holder could be created there" in route


def test_scratch_home_names_its_caller_when_it_leaves_the_holder(tmp_path, monkeypatch):
    fake = tmp_path / "fake-shm"
    fake.mkdir()
    monkeypatch.setattr(install_home_module, "tmpfs_root", lambda *a, **k: (fake, "forced"))
    monkeypatch.setattr(install_home_module, "remove_tree", lambda path: None)
    with pytest.raises(AssertionError, match=r"run-case\.py left .* behind on tmpfs"):
        with scratch_home(tmp_path, floor=0, label="run-case.py") as (home, _route):
            home.mkdir()
    shutil.rmtree(fake)


# --- the control's new route must fail LOUDLY when its HOME fills (#2052) ---

_ENOSPC_CASE = """
import errno, os, runpy, sys
from pathlib import Path
root = Path(sys.argv[2]).resolve().parents[3]
sys.path.insert(0, str(root))
if sys.argv[4] == "disk":
    import tests.install_home as chooser
    chooser.tmpfs_root = lambda *a, **k: (None, "forced to disk for the test")
real_fsync = os.fsync
shm = os.path.realpath("/dev/shm") + os.sep

def classify(target):
    # tmpfs ONLY for an entry directly under the resolved /dev/shm; a parent
    # directory that merely shares the prefix is not this case's holder.
    if target.startswith(shm) and target[len(shm):].startswith("cpp-control-home-"):
        return "tmpfs"
    if "/cpp-real-adapter-control-" in target and "/home/" in target:
        return "disk"
    return None

def full(fd):
    try:
        target = os.readlink(f"/proc/self/fd/{fd}")
    except OSError:
        target = ""
    kind = classify(target)
    if kind is not None:
        print(f"INJECTED_ENOSPC {kind} {target}", file=sys.stderr, flush=True)
        raise OSError(errno.ENOSPC, "No space left on device", target)
    return real_fsync(fd)

if sys.argv[3] == "full":
    os.fsync = full
runpy.run_path(str(Path(sys.argv[2]).parents[1] / "run-case.py"), run_name="__main__")
"""


def _control_observation(case, fill, route, tmpdir=None):
    from tests.test_negative_controls import _load_harness_module

    root = Path(__file__).resolve().parents[1]
    directory = root / "controls/antigravity-skill-install-fidelity"
    spec = json.loads((directory / "control.json").read_text(encoding="utf-8"))
    harness = _load_harness_module()
    patterns = {name: re.compile(spec[name], re.MULTILINE) for name in
                ("detect_signal", "unavailable_signal", "unknown_signal", "good_signal")}
    import tempfile

    # The harness builds its case sandbox through this process's tempfile,
    # which caches its directory, so the override goes there (not TMPDIR).
    previous = tempfile.tempdir
    if tmpdir is not None:
        tempfile.tempdir = str(tmpdir)
    try:
        code, output, _diagnostic = harness._invoke(
            [sys.executable, "-c", _ENOSPC_CASE, "{gate}", "{case}", fill, route],
            root / spec["gate"], directory / "cases" / case, root)
    finally:
        tempfile.tempdir = previous
    observed = harness._observe(code, spec["good_exit"], output, patterns["detect_signal"],
                                patterns["unavailable_signal"], patterns["unknown_signal"],
                                patterns["good_signal"])
    return harness, code, output, observed


@pytest.mark.skipif(shutil.which("git") is None, reason="the control's owned source history needs git")
@pytest.mark.parametrize("case,verdict", [("good-current", "GOOD"), ("bad-stale", "BAD")])
def test_the_control_case_reads_its_declared_verdict_when_its_home_does_not_fill(case, verdict):
    """The positive half for BOTH injected cases: without it the loud failures
    below could be a broken wrapper or a case that is no longer GOOD or BAD."""
    _harness, _code, output, observed = _control_observation(case, "normal", "host")
    assert observed == verdict, output
    assert "INJECTED_ENOSPC" not in output


_PROC_FD = Path("/proc/self/fd").is_dir()


@pytest.mark.skipif(shutil.which("git") is None, reason="the control's owned source history needs git")
@pytest.mark.skipif(not _PROC_FD, reason="the ENOSPC injector maps fds to paths through /proc/self/fd")
@pytest.mark.parametrize("route", ["host", "disk"])
@pytest.mark.parametrize("case,verdict", [("good-current", "GOOD"), ("bad-stale", "BAD")])
def test_a_full_control_home_fails_loudly_never_a_changed_verdict(case, verdict, route):
    """Both of the control's HOME routes, each proven to be the route it claims.

    ``host`` uses this host's real guard at the control's 32 MiB floor: when
    /dev/shm cannot qualify the tmpfs lane is reported unverified, never
    silently run on disk. ``disk`` forces the fallback."""
    if route == "host":
        accepted, reason = tmpfs_root(floor=32 * 1024 ** 2)
        if accepted is None:
            pytest.skip(f"tmpfs lane unverified on this host: {reason}")
    harness, code, output, observed = _control_observation(case, "full", route)
    fired = [line.split(" ", 2) for line in output.splitlines() if line.startswith("INJECTED_ENOSPC ")]
    assert fired, f"precondition: the planted ENOSPC never fired\n{output}"
    kind, target = fired[0][1], Path(fired[0][2])
    assert kind == ("tmpfs" if route == "host" else "disk"), f"{route} route ran on {kind}:\n{output}"
    # The exact HOME the case used (it existed: the injection fired inside it),
    # never a glob of shared /dev/shm that another worker could populate.
    if kind == "tmpfs":
        shm = Path(os.path.realpath("/dev/shm"))
        owner = shm / target.relative_to(shm).parts[0]
    else:
        owner = next(p for p in target.parents if p.name.startswith("cpp-real-adapter-control-"))
    assert not os.path.lexists(owner), f"the case left its HOME holder {owner} behind"
    # run_host reports the failed install in its HostReport rather than
    # raising the errno, so the loud signal is the case's own traceback.
    assert code != 0 and "Traceback" in output and "setup.exit_code == 0" in output, output
    assert observed not in ("GOOD", "BAD"), f"a full HOME silently read {observed}:\n{output}"
    assert observed == harness.UNSIGNALLED, output


def test_the_control_pins_its_own_32_mib_floor():
    """run-case.py's floor is the value the 9.33 MB measurement justified."""
    import runpy

    path = Path(__file__).resolve().parents[1] / "controls/antigravity-skill-install-fidelity/run-case.py"
    control = runpy.run_path(str(path), run_name="not_main")
    assert control["CONTROL_HOME_FLOOR"] == 32 * 1024 ** 2


@pytest.mark.skipif(shutil.which("git") is None, reason="the control's owned source history needs git")
@pytest.mark.skipif(not _PROC_FD, reason="the ENOSPC injector maps fds to paths through /proc/self/fd")
def test_a_disk_home_under_a_lookalike_parent_is_still_read_as_disk(tmp_path):
    """Review pass 2: a TMPDIR whose name merely contains the holder prefix
    must not turn the disk route into a claimed tmpfs one."""
    lookalike = tmp_path / "cpp-control-home-parent"
    lookalike.mkdir()
    _harness, _code, output, _observed = _control_observation("good-current", "full", "disk", tmpdir=lookalike)
    fired = [line.split(" ", 2) for line in output.splitlines() if line.startswith("INJECTED_ENOSPC ")]
    assert fired and str(lookalike) in fired[0][2], f"precondition: the HOME was under the lookalike\n{output}"
    assert fired[0][1] == "disk", output
