"""The finish gate's own scratch root (issue #2048, scripts/gate-tmp.sh).

A full `make verify` left a 10-19 GB pytest basetemp in /tmp after every gate,
and three concurrent gates filled the host's root filesystem. The gate now
creates a private root, exports it as TMPDIR, removes it however it ends, sweeps
roots left by killed gates, and refuses to start under a free-space floor.

Every test here is a known-bad input for one of those claims, run against the
real script: a check that cannot report the other verdict is not evidence.
"""
from __future__ import annotations

import fcntl
import os
import re
import shutil
import signal
import stat
import subprocess
import time
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
LIB = ROOT / "scripts" / "gate-tmp.sh"
GATE = ROOT / "scripts" / "flow-finish-gate.sh"
FORMAT = "cpp-gate-tmp/1"
NAME = re.compile(r"cg[A-Za-z0-9]{3}")

requires_bash = pytest.mark.skipif(shutil.which("bash") is None, reason="requires bash on PATH")
requires_python3 = pytest.mark.skipif(shutil.which("python3") is None, reason="the library runs python3")
pytestmark = [requires_bash, requires_python3]


def lib(*args: str, timeout: float = 60) -> subprocess.CompletedProcess[str]:
    return subprocess.run(["bash", str(LIB), *args], capture_output=True, text=True, timeout=timeout)


def plant_root(parent: Path, name: str = "cgAbc", *, budget: int = 1, inodes: int = 1,
               uid: int | None = None, mode: int = 0o700) -> Path:
    """A root shaped exactly like one a gate creates, with no lock held."""
    root = parent / name
    root.mkdir()
    root.chmod(mode)
    marker = root / ".cpp-gate"
    marker.write_text(f"{FORMAT} uid={os.geteuid() if uid is None else uid} pid=1 start=1 "
                      f"budget_gib={budget} inodes={inodes}\n")
    (root / "pytest-of-someone").mkdir()
    (root / "pytest-of-someone" / "blob").write_bytes(b"x" * 65536)
    return root


class Holder:
    """A separate process holding a root's lifetime lock - a live gate, or a
    child that outlived one."""

    def __init__(self, root: Path) -> None:
        self.proc = subprocess.Popen(
            ["python3", "-c",
             "import fcntl,os,sys,time\n"
             "fd=os.open(sys.argv[1],os.O_RDONLY)\n"
             "fcntl.flock(fd,fcntl.LOCK_EX)\n"
             "print('locked',flush=True)\n"
             "time.sleep(120)\n",
             str(root / ".cpp-gate")],
            stdout=subprocess.PIPE, text=True)
        assert self.proc.stdout is not None
        assert self.proc.stdout.readline().strip() == "locked", "precondition: the holder took the lock"

    def release(self) -> None:
        self.proc.kill()
        self.proc.wait(timeout=10)


def lock_is_free(root: Path) -> bool:
    fd = os.open(root / ".cpp-gate", os.O_RDONLY)
    try:
        fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        return True
    except BlockingIOError:
        return False
    finally:
        os.close(fd)


# --- the library ---------------------------------------------------------------

def test_the_library_sources_cleanly_and_defines_its_verbs() -> None:
    """The Python program is a single-quoted shell string: one apostrophe in it
    ends the string and breaks every gate (it did, once, during #2048)."""
    text = LIB.read_text()
    program = text.split("_GATE_TMP_PY='", 1)[1].split("\n'\n", 1)[0]
    assert "'" not in program
    got = subprocess.run(["bash", "-c", '. "$1" && declare -F gate_tmp_begin gate_tmp_end gate_tmp_refusal',
                          "probe", str(LIB)], capture_output=True, text=True, timeout=30)
    assert got.returncode == 0 and got.stderr == "", got.stderr
    assert LIB.stat().st_mode & 0o111, "the library is executable, like every bundled helper"


def test_sweep_removes_a_stale_root_and_reports_what_it_freed(tmp_path: Path) -> None:
    root = plant_root(tmp_path)
    assert lock_is_free(root), "precondition: nobody holds the planted root"
    got = lib("sweep", str(tmp_path))
    assert not root.exists(), got.stdout
    assert f"GATE_TMP_SWEPT: {root} (" in got.stdout
    assert "GATE_TMP_SWEEP: removed=1 kept=0" in got.stdout


