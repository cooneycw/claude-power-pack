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

case = json.loads((Path(sys.argv[1]) / "case.json").read_text())
gate = sys.argv[2]
HUGE = str(10 ** 11)
FORMAT = "cpp-gate-tmp/1"


def plant(parent: Path, name: str, budget: str = "1", inodes: str = "1") -> Path:
    root = parent / name
    root.mkdir()
    root.chmod(0o700)
    (root / ".cpp-gate").write_text(
        f"{FORMAT} uid={os.geteuid()} pid=1 start=1 budget_gib={budget} inodes={inodes}\n")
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
    parent.mkdir(mode=0o700)
    try:
        if case["verb"] == "floor":
            mixed = case.get("neighbour") == "live-cpp"
            if mixed:
                # 50 GiB admits two legacy budgets but falls short of 20 + 40.
                # Stage the capacity fixture in the test copy. The isolated interpreter
                # ignores PYTHONPATH. The shell-only blind anchor has no embedded program.
                program = Path(gate).read_text()
                start = "_GATE_TMP_PY='"
                capacity = ("\nimport os, types\nos.statvfs = lambda path: types.SimpleNamespace("
                            "f_bavail=50, f_frsize=1073741824, f_favail=10000000)\n")
                fixture = Path(tmp) / "gate-tmp.sh"
                fixture.write_text(program.replace(start, start + capacity, 1))
                gate = str(fixture)
                (Path(tmp) / "pyproject.toml").write_text('[project]\nname = "claude-power-pack"\n')
                if "gate_tmp_begin()" in program:
                    # Let the real CPP gate choose and publish its reservation.
                    # Its shell exits, then hold() reacquires that same marker.
                    env = dict(os.environ, TMPDIR=str(parent))
                    for key in ("CPP_GATE_TMP_BUDGET_GIB", "CPP_GATE_TMP_INODE_BUDGET"):
                        env.pop(key, None)
                    started = subprocess.run(["bash", "-c", 'source "$1" && gate_tmp_begin', "bash", gate],
                                             cwd=tmp, env=env, capture_output=True, text=True, timeout=60)
                    roots = list(parent.glob("cg???"))
                    if started.returncode or len(roots) != 1:
                        verdict("ERROR", "CPP peer setup failed\n" + started.stdout + started.stderr)
                        sys.exit(EXIT[outcome])
                    neighbour = roots[0]
                else:
                    # The constructed shell-only anchor implements just the direct verbs.
                    neighbour = plant(parent, "cgCpp")
            mine = plant(parent, "cgMin")
            if mixed:
                first = run("floor", str(mine), case["budget"], case["inodes"])
                if first.returncode != 0 or "GATE_TMP_FLOOR: ok" not in first.stdout:
                    verdict("ERROR", "baseline admission failed\n" + first.stdout)
                    sys.exit(EXIT[outcome])
                holder = hold(neighbour)
            elif case.get("neighbour") == "live-huge":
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
                if mixed and ("50.0 GiB / 10000000 inodes free" not in got.stdout
                              or "need 60.0 GiB / 7000000 inodes" not in got.stdout):
                    verdict("ERROR", got.stdout)
                else:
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
            elif kind == "unreadable-parent":
                # A parent that cannot be LISTED. Not chmod 0300, which root
                # (CI) lists anyway: a regular file fails listing for every
                # user, through the same scan path (ENOTDIR).
                entry = Path(tmp) / "unlistable"
                entry.write_text("not a directory\n")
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
            got = run("sweep", str(entry if kind == "unreadable-parent" else parent))
            gone = not os.path.lexists(entry)
            if kind == "unreadable-parent":
                # The sweep must say it could not look: an empty scan
                # reported as "removed=0 kept=0" is the defect.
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
