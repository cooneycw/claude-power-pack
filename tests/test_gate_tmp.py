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
import sys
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
        assert re.search(r"2 verified live root\(s\) for uid \d+ need", got.stdout)
    finally:
        holder.release()


@pytest.mark.parametrize("value", ["0", "abc", "-5", ""])
def test_a_budget_that_is_not_a_positive_whole_number_is_refused_never_disabled(tmp_path: Path, value: str) -> None:
    root = plant_root(tmp_path)
    got = lib("floor", str(root), value, "1")
    assert got.returncode == 1 and "CPP_GATE_TMP_BUDGET_GIB must be a positive whole number" in got.stdout


# --- the gate ------------------------------------------------------------------

_MAKE_HANG_SLEEP_SECONDS = 120
_TIMEOUT_KILL_SECONDS = 20
_CHILD_READY_TIMEOUT_SECONDS = 60.0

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
  hang) : > "{started}"; exec sleep {hang_sleep} ;;
esac
exit 0
"""


def _wait_for_child_ready(
    proc: subprocess.Popen[str],
    ready: Path,
    *,
    timeout: float = _CHILD_READY_TIMEOUT_SECONDS,
    poll_interval: float = 0.05,
) -> None:
    """Wait for a hanging gate to write its work marker without masking crashes or stalls (#2228)."""
    deadline = time.monotonic() + timeout
    while not ready.exists():
        if proc.poll() is not None:
            try:
                out, err = proc.communicate(timeout=5)
            except subprocess.TimeoutExpired:
                out, err = "", ""
            tail = (err or out).strip()[-400:]
            raise AssertionError(
                f"child exited (rc={proc.returncode}) before becoming ready ({ready.name}); output tail: {tail!r}"
            )
        if time.monotonic() >= deadline:
            raise AssertionError(
                f"child never became ready within {timeout:g}s ({ready.name}) while still running"
            )
        time.sleep(poll_interval)


def gate_env(tmp_path: Path, **extra: str) -> tuple[dict[str, str], Path]:
    bindir = tmp_path / "bin"
    bindir.mkdir(exist_ok=True)
    make = bindir / "make"
    make.write_text(
        _MAKE.format(
            log=tmp_path / "make.tmpdir",
            started=tmp_path / "make.started",
            hang_sleep=_MAKE_HANG_SLEEP_SECONDS,
        )
    )
    make.chmod(0o755)
    (tmp_path / "Makefile").write_text("lint:\ntest:\ntypecheck:\nverify:\n")
    private = tmp_path / "tmp"
    private.mkdir(mode=0o700, exist_ok=True)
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
    if mode == "fail":
        assert got.returncode == 1, got.stdout
        assert re.search(r"^FLOW_FINISH_GATE: fail", got.stdout, re.MULTILINE), got.stdout
    else:
        assert re.search(r"^FLOW_FINISH_GATE: (ok|warn)", got.stdout, re.MULTILINE), got.stdout
    assert re.search(rf"^FLOW_FINISH_GATE_TMP: removed {re.escape(str(root))} \(\d+ bytes\)$", got.stdout,
                     re.MULTILINE), got.stdout
    assert list(private.iterdir()) == [], "nothing is left in TMPDIR after the gate"
    assert got.stderr.rstrip().splitlines()[-1].startswith("FLOW_FINISH_GATE_EXIT="), "exit line stays last"


def test_keep_basetemp_only_stops_this_gates_own_removal(tmp_path: Path) -> None:
    """KEEP_BASETEMP=1 keeps the root at THIS gate's exit and names it. Narrowed
    at the counter-model ceiling (#2048 pass 3): once the gate has exited the
    root is stale like any other, and a later gate's sweep removes it."""
    got, private = run_gate(tmp_path, KEEP_BASETEMP="1")
    root = announced_root(got.stdout)
    retained = f"FLOW_FINISH_GATE_TMP: retained {root} (KEEP_BASETEMP=1: not removed by this gate"
    assert retained in got.stdout, got.stdout
    assert (root / "pytest-of-test" / "pytest-0" / "blob").exists()
    assert lock_is_free(root), "precondition: the keeping gate has exited"
    assert f"GATE_TMP_SWEPT: {root} (" in lib("sweep", str(private)).stdout


def test_below_the_floor_the_gate_refuses_by_name_before_any_work(tmp_path: Path) -> None:
    got, private = run_gate(tmp_path, CPP_GATE_TMP_BUDGET_GIB=str(10 ** 9))
    assert got.returncode == 1
    assert re.search(r"^FLOW_FINISH_GATE: fail \(tmp floor: .* has .* free; "
                     r"1 verified live root\(s\) for uid \d+ need .*; "
                     r"no gate work started\)$", got.stdout, re.MULTILINE), got.stdout
    assert not (tmp_path / "make.tmpdir").exists(), "make never ran"
    assert list(private.iterdir()) == [], "the refused gate removed its own root"


def test_the_ci_enrolment_mode_creates_no_root(tmp_path: Path) -> None:
    """Woodpecker's shape. It must REACH the enrolment decision (a gate that
    died on a missing helper would also leave no root), and touch nothing."""
    got, private = run_gate(tmp_path, "--enrolment-only", "--branch", "issue-1-x")
    assert got.stdout.startswith("FLOW_FINISH_GATE_COUNTER_MODEL: "), got.stdout + got.stderr
    assert re.search(r"^FLOW_FINISH_GATE: fail \(counter-model line ", got.stdout, re.MULTILINE), got.stdout
    assert "FLOW_FINISH_GATE_TMP" not in got.stdout
    assert list(private.iterdir()) == []


def test_an_unreadable_parent_is_refused_never_read_as_empty(tmp_path: Path) -> None:
    """A parent the gate can write and search but not LIST: the live gates in it
    are unknown, so neither the sweep nor the floor may answer as if alone."""
    if os.geteuid() == 0:
        pytest.skip("root lists any directory")
    parent = tmp_path / "parent"
    parent.mkdir()
    holder_root = plant_root(parent, budget=10 ** 9)
    holder = Holder(holder_root)
    parent.chmod(0o300)
    try:
        assert not os.access(parent, os.R_OK), "precondition: the parent cannot be listed"
        sweep = lib("sweep", str(parent))
        assert sweep.returncode == 3 and "GATE_TMP_SWEEP: unscanned (" in sweep.stdout, sweep.stdout
        mine = parent / "cgMin"
        mine.mkdir(mode=0o700)
        (mine / ".cpp-gate").write_text(f"{FORMAT} uid={os.geteuid()} pid=1 start=1 budget_gib=1 inodes=1\n")
        floor = lib("floor", str(mine), "1", "1")
        assert floor.returncode == 1 and "could not be read" in floor.stdout, floor.stdout
        got, _ = run_gate(tmp_path, TMPDIR=str(parent))
        assert got.returncode == 1
        assert "FLOW_FINISH_GATE: fail (tmp root: the parent could not be swept" in got.stdout, got.stdout
        assert not (tmp_path / "make.tmpdir").exists(), "make never ran"
    finally:
        parent.chmod(0o700)
        holder.release()


def test_no_python3_runs_unmanaged_and_says_so_everywhere(tmp_path: Path) -> None:
    """The gate publishes that an unenrolled repository works without Python
    (tests/test_counter_model_enrolment_answer.py), so with no python3 it runs
    UNMANAGED - and says so on stdout, on stderr AND in its verdict line, so no
    reader can mistake it for a protected run (orchestrator ruling, #2048)."""
    bindir = tmp_path / "nopython"
    bindir.mkdir()
    for directory in ("/usr/local/bin", "/usr/bin", "/bin"):
        if not os.path.isdir(directory):
            continue
        for name in os.listdir(directory):
            if name.startswith("python") or (bindir / name).exists() or (bindir / name).is_symlink():
                continue
            (bindir / name).symlink_to(os.path.join(directory, name))
    env, private = gate_env(tmp_path)
    env["PATH"] = f"{tmp_path / 'bin'}:{bindir}"
    assert shutil.which("python3", path=env["PATH"]) is None, "precondition: no python3 on the gate's PATH"
    assert shutil.which("make", path=env["PATH"]) == str(tmp_path / "bin" / "make")
    got = subprocess.run(["bash", str(GATE)], cwd=tmp_path, env=env, capture_output=True, text=True, timeout=120)
    note = "unmanaged (python3 is not on PATH: no private root, free-space floor or sweep)"
    assert f"FLOW_FINISH_GATE_TMP: {note}" in got.stdout, got.stdout
    assert f"FLOW_FINISH_GATE_TMP: {note}" in got.stderr, got.stderr
    verdict_note = r"^FLOW_FINISH_GATE: \S.*\(tmp unmanaged: python3 is not on PATH"
    assert re.search(verdict_note, got.stdout, re.MULTILINE), got.stdout
    assert (tmp_path / "make.tmpdir").read_text().split()[0] == str(private), "the work ran with the caller TMPDIR"
    assert not [p for p in private.iterdir() if NAME.fullmatch(p.name)], "no root was created"


def test_a_relative_tmpdir_becomes_an_absolute_root(tmp_path: Path) -> None:
    got, _ = run_gate(tmp_path, TMPDIR="tmp")
    root = announced_root(got.stdout)
    assert root.is_absolute() and root.parent == (tmp_path / "tmp").resolve(), got.stdout
    assert (tmp_path / "make.tmpdir").read_text().split() == [str(root)] * 4


@pytest.mark.parametrize("wait", ["nan", "inf", "-1", "301", "abc"])
def test_a_removal_wait_that_could_hang_the_exit_is_refused_before_work(tmp_path: Path, wait: str) -> None:
    got, private = run_gate(tmp_path, CPP_GATE_TMP_REMOVE_WAIT_SECONDS=wait)
    assert got.returncode == 1
    assert "CPP_GATE_TMP_REMOVE_WAIT_SECONDS must be 0-300 seconds" in got.stdout, got.stdout
    assert not (tmp_path / "make.tmpdir").exists()
    assert list(private.iterdir()) == []


def test_the_cpp_runner_hands_the_lock_to_its_steps(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """CPP's runner starts each step with close_fds in its own session. Without
    handing the lock on, a gate killed while `make verify` ran on would see it
    free and delete the tree under a live pytest (counter-model review, #2048)."""
    from lib.cicd.steps import ShellStep, StepDef

    root = plant_root(tmp_path)
    fd = os.open(root / ".cpp-gate", os.O_RDONLY)
    try:
        fcntl.flock(fd, fcntl.LOCK_EX)
        monkeypatch.setenv("TMPDIR", str(root))  # the gate exports TMPDIR=<root>
        monkeypatch.setenv("CPP_GATE_TMP_LOCK_FD", str(fd))
        probe = f"{shutil.which('python3') or 'python3'} -c 'import os; os.fstat({fd})'"
        result = ShellStep(StepDef(id="probe", command=probe)).execute({"project_root": str(tmp_path)})
        assert result.exit_code == 0, f"the step did not inherit the lock descriptor: {result}"
        monkeypatch.setenv("CPP_GATE_TMP_LOCK_FD", "not-a-number")
        assert ShellStep(StepDef(id="ok", command="true")).execute({"project_root": str(tmp_path)}).exit_code == 0
    finally:
        os.close(fd)


def _start_hanging_gate(tmp_path: Path, **extra: str) -> tuple[subprocess.Popen[str], Path, Path]:
    umask = extra.pop("GATE_UMASK", None)
    env, private = gate_env(tmp_path, STUB_MODE="hang", **extra)
    argv = ["bash", "-c", f'umask {umask}; exec bash "$0"', str(GATE)] if umask else ["bash", str(GATE)]
    gate = subprocess.Popen(argv, cwd=tmp_path, env=env, text=True,
                            stdout=subprocess.PIPE, stderr=subprocess.PIPE, start_new_session=True)
    started = tmp_path / "make.started"
    try:
        _wait_for_child_ready(gate, started)
    except BaseException:
        if gate.poll() is None:
            os.killpg(gate.pid, signal.SIGKILL)
            gate.communicate(timeout=10)
        raise
    roots = [p for p in private.iterdir() if NAME.fullmatch(p.name)]
    assert len(roots) == 1
    return gate, private, roots[0]


def test_wait_for_child_ready_distinguishes_early_exit_from_stall(tmp_path: Path) -> None:
    assert _TIMEOUT_KILL_SECONDS < _MAKE_HANG_SLEEP_SECONDS
    early = subprocess.Popen(
        [sys.executable, "-c", "import sys; sys.stderr.write('gate-died-early\\n'); raise SystemExit(9)"],
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
    )
    with pytest.raises(AssertionError, match=r"child exited \(rc=9\) before becoming ready.*gate-died-early"):
        _wait_for_child_ready(early, tmp_path / "make.started", timeout=5.0, poll_interval=0.01)

    stalled = subprocess.Popen(
        [sys.executable, "-c", "import time; time.sleep(30)"],
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
    )
    try:
        with pytest.raises(
            AssertionError, match=r"child never became ready within 0\.1s \(make\.started\) while still running",
        ):
            _wait_for_child_ready(stalled, tmp_path / "make.started", timeout=0.1, poll_interval=0.01)
    finally:
        stalled.kill()
        stalled.communicate(timeout=5)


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
    assert _TIMEOUT_KILL_SECONDS < _MAKE_HANG_SLEEP_SECONDS
    env, private = gate_env(tmp_path, STUB_MODE="hang")
    got = subprocess.run(
        ["timeout", "-s", "TERM", str(_TIMEOUT_KILL_SECONDS), "bash", str(GATE)],
        cwd=tmp_path,
        env=env,
        capture_output=True,
        text=True,
        timeout=120,
    )
    assert got.returncode == 124, f"precondition: the gate was stopped by the timeout\n{got.stdout}{got.stderr}"
    assert (tmp_path / "make.started").exists(), (
        f"child never became ready: gate did not reach make.started before timeout(1) fired at "
        f"{_TIMEOUT_KILL_SECONDS}s\nstdout={got.stdout!r}\nstderr={got.stderr!r}"
    )
    root = announced_root(got.stdout)
    assert f"FLOW_FINISH_GATE_TMP: removed {root}" in got.stdout, got.stdout
    assert "FLOW_FINISH_GATE_EXIT=128" in got.stderr, got.stderr
    assert list(private.iterdir()) == []


def _wrap_python3_for_remove(tmp_path: Path, snippet: str) -> None:
    """Intercept only `gate-tmp.sh` `remove` calls to python3 without altering earlier steps."""
    real_python = shutil.which("python3")
    assert real_python is not None
    bindir = tmp_path / "bin"
    bindir.mkdir(exist_ok=True)
    wrapper = bindir / "python3"
    wrapper.write_text(
        "#!/usr/bin/env bash\n"
        "for arg in \"$@\"; do\n"
        "  if [[ \"$arg\" == \"remove\" ]]; then\n"
        f"{snippet}\n"
        "    break\n"
        "  fi\n"
        "done\n"
        f"exec {real_python!r} \"$@\"\n",
        encoding="utf-8",
    )
    wrapper.chmod(0o755)


def test_double_sigterm_still_completes_cleanup_and_exit_marker(tmp_path: Path) -> None:
    """Deterministic regression test for GNU timeout(1)'s double-SIGTERM race (#2228).

    GNU timeout sends kill(pid, SIGTERM) followed by kill(0, SIGTERM). Without an
    EXIT-trap signal shield in _gate_on_exit, the second SIGTERM kills bash/cleanup
    mid-flight, leaving the scratch root behind and dropping FLOW_FINISH_GATE_EXIT.
    """
    marker = tmp_path / "remove.started"
    release = tmp_path / "remove.release"
    _wrap_python3_for_remove(
        tmp_path,
        f"    : > {str(marker)!r}\n"
        f"    _n=0\n"
        f"    while [[ ! -f {str(release)!r} && $_n -lt 750 ]]; do sleep 0.02; _n=$((_n + 1)); done",
    )
    gate, private, root = _start_hanging_gate(tmp_path)
    try:
        # First SIGTERM targets the gate shell (mirrors timeout's kill(pid, SIGTERM)).
        os.kill(gate.pid, signal.SIGTERM)
        # Wait until _gate_on_exit is demonstrably blocked inside gate_tmp_end's remove call.
        deadline = time.monotonic() + 15.0
        while not marker.exists() and gate.poll() is None and time.monotonic() < deadline:
            time.sleep(0.01)
        assert marker.exists(), "cleanup never reached remove after first SIGTERM"
        assert gate.poll() is None, "gate exited before second SIGTERM could arrive during cleanup"
        # Second SIGTERM hits the entire process group while removal is blocked.
        os.killpg(gate.pid, signal.SIGTERM)
        time.sleep(0.05)
        release.write_text("", encoding="utf-8")
        stdout, stderr = gate.communicate(timeout=30)
    finally:
        if gate.poll() is None:
            os.killpg(gate.pid, signal.SIGKILL)
            gate.communicate(timeout=10)
    assert gate.returncode == -signal.SIGTERM, stdout + stderr
    assert f"FLOW_FINISH_GATE_TMP: removed {root}" in stdout, stdout + stderr
    assert "FLOW_FINISH_GATE_EXIT=128" in stderr, stderr
    assert list(private.iterdir()) == []


def test_stalled_cleanup_is_bounded_and_reported(tmp_path: Path) -> None:
    """The EXIT-trap signal shield must never turn a stalled cleanup into a hang (#2228)."""
    if shutil.which("timeout") is None:
        pytest.skip("requires timeout(1)")
    _wrap_python3_for_remove(tmp_path, "    exec sleep 60")
    gate, private, root = _start_hanging_gate(
        tmp_path,
        CPP_GATE_TMP_REMOVE_WAIT_SECONDS="0",
        CPP_GATE_TMP_CLEANUP_TIMEOUT_SECONDS="5",
    )
    try:
        started = time.monotonic()
        os.killpg(gate.pid, signal.SIGTERM)
        stdout, stderr = gate.communicate(timeout=30)
        elapsed = time.monotonic() - started
    finally:
        if gate.poll() is None:
            os.killpg(gate.pid, signal.SIGKILL)
            gate.communicate(timeout=10)
        if root.exists():
            shutil.rmtree(root, ignore_errors=True)
    assert elapsed < 20.0, f"stalled cleanup took {elapsed:.2f}s (expected bounded near 5s)"
    assert gate.returncode == -signal.SIGTERM, stdout + stderr
    assert "cleanup timed out after 5s" in stdout, stdout + stderr
    assert "FLOW_FINISH_GATE_EXIT=128" in stderr, stderr


def test_stalled_cleanup_is_bounded_without_timeout_binary(tmp_path: Path) -> None:
    """When timeout(1) is absent from PATH, the python3 watchdog still bounds cleanup (#2228)."""
    notimeout = tmp_path / "notimeout"
    notimeout.mkdir()
    for directory in ("/usr/local/bin", "/usr/bin", "/bin"):
        if not os.path.isdir(directory):
            continue
        for name in os.listdir(directory):
            if name == "timeout" or (notimeout / name).exists() or (notimeout / name).is_symlink():
                continue
            (notimeout / name).symlink_to(os.path.join(directory, name))
    _wrap_python3_for_remove(tmp_path, "    exec sleep 60")
    no_timeout_path = f"{tmp_path / 'bin'}:{notimeout}"
    assert shutil.which("timeout", path=no_timeout_path) is None, "precondition: timeout is absent"
    assert shutil.which("python3", path=no_timeout_path) is not None, "precondition: python3 is present"
    gate, private, root = _start_hanging_gate(
        tmp_path,
        PATH=no_timeout_path,
        CPP_GATE_TMP_REMOVE_WAIT_SECONDS="0",
        CPP_GATE_TMP_CLEANUP_TIMEOUT_SECONDS="5",
    )
    try:
        started = time.monotonic()
        os.killpg(gate.pid, signal.SIGTERM)
        stdout, stderr = gate.communicate(timeout=30)
        elapsed = time.monotonic() - started
    finally:
        if gate.poll() is None:
            os.killpg(gate.pid, signal.SIGKILL)
            gate.communicate(timeout=10)
        if root.exists():
            shutil.rmtree(root, ignore_errors=True)
    assert elapsed < 20.0, f"stalled cleanup without timeout took {elapsed:.2f}s (expected bounded near 5s)"
    assert gate.returncode == -signal.SIGTERM, stdout + stderr
    assert "cleanup timed out after 5s" in stdout, stdout + stderr
    assert "FLOW_FINISH_GATE_EXIT=128" in stderr, stderr


@pytest.mark.parametrize("stub_rc", [124, 125, 137])
def test_cleanup_launch_and_immediate_kill_failures_are_reported(tmp_path: Path, stub_rc: int) -> None:
    """Signal-path child exit 124/125/137 must report failure, not watchdog timeout (#2228)."""
    _wrap_python3_for_remove(tmp_path, f"    exit {stub_rc}")
    gate, private, root = _start_hanging_gate(
        tmp_path,
        CPP_GATE_TMP_REMOVE_WAIT_SECONDS="0",
        CPP_GATE_TMP_CLEANUP_TIMEOUT_SECONDS="5",
    )
    try:
        os.killpg(gate.pid, signal.SIGTERM)
        stdout, stderr = gate.communicate(timeout=30)
        assert f"FLOW_FINISH_GATE_TMP: retained {root} (cleanup failed with exit {stub_rc};" in stdout, (
            stdout + stderr
        )
        assert "cleanup timed out" not in stdout, stdout
        assert stderr.rstrip().splitlines()[-1] == "FLOW_FINISH_GATE_EXIT=128", stderr
    finally:
        if gate.poll() is None:
            os.killpg(gate.pid, signal.SIGKILL)
            gate.communicate(timeout=10)
        for entry in private.iterdir():
            shutil.rmtree(entry, ignore_errors=True)


def test_announced_exit_runs_cleanup_unbounded(tmp_path: Path) -> None:
    """Announced exits must run gate_tmp_end unbounded even with a 1s signal cleanup knob (#2228)."""
    _wrap_python3_for_remove(tmp_path, "    sleep 2")
    got, private = run_gate(
        tmp_path,
        CPP_GATE_TMP_REMOVE_WAIT_SECONDS="0",
        CPP_GATE_TMP_CLEANUP_TIMEOUT_SECONDS="1",
    )
    root = announced_root(got.stdout)
    assert got.returncode == 0, got.stdout + got.stderr
    assert f"FLOW_FINISH_GATE_TMP: removed {root}" in got.stdout, got.stdout
    assert "cleanup timed out" not in got.stdout, got.stdout
    assert got.stderr.splitlines()[-1] == "FLOW_FINISH_GATE_EXIT=0", got.stderr
    assert list(private.iterdir()) == []


def test_signal_cleanup_exceeding_old_20s_bound_completes_under_default_bound(tmp_path: Path) -> None:
    """Signal-path cleanup taking >20s must finish cleanly under the default 600s bound (#2228)."""
    _wrap_python3_for_remove(tmp_path, "    sleep 22")
    gate, private, root = _start_hanging_gate(tmp_path, CPP_GATE_TMP_REMOVE_WAIT_SECONDS="0")
    try:
        os.killpg(gate.pid, signal.SIGTERM)
        stdout, stderr = gate.communicate(timeout=60)
    finally:
        if gate.poll() is None:
            os.killpg(gate.pid, signal.SIGKILL)
            gate.communicate(timeout=10)
        if root.exists():
            shutil.rmtree(root, ignore_errors=True)
    assert gate.returncode == -signal.SIGTERM, stdout + stderr
    assert f"FLOW_FINISH_GATE_TMP: removed {root}" in stdout, stdout + stderr
    assert "cleanup timed out" not in stdout, stdout + stderr
    assert "FLOW_FINISH_GATE_EXIT=128" in stderr, stderr
    assert list(private.iterdir()) == []


@pytest.mark.parametrize("bad_timeout", ["0", "-1", "3601", "abc", "5.5"])
def test_invalid_cleanup_timeout_is_refused_before_work(tmp_path: Path, bad_timeout: str) -> None:
    """Invalid CPP_GATE_TMP_CLEANUP_TIMEOUT_SECONDS values fail fast before creating a root (#2228)."""
    got, private = run_gate(tmp_path, CPP_GATE_TMP_CLEANUP_TIMEOUT_SECONDS=bad_timeout)
    assert got.returncode == 1, got.stdout + got.stderr
    assert "CPP_GATE_TMP_CLEANUP_TIMEOUT_SECONDS must be an integer 1-3600 seconds" in got.stdout, got.stdout
    assert not (tmp_path / "make.tmpdir").exists()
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
        assert re.search(r"2 verified live root\(s\) for uid \d+ need", got.stdout), got.stdout
        assert f"FLOW_FINISH_GATE_TMP: removed {second_root}" in got.stdout
        assert (first_root / "pytest-of-test" / "pytest-0" / "blob").exists(), "the live gate's tree survived"
    finally:
        os.killpg(first.pid, signal.SIGTERM)
        first.communicate(timeout=60)
    assert list(private.iterdir()) == []


# --- counter-model review pass 2 ------------------------------------------------

def test_a_hostile_umask_still_leaves_a_verifiable_live_root(tmp_path: Path) -> None:
    """Under umask 0777 the marker would be created unreadable: a live root no
    sweep or floor could see. The gate sets its modes and verifies the marker."""
    gate, private, root = _start_hanging_gate(tmp_path, GATE_UMASK="0777")
    try:
        assert lib("probe", str(root)).stdout.strip() == "GATE_TMP_PROBE: held"
    finally:
        os.killpg(gate.pid, signal.SIGTERM)
        gate.communicate(timeout=60)


@pytest.mark.parametrize("mode", [0o777, 0o1777, 0o770, 0o1770, 0o775])
def test_a_parent_others_can_write_needs_the_sticky_bit(tmp_path: Path, mode: int) -> None:
    """Group write counts too (pass 3): a non-sticky 0770 parent lets a group
    member replace the new root. A 0775 directory, as a umask of 0002 makes,
    is refused by name."""
    sticky = bool(mode & 0o1000)
    parent = tmp_path / "shared"
    parent.mkdir()
    parent.chmod(mode)
    got, _ = run_gate(tmp_path, TMPDIR=str(parent))
    if sticky:
        assert "FLOW_FINISH_GATE_TMP: removed " in got.stdout, got.stdout
    else:
        assert got.returncode == 1
        assert "FLOW_FINISH_GATE: fail (tmp root: unsafe parent: " in got.stdout, got.stdout
        assert "writable by group or other users without the sticky bit" in got.stdout
        assert "umask of 0002" in got.stdout
        assert not (tmp_path / "make.tmpdir").exists()
    parent.chmod(0o700)


@pytest.mark.parametrize("wait,admitted", [("300", True), ("300.000", True), ("008", True),
                                           ("300.001", False), ("3000", False)])
def test_the_removal_wait_has_one_parser(tmp_path: Path, wait: str, admitted: bool) -> None:
    """A value the startup check admits must be accepted by removal after the
    suite has run, or the whole basetemp is left behind."""
    got, private = run_gate(tmp_path, CPP_GATE_TMP_REMOVE_WAIT_SECONDS=wait)
    if admitted:
        assert "FLOW_FINISH_GATE_TMP: removed " in got.stdout, got.stdout
        assert "syntax error" not in got.stderr and "value too great" not in got.stderr, got.stderr
    else:
        assert "CPP_GATE_TMP_REMOVE_WAIT_SECONDS must be 0-300 seconds" in got.stdout, got.stdout
    assert list(private.iterdir()) == []


def test_concurrent_sweeps_both_succeed(tmp_path: Path) -> None:
    """Two gates sweeping the same stale roots: the slower one must treat a
    root its peer already removed as done, not fail its own gate.

    A PROBE, not a demonstrated regression test: on the pre-fix code this
    interleaving did not occur in the 4 x 150 run it was tried on, so this
    green does not show the race is handled - the code path does
    (destroy_if_present), and this shows nothing double-counts."""
    for i in range(150):
        plant_root(tmp_path, f"cg{i:03d}")
    procs = [subprocess.Popen(["bash", str(LIB), "sweep", str(tmp_path)], stdout=subprocess.PIPE,
                              stderr=subprocess.PIPE, text=True) for _ in range(4)]
    results = [p.communicate(timeout=120) + (p.returncode,) for p in procs]
    removed = 0
    for out, err, rc in results:
        assert rc == 0 and "GATE_TMP_SWEEP: removed=" in out, (out, err)
        match = re.search(r"removed=(\d+)", out)
        assert match is not None
        removed += int(match.group(1))
    assert removed == 150
    assert not [p for p in tmp_path.iterdir() if NAME.fullmatch(p.name)]


def test_cdpath_does_not_change_the_resolved_parent(tmp_path: Path) -> None:
    got, _ = run_gate(tmp_path, TMPDIR="tmp", CDPATH=".")
    root = announced_root(got.stdout)
    assert root.parent == (tmp_path / "tmp").resolve(), got.stdout


@pytest.mark.parametrize("raw", ["\u00b2", "99999999999999999999", "-1", "2", ""])
def test_an_unusable_lock_hint_never_breaks_a_step(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, raw: str) -> None:
    from lib.cicd.steps import ShellStep, StepDef

    monkeypatch.setenv("CPP_GATE_TMP_LOCK_FD", raw)
    assert ShellStep(StepDef(id="ok", command="true")).execute({"project_root": str(tmp_path)}).exit_code == 0


def test_the_runner_keeps_its_uv_cache_outside_the_scratch_root(tmp_path: Path,
                                                               monkeypatch: pytest.MonkeyPatch) -> None:
    """The gate exports TMPDIR=<root>, removed at exit: a cache derived from it
    would be cold on every gate. The gate also exports the parent it started
    from, and the runner's default cache stays there."""
    from lib.cicd import runner

    root = tmp_path / "cgAbc"
    root.mkdir()
    monkeypatch.setenv("TMPDIR", str(root))
    monkeypatch.setattr(runner.tempfile, "tempdir", None)
    monkeypatch.setenv("CPP_GATE_TMP_PARENT", str(tmp_path))
    assert runner._default_uv_cache_dir().parent == tmp_path
    monkeypatch.delenv("CPP_GATE_TMP_PARENT")
    assert runner._default_uv_cache_dir().parent == root, "precondition: without it the cache follows TMPDIR"


# --- counter-model review pass 3 (route 2, not second-model reviewed) ----------

def test_a_setgid_parent_still_gives_an_exactly_private_root(tmp_path: Path) -> None:
    parent = tmp_path / "sgid"
    parent.mkdir()
    parent.chmod(0o2750)
    if not parent.stat().st_mode & stat.S_ISGID:
        pytest.skip("this filesystem does not keep setgid on directories")
    got, _ = run_gate(tmp_path, TMPDIR=str(parent))
    assert "FLOW_FINISH_GATE_TMP: removed " in got.stdout, got.stdout
    parent.chmod(0o700)


def test_the_runner_never_hands_on_an_unrelated_descriptor(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """The hint names a number; a reused number is some other file. Only the
    marker in TMPDIR, by device and inode, is passed (pass 3)."""
    from lib.cicd.steps import ShellStep, StepDef

    root = plant_root(tmp_path)
    other = tmp_path / "unrelated"
    other.write_text("x")
    fd = os.open(other, os.O_RDONLY)
    try:
        monkeypatch.setenv("TMPDIR", str(root))
        monkeypatch.setenv("CPP_GATE_TMP_LOCK_FD", str(fd))
        probe = f"{shutil.which('python3') or 'python3'} -c 'import os; os.fstat({fd})'"
        result = ShellStep(StepDef(id="probe", command=probe)).execute({"project_root": str(tmp_path)})
        assert result.exit_code != 0, "an unrelated descriptor was handed to the step"
    finally:
        os.close(fd)


@pytest.mark.parametrize(("project", "gib", "inodes", "expected", "unknown"), [
    ("claude-power-pack", "", "", (40, 6000000), False),
    ("consumer", "", "", (20, 1000000), False),
    ("missing", "", "", (20, 1000000), True),
    ("unreadable", "", "", (20, 1000000), True),
    ("ambiguous", "", "", (20, 1000000), True),
    ("claude-power-pack", "1", "1000", (1, 1000), False),
    ("consumer", "50", "7000000", (50, 7000000), False),
    ("claude-power-pack", "3", "", (3, 6000000), False),
    ("consumer", "", "2", (20, 2), False),
])
def test_target_budget(tmp_path: Path, project: str, gib: str, inodes: str,
                       expected: tuple[int, int], unknown: bool) -> None:
    target = tmp_path / ("claude-power-pack" if project == "consumer" else "arbitrary")
    target.mkdir()
    manifest = target / "pyproject.toml"
    if project == "unreadable":
        manifest.symlink_to(ROOT / "pyproject.toml")
    elif project == "ambiguous":
        manifest.write_text('[project]\nname="claude-power-pack"\nname="consumer"\n')
    elif project != "missing":
        manifest.write_text(f'[project]\nname="{project}"\n')
    env, parent = gate_env(target, CPP_GATE_TMP_BUDGET_GIB=gib, CPP_GATE_TMP_INODE_BUDGET=inodes)
    parent.chmod(0o700)
    peer = plant_root(parent, "cgOld", budget=20, inodes=1000000)
    if project == "missing":
        (peer / ".cpp-gate").write_text(f"{FORMAT} uid={os.geteuid()} pid=1 start=1\n")
    if project == "consumer":
        env["CI"] = "true"
    holder = Holder(peer)
    try:
        # Read the marker even when the real host lacks room for two suites.
        assert not lock_is_free(peer)
        got = subprocess.run(["bash", "-c", 'source "$1"; gate_tmp_begin; cat "$GATE_TMP_ROOT/.cpp-gate"',
                              "bash", str(LIB)], cwd=target, env=env, capture_output=True, text=True, timeout=30)
        assert got.returncode == 0, got.stderr
        assert ("unknown target identity, using non-CPP defaults" in got.stdout) == unknown, got.stdout
        size, count = expected
        assert f"budget_gib={size} inodes={count}\n" in got.stdout
        need = f"2 verified live root(s) for uid {os.geteuid()} need {size + 20}.0 GiB / {count + 1000000} inodes"
        assert need in got.stdout
    finally:
        holder.release()


@pytest.mark.parametrize(("extra_bytes", "limit"), [(0, 5), (512, 5), (0, 4), (512, 4), (None, 1)])
def test_cleanup_inventory(tmp_path: Path, extra_bytes: int | None, limit: int) -> None:
    root = plant_root(tmp_path, inodes=limit)
    blob = root / "pytest-of-someone" / "blob"
    (root / "alias").hardlink_to(blob)
    outside = tmp_path / "outside"
    outside.mkdir()
    (outside / "survivor").write_text("outside")
    (root / "link").symlink_to(outside)
    assert blob.stat().st_nlink == 2 and (root / "link").is_symlink()
    # Set allocated blocks exactly at the GiB threshold without filling the host.
    other = sum(p.lstat().st_blocks * 512 for p in (root, root / ".cpp-gate", blob.parent, root / "link"))
    blocks = (1024**3 + (extra_bytes or 0) - other) // 512
    measurement = f"""
import os, types
original = os.lstat
def measured(path, *args, **kwargs):
    st = original(path, *args, **kwargs)
    if st.st_ino == {blob.stat().st_ino}:
        if {extra_bytes is None}:
            raise PermissionError(path)
        return types.SimpleNamespace(st_mode=st.st_mode, st_dev=st.st_dev, st_ino=st.st_ino,
                                     st_nlink=st.st_nlink, st_blocks={blocks})
    return st
os.lstat = measured
"""
    # Supply the fake lstat directly to the test process. Isolated Python ignores PYTHONPATH.
    command = 'source "$1"; _GATE_TMP_PY="$2$_GATE_TMP_PY"; _gate_tmp_py remove "$3" 0'
    got = subprocess.run(["bash", "-c", command, "bash", str(LIB), measurement, str(root)],
                         capture_output=True, text=True, timeout=30)
    assert got.returncode == 0 and not root.exists() and (outside / "survivor").exists(), got
    warnings = [line for line in got.stdout.splitlines() if line.startswith("FLOW_FINISH_GATE_TMP_OVERRUN")]
    if extra_bytes is None:
        assert not warnings and f"FLOW_FINISH_GATE_TMP_USAGE: unknown root={root}" in got.stdout
        return
    total = 1024**3 + extra_bytes
    assert f"({total} bytes)" in got.stdout, got.stdout
    prefix = f"FLOW_FINISH_GATE_TMP_OVERRUN: root={root} resource="
    expected = []
    if extra_bytes:
        expected.append(f"{prefix}bytes observed={total} budget={1024**3}")
    if limit < 5:
        expected.append(f"{prefix}inodes observed=5 budget={limit}")
    assert warnings == expected


@pytest.mark.parametrize("keep", ["0", "1"])
@pytest.mark.parametrize("mode", ["ok", "fail"])
def test_overrun_preserves_gate_result(tmp_path: Path, keep: str, mode: str) -> None:
    normal, _ = run_gate(tmp_path, STUB_MODE=mode)
    got, _ = run_gate(tmp_path, STUB_MODE=mode, KEEP_BASETEMP=keep, CPP_GATE_TMP_INODE_BUDGET="1")
    root = announced_root(got.stdout)
    assert root.exists() == (keep == "1")
    assert got.stdout.count("FLOW_FINISH_GATE_TMP_OVERRUN:") == 1, got.stdout
    assert f"root={root} resource=inodes observed=" in got.stdout and " budget=1\n" in got.stdout
    assert got.returncode == normal.returncode
    assert got.stderr.splitlines()[-1] == normal.stderr.splitlines()[-1]
    assert [s for s in got.stdout.splitlines() if s.startswith("FLOW_FINISH_GATE:")] == [
        s for s in normal.stdout.splitlines() if s.startswith("FLOW_FINISH_GATE:")]


def test_gate_parent_under_group_writable_umask() -> None:
    """Exercise both the private default and deliberate unsafe overrides (#2191)."""
    result = subprocess.run(
        [sys.executable, "-m", "pytest", "-q",
         f"{__file__}::test_a_gate_removes_its_root_whatever_the_verdict",
         f"{__file__}::test_a_parent_others_can_write_needs_the_sticky_bit"],
        cwd=ROOT, umask=0o002, capture_output=True, text=True,
        env={**os.environ, "PYTEST_ADDOPTS": ""},
    )
    assert result.returncode == 0, result.stdout + result.stderr


def test_gate_python_isolates_imports_but_keeps_budget_defaults(tmp_path: Path) -> None:
    """The embedded interpreter must ignore caller import paths throughout startup."""
    caller = tmp_path / "caller"
    caller.mkdir()
    (caller / "sitecustomize.py").write_text('"""Caller-only startup marker."""\n')
    env, _ = gate_env(tmp_path, PYTHONPATH=str(caller))
    # Inspect interpreter state inside the real helper, before its first operation.
    script = """
source "$1"
GATE_TMP_DEFAULT_GIB=7
GATE_TMP_DEFAULT_INODES=321
_GATE_TMP_PY='
import os, sys
if getattr(sys.modules.get("sitecustomize"), "__doc__", None) == "Caller-only startup marker.":
    sys.exit("caller startup marker was loaded")
if os.environ["PYTHONPATH"] in sys.path or not sys.flags.isolated:
    sys.exit("caller import path was not isolated")
if (os.environ["GATE_TMP_DEFAULT_GIB"], os.environ["GATE_TMP_DEFAULT_INODES"]) != ("7", "321"):
    sys.exit("missing gate defaults")
'"$_GATE_TMP_PY"
trap gate_tmp_end EXIT
gate_tmp_begin
"""
    got = subprocess.run(["bash", "-c", script, "bash", str(LIB)], cwd=tmp_path,
                         env=env, capture_output=True, text=True, timeout=30)
    assert got.returncode == 0, got.stdout + got.stderr
    assert "FLOW_FINISH_GATE_TMP: removed " in got.stdout


def test_kept_unverified_root_reports_unknown_usage_once(tmp_path: Path) -> None:
    root = plant_root(tmp_path)
    (root / ".cpp-gate").unlink()
    command = 'source "$1"; GATE_TMP_ROOT="$2"; KEEP_BASETEMP=1 gate_tmp_end'
    got = subprocess.run(["bash", "-c", command, "bash", str(LIB), str(root)],
                         capture_output=True, text=True, timeout=30)
    assert got.returncode == 0 and root.exists()
    usage, retained = got.stdout.splitlines()
    assert usage == f"FLOW_FINISH_GATE_TMP_USAGE: unknown root={root}"
    assert retained.startswith(f"FLOW_FINISH_GATE_TMP: retained {root} (KEEP_BASETEMP=1:")