def test_sweep_never_touches_a_live_root(tmp_path: Path) -> None:
    """A concurrent live gate (or a child that outlived a killed one) holds the
    lifetime lock; its root must survive any other gate's sweep."""
    root = plant_root(tmp_path)
    holder = Holder(root)
    try:
        assert not lock_is_free(root), "precondition: the root's lock is held"
        got = lib("sweep", str(tmp_path))
        assert (root / "pytest-of-someone" / "blob").exists(), got.stdout
        assert "removed=0 kept=1" in got.stdout
    finally:
        holder.release()
    assert "removed=1" in lib("sweep", str(tmp_path)).stdout, "released, it is stale and swept"


@pytest.mark.parametrize("shape", ["unmarked", "wrong-mode", "foreign-uid", "foreign-format",
                                   "marker-symlink", "root-symlink", "name-too-long", "pytest-of"])
def test_sweep_leaves_everything_it_cannot_prove_is_a_dead_gate_root(tmp_path: Path, shape: str) -> None:
    victim = tmp_path / "victim"
    victim.mkdir()
    (victim / "keep").write_text("not ours")
    if shape == "unmarked":
        entry = tmp_path / "cgAbc"
        entry.mkdir(mode=0o700)
        (entry / "keep").write_text("x")
    elif shape == "wrong-mode":
        entry = plant_root(tmp_path, mode=0o755)
    elif shape == "foreign-uid":
        entry = plant_root(tmp_path, uid=os.geteuid() + 1)
    elif shape == "foreign-format":
        entry = plant_root(tmp_path)
        (entry / ".cpp-gate").write_text(f"something-else uid={os.geteuid()} \n")
    elif shape == "marker-symlink":
        entry = tmp_path / "cgAbc"
        entry.mkdir(mode=0o700)
        real = victim / "marker"
        real.write_text(f"{FORMAT} uid={os.geteuid()} pid=1\n")
        (entry / ".cpp-gate").symlink_to(real)
    elif shape == "root-symlink":
        target = plant_root(victim, "cgXyz")
        entry = tmp_path / "cgAbc"
        entry.symlink_to(target, target_is_directory=True)
    elif shape == "name-too-long":
        entry = plant_root(tmp_path, "cgAbcd")
    else:
        entry = plant_root(tmp_path, "pytest-of-cooneycw")
    before = sorted(str(p.relative_to(tmp_path)) for p in tmp_path.rglob("*"))
    assert os.path.lexists(entry), "precondition: the planted entry exists"
    got = lib("sweep", str(tmp_path))
    after = sorted(str(p.relative_to(tmp_path)) for p in tmp_path.rglob("*"))
    assert after == before, got.stdout
    assert "removed=0" in got.stdout


def test_removal_clears_write_protected_trees_and_never_follows_a_link_out(tmp_path: Path) -> None:
    root = plant_root(tmp_path)
    locked = root / "pytest-of-someone" / "ro"
    (locked / "inner").mkdir(parents=True)
    (locked / "inner" / "file").write_text("x")
    (locked / "inner" / "file").chmod(0o400)
    (locked / "inner").chmod(0o500)
    locked.chmod(0o500)
    outside = tmp_path / "outside"
    outside.mkdir()
    (outside / "precious").write_text("keep")
    outside.chmod(0o500)
    (root / "link-out").symlink_to(outside, target_is_directory=True)
    assert not os.access(locked, os.W_OK) or os.geteuid() == 0, "precondition: a write-protected dir"
    got = lib("remove", str(root), "1")
    assert got.returncode == 0, got.stdout + got.stderr
    assert "GATE_TMP_REMOVE: removed" in got.stdout
    assert not root.exists()
    assert (outside / "precious").read_text() == "keep"
    assert stat.S_IMODE(outside.stat().st_mode) == 0o500, "the link target's mode was not changed"
    outside.chmod(0o700)


def test_removal_keeps_a_root_a_child_still_writes_to(tmp_path: Path) -> None:
    root = plant_root(tmp_path)
    holder = Holder(root)
    try:
        got = lib("remove", str(root), "0.5")
        assert got.returncode == 1
        assert "retained" in got.stdout and "still holds the lifetime lock" in got.stdout
        assert (root / "pytest-of-someone" / "blob").exists()
    finally:
        holder.release()


