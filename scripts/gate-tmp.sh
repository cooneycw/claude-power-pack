#!/usr/bin/env bash
# gate-tmp.sh - the finish gate's own scratch root: created, floored, removed (issue #2048).
#
#: NEGATIVE-CONTROL: controls/gate-tmp
#
# Sourced by flow-finish-gate.sh (the Codex bundler follows the literal `.` line,
# as for gate-lib.sh). Executed directly it runs one library verb, which is how
# the tests and controls/gate-tmp drive it:
#
#   bash gate-tmp.sh sweep  <parent>                 GATE_TMP_SWEEP: removed=N kept=M
#   bash gate-tmp.sh floor  <root> <GiB> <inodes>    GATE_TMP_FLOOR: ok|refused ...
#   bash gate-tmp.sh remove <root> <wait-seconds>    GATE_TMP_REMOVE: removed|retained ...
#   bash gate-tmp.sh probe  <root>                   GATE_TMP_PROBE: free|held|unverified
#
# WHY (measured). A full `make verify` leaves its pytest basetemp behind: 10-12 GB
# typical, 18-19 GB on 2026-12-12. Three concurrent gates plus retries filled the
# host's root filesystem (which also holds a production database) to 100%.
#
# THE DESIGN, in the terms Kyle #2751 uses for the same problem:
# - SUPERVISOR ROOT: `<parent>/cgXXX`, mode 0700, parent = the caller's TMPDIR or
#   /tmp. The name is deliberately short: the longest AF_UNIX path the suite
#   builds was 95 bytes under /tmp and is 99 under this root (limit 108); see
#   docs/measurements/gate-tmp/2026-12-12.md before lengthening it.
# - OWNERSHIP MARKER: `<root>/.cpp-gate`, one line naming the format and our uid.
#   Read only through O_NOFOLLOW.
# - LIFETIME LOCK: flock(2) on the marker's open file description, taken by the
#   gate and INHERITED by every child it starts. A child that outlives the gate
#   keeps the lock, so neither this gate's exit nor a later sweep deletes a tree
#   something is still writing.
# - CHILD TEMP ROOT: the root itself is exported as TMPDIR. pytest's default
#   basetemp, its xdist workers, mktemp calls and NESTED child pytests all land
#   inside it, isolated from the shared /tmp/pytest-of-<user>. No explicit
#   --basetemp is passed, so pytest's startup wipe of one cannot reach the marker.
#
# What this does NOT do (named, accepted limitations):
# - R3: a gate killed with SIGKILL while a child survives leaves its root until
#   the child exits and a LATER gate's sweep finds the lock free (#1964).
# - R4: the floor counts only CPP gates under the same parent on this host. Kyle
#   gates and every other disk user are seen only through the free-space read.
# - No python3: the gate runs unmanaged and says so (no root, floor or sweep).

_GATE_TMP_PY='
import errno, fcntl, os, re, shutil, stat, sys, time

FORMAT = "cpp-gate-tmp/1"
NAME = re.compile(r"^cg[A-Za-z0-9]{3}$")
MARKER = ".cpp-gate"
UID = os.geteuid()
DEFAULT_GIB = int(os.environ.get("GATE_TMP_DEFAULT_GIB", "20"))
DEFAULT_INODES = int(os.environ.get("GATE_TMP_DEFAULT_INODES", "1000000"))

