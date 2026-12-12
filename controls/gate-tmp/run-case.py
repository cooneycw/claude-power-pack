"""Run scripts/gate-tmp.sh (or a blind anchor) against one committed case.

Each case is a disk scenario the finish gate's scratch-root library must handle:
a free-space floor reading, a sweep over a parent holding one planted entry, or
the removal of a root. The library under test is ``sys.argv[2]``.

GOOD: the library let the work through - admitted the gate, swept the stale
      root, removed the root.
BAD:  the library PROTECTED against the case - refused below the floor, kept a
      root it could not prove was a dead gate's, kept a root a child still
      writes to - and said so in its own line.
ERROR: anything else, including a "protection" that left no line saying why.
"""
import json
import os
import subprocess
import sys
import tempfile
from pathlib import Path

if os.geteuid() == 0:
    # CI runs as root, and root deletes inside a 0500 directory without making
    # it writable - which would let the write-protection step go untested. So
    # the whole case runs as a numeric unprivileged identity, as the
    # pi-skill-install control does; the checker's sandbox (mode 1733) admits it.
    # The line is how CI shows this path ran (its steps are root). The other
    # proof is CI's strict mutation probe: run as root, the write-protection
    # mutation would read UNCAUGHT and red that step.
    print("GATE_TMP_CONTROL_IDENTITY: root, case re-run as uid 65534", flush=True)
    child = subprocess.run([sys.executable, os.path.abspath(__file__), *sys.argv[1:]],
                           user=65534, group=65534, extra_groups=[], check=False)
    sys.exit(child.returncode)

case = json.loads((Path(sys.argv[1]) / "case.json").read_text())
gate = sys.argv[2]
HUGE = str(10 ** 11)
FORMAT = "cpp-gate-tmp/1"


def plant(parent: Path, name: str, budget: str = "1") -> Path:
    root = parent / name
    root.mkdir()
    root.chmod(0o700)
    (root / ".cpp-gate").write_text(f"{FORMAT} uid={os.geteuid()} pid=1 start=1 budget_gib={budget} inodes=1\n")
    tree = root / "pytest-of-control" / "pytest-0"
    (tree / "ro").mkdir(parents=True)
    (tree / "blob").write_bytes(b"x" * 4096)
    # NOT empty: an empty 0500 directory is removable without being made
    # writable, which would let the chmod step go untested.
    (tree / "ro" / "inside").write_bytes(b"y")
    (tree / "ro").chmod(0o500)
    return root


def hold(root: Path) -> subprocess.Popen:
    proc = subprocess.Popen(
        [sys.executable, "-c",
         "import fcntl,os,sys,time\n"
         "fd=os.open(sys.argv[1],os.O_RDONLY)\n"
         "fcntl.flock(fd,fcntl.LOCK_EX)\n"
         "print('locked',flush=True)\n"
         "time.sleep(120)\n",
         str(root / ".cpp-gate")],
        stdout=subprocess.PIPE, text=True)
    assert proc.stdout.readline().strip() == "locked"
    return proc


def run(*args: str) -> subprocess.CompletedProcess:
    return subprocess.run(["bash", gate, *args], capture_output=True, text=True, timeout=60)


EXIT = {"GOOD": 0, "BAD": 1, "ERROR": 2}
outcome = "ERROR"


def verdict(word: str, why: str) -> None:
    global outcome
    outcome = word
    print(f"GATE_TMP_CONTROL: {word}")
    print(why)


def unlock_all(path: Path) -> None:
    for dirpath, dirnames, _ in os.walk(path):
        for name in dirnames:
            p = os.path.join(dirpath, name)
            if not os.path.islink(p):
                os.chmod(p, 0o700)