def test_removal_refuses_what_is_not_a_verified_gate_root(tmp_path: Path) -> None:
    plain = tmp_path / "cgAbc"
    plain.mkdir(mode=0o700)
    (plain / "data").write_text("x")
    got = lib("remove", str(plain), "0")
    assert got.returncode == 1 and "not a verified gate root" in got.stdout
    assert (plain / "data").exists()


def test_the_floor_refuses_below_free_bytes_and_below_free_inodes(tmp_path: Path) -> None:
    root = plant_root(tmp_path)
    huge = str(10 ** 11)
    bytes_short = lib("floor", str(root), huge, "1")
    assert bytes_short.returncode == 1, bytes_short.stdout
    assert bytes_short.stdout.startswith("GATE_TMP_FLOOR: refused ("), bytes_short.stdout
    assert f"{tmp_path} has " in bytes_short.stdout
    inodes_short = lib("floor", str(root), "1", huge)
    assert inodes_short.returncode == 1 and "refused" in inodes_short.stdout
    fine = lib("floor", str(root), "1", "1")
    assert fine.returncode == 0 and fine.stdout.startswith("GATE_TMP_FLOOR: ok ("), fine.stdout


def test_the_floor_charges_every_live_gate_its_recorded_budget(tmp_path: Path) -> None:
    """Three gates cannot all admit against the same last headroom: a live
    neighbour's recorded budget is added to ours. A STALE neighbour (lock free)
    is not charged - it is about to be swept."""
    mine = plant_root(tmp_path, "cgMin")
    free_gib = shutil.disk_usage(tmp_path).free // 1024 ** 3
    assert free_gib >= 2, "precondition: enough free space for a 1 GiB gate"
    neighbour = plant_root(tmp_path, "cgNbr", budget=free_gib + 10)
    assert lib("floor", str(mine), "1", "1").returncode == 0, "a stale neighbour is not charged"
    holder = Holder(neighbour)
    try:
        got = lib("floor", str(mine), "1", "1")
        assert got.returncode == 1, got.stdout
        assert "2 live gate(s)" in got.stdout
    finally:
        holder.release()


@pytest.mark.parametrize("value", ["0", "abc", "-5", ""])
def test_a_budget_that_is_not_a_positive_whole_number_is_refused_never_disabled(tmp_path: Path, value: str) -> None:
    root = plant_root(tmp_path)
    got = lib("floor", str(root), value, "1")
    assert got.returncode == 1 and "CPP_GATE_TMP_BUDGET_GIB must be a positive whole number" in got.stdout


# --- the gate ------------------------------------------------------------------

#: A `make` stand-in that writes into $TMPDIR the way pytest does - a basetemp
#: tree including a write-protected directory - records the TMPDIR it saw, and
#: then behaves as the test asks.
_MAKE = """#!/usr/bin/env bash
echo "$TMPDIR" >> "{log}"
base="$TMPDIR/pytest-of-test/pytest-0"
mkdir -p "$base/ro/inner"
head -c 262144 /dev/zero > "$base/blob"
chmod 0500 "$base/ro/inner" "$base/ro"
case "${{STUB_MODE:-ok}}" in
  fail) exit 2 ;;
  hang) : > "{started}"; exec sleep 60 ;;
esac
exit 0
"""


def gate_env(tmp_path: Path, **extra: str) -> tuple[dict[str, str], Path]:
    bindir = tmp_path / "bin"
    bindir.mkdir(exist_ok=True)
    make = bindir / "make"
    make.write_text(_MAKE.format(log=tmp_path / "make.tmpdir", started=tmp_path / "make.started"))
    make.chmod(0o755)
    (tmp_path / "Makefile").write_text("lint:\ntest:\ntypecheck:\nverify:\n")
    private = tmp_path / "tmp"
    private.mkdir(exist_ok=True)
    env = {
        "PATH": f"{bindir}:{os.environ['PATH']}",
        "HOME": os.environ.get("HOME", str(tmp_path)),
        "FLOW_GATE_CPP_DIR": "",
        "CLAUDE_PLUGIN_ROOT": str(ROOT),
        "CPP_COORDINATION_ADMISSION_FILE": "/nonexistent/cpp-test-suite/coordination-admission-is-off",
        "CPP_GATE_TMP_BUDGET_GIB": "1",
        "CPP_GATE_TMP_INODE_BUDGET": "1000",
        "TMPDIR": str(private),
    }
    env.update(extra)
    return env, private