def marker_fd(root, want_head=False):
    """Open the marker of a verified root, or return None. Never follows a link."""
    try:
        st = os.lstat(root)
    except OSError:
        return None
    if not stat.S_ISDIR(st.st_mode) or st.st_uid != UID or stat.S_IMODE(st.st_mode) != 0o700:
        return None
    try:
        fd = os.open(os.path.join(root, MARKER), os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
    except OSError:
        return None
    try:
        mst = os.fstat(fd)
        head = os.read(fd, 256).decode("ascii", "replace")
    except OSError:
        os.close(fd)
        return None
    if not stat.S_ISREG(mst.st_mode) or mst.st_uid != UID or not head.startswith(f"{FORMAT} uid={UID} "):
        os.close(fd)
        return None
    return (fd, head) if want_head else fd

def try_lock(fd):
    try:
        fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        return True
    except OSError as e:
        if e.errno in (errno.EWOULDBLOCK, errno.EAGAIN, errno.EACCES):
            return False
        raise

def allocated(root):
    total = 0
    for dirpath, dirnames, filenames in os.walk(root, followlinks=False):
        for name in dirnames + filenames:
            try:
                total += os.lstat(os.path.join(dirpath, name)).st_blocks * 512
            except OSError:
                pass
    return total

def destroy(root):
    """Remove a verified root. Write-protected directories inside it are made
    writable first; only real directories found by a no-follow walk are touched,
    so nothing outside the root changes mode."""
    for dirpath, dirnames, _ in os.walk(root, followlinks=False):
        for name in dirnames:
            path = os.path.join(dirpath, name)
            try:
                st = os.lstat(path)
                if stat.S_ISDIR(st.st_mode) and (st.st_mode & 0o700) != 0o700:
                    os.chmod(path, stat.S_IMODE(st.st_mode) | 0o700, follow_symlinks=False)
            except (OSError, NotImplementedError):
                pass
    shutil.rmtree(root)

def roots(parent):
    try:
        names = os.listdir(parent)
    except OSError:
        return []
    return [os.path.join(parent, n) for n in sorted(names) if NAME.match(n)]

def cmd_sweep(parent):
    removed = kept = 0
    freed = 0
    for root in roots(parent):
        fd = marker_fd(root)
        if fd is None:
            kept += 1
            continue
        try:
            if not try_lock(fd):
                kept += 1
                continue
            size = allocated(root)
            destroy(root)
            removed += 1
            freed += size
            print(f"GATE_TMP_SWEPT: {root} ({size} bytes)")
        finally:
            os.close(fd)
    print(f"GATE_TMP_SWEEP: removed={removed} kept={kept} freed={freed}")
    return 0

def cmd_probe(root):
    fd = marker_fd(root)
    if fd is None:
        print("GATE_TMP_PROBE: unverified")
        return 2
    try:
        print("GATE_TMP_PROBE: " + ("free" if try_lock(fd) else "held"))
    finally:
        os.close(fd)
    return 0

BUDGET = re.compile(r" budget_gib=([0-9]{1,12}) inodes=([0-9]{1,12})( |$)")

def cmd_floor(root, budget_gib, inode_budget):
    """Admit this gate only if the free space covers EVERY live gate budget.
    Each gate records its own budget in its marker, so a fixture gate run by
    the test suite with a small budget is charged that, not the default. A live
    marker with no readable budget is charged the default."""
    parent = os.path.dirname(root.rstrip("/")) or "/"
    live = 1
    need_gib, need_inodes = budget_gib, inode_budget
    me = os.path.realpath(root)
    for other in roots(parent):
        if os.path.realpath(other) == me:
            continue
        got = marker_fd(other, want_head=True)
        if got is None:
            continue
        fd, head = got
        try:
            if try_lock(fd):
                continue
        finally:
            os.close(fd)
        live += 1
        m = BUDGET.search(head)
        need_gib += int(m.group(1)) if m else DEFAULT_GIB
        need_inodes += int(m.group(2)) if m else DEFAULT_INODES
    sv = os.statvfs(root)
    free_bytes = sv.f_bavail * sv.f_frsize
    free_inodes = sv.f_favail
    need_bytes = need_gib * 1024 ** 3
    gib = lambda b: f"{b / 1024 ** 3:.1f} GiB"
    detail = (f"{parent} has {gib(free_bytes)} / {free_inodes} inodes free; "
              f"{live} live gate(s) need {gib(need_bytes)} / {need_inodes} inodes")
    if free_bytes < need_bytes or free_inodes < need_inodes:
        print(f"GATE_TMP_FLOOR: refused ({detail})")
        return 1
    print(f"GATE_TMP_FLOOR: ok ({detail})")
    return 0

def cmd_remove(root, wait):
    fd = marker_fd(root)
    if fd is None:
        print(f"GATE_TMP_REMOVE: retained {root} (not a verified gate root)")
        return 1
    try:
        deadline = time.monotonic() + wait
        while not try_lock(fd):
            if time.monotonic() >= deadline:
                print(f"GATE_TMP_REMOVE: retained {root} (a child still holds the lifetime lock; a later gate sweeps it)")
                return 1
            time.sleep(0.2)
        size = allocated(root)
        destroy(root)
    finally:
        os.close(fd)
    print(f"GATE_TMP_REMOVE: removed {root} ({size} bytes)")
    return 0

def positive(text, what):
    if not re.fullmatch(r"[1-9][0-9]{0,11}", text or ""):
        print(f"GATE_TMP_FLOOR: refused ({what} must be a positive whole number, got {text!r})")
        sys.exit(1)
    return int(text)

verb, args = sys.argv[1], sys.argv[2:]
if verb == "sweep":
    sys.exit(cmd_sweep(args[0]))
if verb == "probe":
    sys.exit(cmd_probe(args[0]))
if verb == "floor":
    sys.exit(cmd_floor(args[0], positive(args[1], "CPP_GATE_TMP_BUDGET_GIB"), positive(args[2], "CPP_GATE_TMP_INODE_BUDGET")))
if verb == "remove":
    sys.exit(cmd_remove(args[0], float(args[1])))
if verb == "lock":
    fd = int(args[0])
    sys.exit(0 if try_lock(fd) else 1)
sys.exit(2)
'

GATE_TMP_FORMAT="cpp-gate-tmp/1"
GATE_TMP_REFUSAL=""
GATE_TMP_ROOT=""
GATE_TMP_FD=""
GATE_TMP_DEFAULT_GIB=20
GATE_TMP_DEFAULT_INODES=1000000

_gate_tmp_py() {
    GATE_TMP_DEFAULT_GIB="$GATE_TMP_DEFAULT_GIB" GATE_TMP_DEFAULT_INODES="$GATE_TMP_DEFAULT_INODES" \
        python3 -c "$_GATE_TMP_PY" "$@"
}

# gate_tmp_begin: sweep stale roots, create ours, take the lock, check the floor,
# export TMPDIR. Prints FLOW_FINISH_GATE_TMP lines. Returns 0 when the gate may
# start, 1 with GATE_TMP_REFUSAL set when it must not.
gate_tmp_begin() {
    GATE_TMP_REFUSAL=""
    if ! command -v python3 >/dev/null 2>&1; then
        echo "FLOW_FINISH_GATE_TMP: unmanaged (python3 unavailable: no private root, no free-space floor, no sweep)"
        return 0
    fi
    local parent="${TMPDIR:-/tmp}"
    parent="${parent%/}"
    [[ -n "$parent" ]] || parent="/"
    if [[ ! -d "$parent" ]]; then
        GATE_TMP_REFUSAL="tmp root: parent $parent is not a directory"
        return 1
    fi
    local sweep
    sweep="$(_gate_tmp_py sweep "$parent" 2>&1)"
    [[ -z "$sweep" ]] || printf '%s\n' "$sweep" | sed 's/^GATE_TMP_/FLOW_FINISH_GATE_TMP_/'
    local root
    if ! root="$(mktemp -d "$parent/cgXXX" 2>/dev/null)"; then
        GATE_TMP_REFUSAL="tmp root: could not create a private directory under $parent"
        return 1
    fi
    chmod 0700 "$root"
    GATE_TMP_ROOT="$root"
    # Lock BEFORE the marker says what this is: until the line is written a sweep
    # reads the root as unverified and keeps it, and once it is written the lock
    # is already held. There is no instant at which a sweep could take it.
    exec {GATE_TMP_FD}>>"$root/.cpp-gate"
    if ! _gate_tmp_py lock "$GATE_TMP_FD"; then
        GATE_TMP_REFUSAL="tmp root: could not take the lifetime lock on $root"
        return 1
    fi
    local budget="${CPP_GATE_TMP_BUDGET_GIB:-$GATE_TMP_DEFAULT_GIB}" inodes="${CPP_GATE_TMP_INODE_BUDGET:-$GATE_TMP_DEFAULT_INODES}"
    printf '%s uid=%s pid=%s start=%s budget_gib=%s inodes=%s\n' "$GATE_TMP_FORMAT" "$(id -u)" "$$" "$(date +%s)" "$budget" "$inodes" >&"$GATE_TMP_FD"
    echo "FLOW_FINISH_GATE_TMP: $root"
    local floor
    floor="$(_gate_tmp_py floor "$root" "$budget" "$inodes" 2>&1)"
    local floor_rc=$?
    printf '%s\n' "$floor" | sed 's/^GATE_TMP_/FLOW_FINISH_GATE_TMP_/'
    if [[ "$floor_rc" -ne 0 ]]; then
        GATE_TMP_REFUSAL="tmp floor: ${floor#*\(}"
        GATE_TMP_REFUSAL="${GATE_TMP_REFUSAL%)}"
        [[ "$floor" == GATE_TMP_FLOOR:* ]] || GATE_TMP_REFUSAL="tmp floor: could not be read ($floor)"
        return 1
    fi
    export TMPDIR="$root"
    return 0
}

# gate_tmp_refusal: why gate_tmp_begin said no, for the gate's verdict line.
gate_tmp_refusal() { printf '%s' "${GATE_TMP_REFUSAL:-tmp root: refused for an unrecorded reason}"; }

# gate_tmp_end: remove this gate's root unless KEEP_BASETEMP=1. Safe to call
# when no root was created, and twice.
gate_tmp_end() {
    [[ -n "$GATE_TMP_ROOT" ]] || return 0
    local root="$GATE_TMP_ROOT"
    GATE_TMP_ROOT=""
    if [[ "${KEEP_BASETEMP:-}" == "1" ]]; then
        echo "FLOW_FINISH_GATE_TMP: retained $root (KEEP_BASETEMP=1; delete it yourself: chmod -R u+w then rm -rf)"
        return 0
    fi
    if [[ -n "$GATE_TMP_FD" ]]; then
        exec {GATE_TMP_FD}>&-
        GATE_TMP_FD=""
    fi
    _gate_tmp_py remove "$root" "${CPP_GATE_TMP_REMOVE_WAIT_SECONDS:-5}" 2>&1 | sed 's/^GATE_TMP_REMOVE/FLOW_FINISH_GATE_TMP/'
}

if [[ "${BASH_SOURCE[0]}" == "$0" ]]; then
    case "${1:-}" in
        sweep|probe|floor|remove) _gate_tmp_py "$@"; exit $? ;;
        *) echo "usage: gate-tmp.sh sweep <parent> | probe <root> | floor <root> <GiB> <inodes> | remove <root> <wait-seconds>" >&2; exit 2 ;;
    esac
fi