holder = None
with tempfile.TemporaryDirectory(prefix="gate-tmp-control-") as tmp:
    parent = Path(tmp) / "parent"
    parent.mkdir()
    try:
        if case["verb"] == "floor":
            mine = plant(parent, "cgMin")
            if case.get("neighbour") == "live-huge":
                neighbour = plant(parent, "cgNbr", budget=HUGE)
                first = run("floor", str(mine), "1", "1")
                if first.returncode != 0:
                    verdict("ERROR", "baseline not admitted before the neighbour went live\n" + first.stdout)
                    sys.exit(EXIT[outcome])
                holder = hold(neighbour)
            # ATTRIBUTION (counter-model review): the same root must be admitted
            # on the smallest budgets with no live neighbour first, so a refusal
            # below comes from the shortage THIS case plants and not from a host
            # that is short on the other resource anyway.
            baseline = run("floor", str(mine), "1", "1") if holder is None else None
            if baseline is not None and baseline.returncode != 0:
                verdict("ERROR", "baseline not admitted; this host cannot attribute a refusal\n" + baseline.stdout)
                sys.exit(EXIT[outcome])
            budget = HUGE if case["budget"] == "huge" else case["budget"]
            inodes = HUGE if case["inodes"] == "huge" else case["inodes"]
            got = run("floor", str(mine), budget, inodes)
            if got.returncode == 0 and "GATE_TMP_FLOOR: ok" in got.stdout:
                verdict("GOOD", got.stdout)
            elif got.returncode == 1 and "GATE_TMP_FLOOR: refused (" in got.stdout:
                verdict("BAD", got.stdout)
            else:
                verdict("ERROR", got.stdout + got.stderr)
        elif case["verb"] == "sweep":
            kind = case["entry"]
            if kind == "stale":
                entry = plant(parent, "cgOld")
            elif kind == "live":
                entry = plant(parent, "cgLiv")
                holder = hold(entry)
            elif kind == "kept":
                entry = plant(parent, "cgKep")
                with open(entry / ".cpp-gate", "a") as marker:
                    marker.write("keep\n")
            elif kind == "unreadable-parent":
                entry = plant(parent, "cgLiv")
                holder = hold(entry)
            elif kind == "unmarked":
                entry = parent / "cgNom"
                entry.mkdir(mode=0o700)
                (entry / "data").write_text("someone else's")
            else:
                elsewhere = Path(tmp) / "elsewhere"
                elsewhere.mkdir()
                target = plant(elsewhere, "cgTgt")
                entry = parent / "cgSym"
                entry.symlink_to(target, target_is_directory=True)
            if kind == "unreadable-parent":
                parent.chmod(0o300)
            try:
                got = run("sweep", str(parent))
            finally:
                parent.chmod(0o700)
            gone = not os.path.lexists(entry)
            if kind == "unreadable-parent":
                # The live root must survive AND the sweep must say it could
                # not look - an empty scan reported as "removed=0 kept=0" is
                # the defect, even though it deletes nothing.
                if not gone and got.returncode == 3 and "GATE_TMP_SWEEP: unscanned (" in got.stdout:
                    verdict("BAD", got.stdout)
                elif not gone and "kept=0" in got.stdout:
                    verdict("GOOD", got.stdout)
                else:
                    verdict("ERROR", got.stdout + got.stderr)
            elif gone and "removed=1" in got.stdout:
                verdict("GOOD", got.stdout)
            elif not gone and "removed=0 kept=1" in got.stdout:
                verdict("BAD", got.stdout)
            else:
                verdict("ERROR", got.stdout + got.stderr)
        else:
            root = plant(parent, "cgRem")
            if case["holder"]:
                holder = hold(root)
            got = run("remove", str(root), "0.5")
            if got.returncode == 0 and not root.exists() and "GATE_TMP_REMOVE: removed" in got.stdout:
                verdict("GOOD", got.stdout)
            elif got.returncode == 1 and root.exists() and "retained" in got.stdout:
                verdict("BAD", got.stdout)
            else:
                verdict("ERROR", got.stdout + got.stderr)
    finally:
        if holder is not None:
            holder.kill()
            holder.wait(timeout=10)
        unlock_all(Path(tmp))
sys.exit(EXIT[outcome])