def run_gate(tmp_path: Path, *args: str, **extra: str) -> tuple[subprocess.CompletedProcess[str], Path]:
    env, private = gate_env(tmp_path, **extra)
    got = subprocess.run(["bash", str(GATE), *args], cwd=tmp_path, env=env,
                         capture_output=True, text=True, timeout=120)
    return got, private


def announced_root(stdout: str) -> Path:
    found = re.findall(r"^FLOW_FINISH_GATE_TMP: (/\S+)$", stdout, re.MULTILINE)
    assert len(found) == 1, stdout
    return Path(found[0])


@pytest.mark.parametrize("mode", ["ok", "fail"])
def test_a_gate_removes_its_root_whatever_the_verdict(tmp_path: Path, mode: str) -> None:
    got, private = run_gate(tmp_path, STUB_MODE=mode)
    root = announced_root(got.stdout)
    seen = (tmp_path / "make.tmpdir").read_text().split()
    assert seen and set(seen) == {str(root)}, "the printed root is the TMPDIR the gate's work used"
    assert root.parent == private and NAME.fullmatch(root.name)
    assert re.search(r"^FLOW_FINISH_GATE: (ok|warn|fail)", got.stdout, re.MULTILINE), got.stdout
    if mode == "fail":
        assert got.returncode == 1, got.stdout
    assert re.search(rf"^FLOW_FINISH_GATE_TMP: removed {re.escape(str(root))} \(\d+ bytes\)$", got.stdout,
                     re.MULTILINE), got.stdout
    assert list(private.iterdir()) == [], "nothing is left in TMPDIR after the gate"
    assert got.stderr.rstrip().splitlines()[-1].startswith("FLOW_FINISH_GATE_EXIT="), "exit line stays last"


def test_keep_basetemp_keeps_the_root_and_names_it(tmp_path: Path) -> None:
    got, private = run_gate(tmp_path, KEEP_BASETEMP="1")
    root = announced_root(got.stdout)
    assert f"FLOW_FINISH_GATE_TMP: retained {root} (KEEP_BASETEMP=1" in got.stdout
    assert (root / "pytest-of-test" / "pytest-0" / "blob").exists()
    assert "removed=1" in lib("sweep", str(private)).stdout, "kept, it is still an ordinary stale root"


def test_below_the_floor_the_gate_refuses_by_name_before_any_work(tmp_path: Path) -> None:
    got, private = run_gate(tmp_path, CPP_GATE_TMP_BUDGET_GIB=str(10 ** 9))
    assert got.returncode == 1
    assert re.search(r"^FLOW_FINISH_GATE: fail \(tmp floor: .* has .* free; 1 live gate\(s\) need .*; "
                     r"no gate work started\)$", got.stdout, re.MULTILINE), got.stdout
    assert not (tmp_path / "make.tmpdir").exists(), "make never ran"
    assert list(private.iterdir()) == [], "the refused gate removed its own root"


def test_the_ci_enrolment_mode_creates_no_root(tmp_path: Path) -> None:
    got, private = run_gate(tmp_path, "--enrolment-only")
    assert "FLOW_FINISH_GATE_TMP" not in got.stdout
    assert list(private.iterdir()) == []


def _start_hanging_gate(tmp_path: Path, **extra: str) -> tuple[subprocess.Popen[str], Path, Path]:
    env, private = gate_env(tmp_path, STUB_MODE="hang", **extra)
    gate = subprocess.Popen(["bash", str(GATE)], cwd=tmp_path, env=env, text=True,
                            stdout=subprocess.PIPE, stderr=subprocess.PIPE, start_new_session=True)
    started = tmp_path / "make.started"
    deadline = time.monotonic() + 60
    while not started.exists():
        assert gate.poll() is None, gate.communicate()
        assert time.monotonic() < deadline, "the gate never reached its work"
        time.sleep(0.05)
    roots = [p for p in private.iterdir() if NAME.fullmatch(p.name)]
    assert len(roots) == 1
    return gate, private, roots[0]


def test_sigterm_to_the_whole_gate_removes_its_root(tmp_path: Path) -> None:
    """The ordinary interruption: the gate's process group gets SIGTERM (a
    terminal Ctrl-C, a supervisor stopping it). The EXIT trap runs, the children
    are gone within the removal's wait, and the root is removed."""
    gate, private, root = _start_hanging_gate(tmp_path)
    os.killpg(gate.pid, signal.SIGTERM)
    stdout, stderr = gate.communicate(timeout=60)
    assert "FLOW_FINISH_GATE_EXIT=128" in stderr, stderr
    assert f"FLOW_FINISH_GATE_TMP: removed {root}" in stdout, stdout
    assert list(private.iterdir()) == []


def test_a_timeout_kill_removes_the_root(tmp_path: Path) -> None:
    """timeout(1) signals the gate's whole process group, so its children die
    with it and the EXIT trap removes the root within the removal's wait."""
    if shutil.which("timeout") is None:
        pytest.skip("requires timeout(1)")
    env, private = gate_env(tmp_path, STUB_MODE="hang")
    got = subprocess.run(["timeout", "-s", "TERM", "3", "bash", str(GATE)], cwd=tmp_path, env=env,
                         capture_output=True, text=True, timeout=120)
    assert got.returncode == 124, "precondition: the gate was stopped by the timeout"
    root = announced_root(got.stdout)
    assert (tmp_path / "make.started").exists(), "precondition: killed while its work ran"
    assert f"FLOW_FINISH_GATE_TMP: removed {root}" in got.stdout, got.stdout
    assert list(private.iterdir()) == []


@pytest.mark.parametrize("how", ["sigterm-gate-only", "sigkill"])
def test_a_gate_killed_while_its_child_lives_is_swept_once_the_child_is_gone(tmp_path: Path, how: str) -> None:
    """The accepted limitation R3 (#1964): a signal to the gate's shell ALONE
    leaves its child running and still holding the lifetime lock, so the root is
    KEPT rather than deleted under a writer. Once the child is gone the lock is
    free and the next gate's sweep removes it."""
    gate, private, root = _start_hanging_gate(tmp_path, CPP_GATE_TMP_REMOVE_WAIT_SECONDS="1")
    os.kill(gate.pid, signal.SIGKILL if how == "sigkill" else signal.SIGTERM)
    gate.wait(timeout=60)  # the shell only: its child still holds the output pipes
    try:
        assert root.exists(), "a child still writes: the root was not deleted under it"
        assert not lock_is_free(root), "precondition: the surviving child holds the lock"
        assert "removed=0 kept=1" in lib("sweep", str(private)).stdout, "a live child's root is never swept"
    finally:
        os.killpg(gate.pid, signal.SIGKILL)
        stdout, _ = gate.communicate(timeout=60)
    if how == "sigterm-gate-only":
        assert f"FLOW_FINISH_GATE_TMP: retained {root} (a child still holds the lifetime lock" in stdout, stdout
    deadline = time.monotonic() + 30
    while not lock_is_free(root):
        assert time.monotonic() < deadline, "the child never let go"
        time.sleep(0.05)
    got, _ = run_gate(tmp_path)
    assert f"FLOW_FINISH_GATE_TMP_SWEPT: {root} (" in got.stdout, got.stdout
    assert list(private.iterdir()) == []


def test_a_concurrent_live_gate_is_untouched_by_another_gate(tmp_path: Path) -> None:
    first, private, first_root = _start_hanging_gate(tmp_path)
    try:
        other = tmp_path / "b"
        other.mkdir()
        env, _ = gate_env(other, TMPDIR=str(private))
        got = subprocess.run(["bash", str(GATE)], cwd=other, env=env, capture_output=True, text=True, timeout=120)
        second_root = announced_root(got.stdout)
        assert second_root != first_root
        assert "2 live gate(s)" in got.stdout, got.stdout
        assert f"FLOW_FINISH_GATE_TMP: removed {second_root}" in got.stdout
        assert (first_root / "pytest-of-test" / "pytest-0" / "blob").exists(), "the live gate's tree survived"
    finally:
        os.killpg(first.pid, signal.SIGTERM)
        first.communicate(timeout=60)
    assert list(private.iterdir()) == []
