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
WAIT = re.compile(r"(300(\.0{1,3})?|[0-2]?[0-9]{1,2}(\.[0-9]{1,3})?)")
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

def identity():
    # The gate runs in the target checkout. Its helper may live elsewhere.
    try:
        import tomllib
        fd = os.open("pyproject.toml", os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
        with os.fdopen(fd, "rb") as project:
            if not stat.S_ISREG(os.fstat(fd).st_mode):
                return "unknown"
            name = tomllib.load(project)["project"]["name"]
    except (ImportError, OSError, ValueError, KeyError, TypeError, RecursionError):
        return "unknown"
    if not isinstance(name, str) or not name.strip():
        return "unknown"
    return "cpp" if name == "claude-power-pack" else "other"

def allocated(root):
    """Count the root and its entries once per device/inode, including links."""
    seen = set()
    total = count = 0
    pending = [root]
    try:
        while pending:
            path = pending.pop()
            st = os.lstat(path)
            # Only multiply linked files can recur in a normal directory tree.
            # Track directories as well to avoid revisiting a bind mount.
            if stat.S_ISDIR(st.st_mode) or st.st_nlink > 1:
                key = (st.st_dev, st.st_ino)
                if key in seen:
                    continue
                seen.add(key)
            count += 1
            total += st.st_blocks * 512
            if stat.S_ISDIR(st.st_mode):
                with os.scandir(path) as entries:
                    pending.extend(entry.path for entry in entries)
    except OSError:
        return None
    return total, count

def report_usage(root, head):
    usage = allocated(root)
    if usage is None:
        print(f"FLOW_FINISH_GATE_TMP_USAGE: unknown root={root} (incomplete walk)")
        return "unknown"
    size, count = usage
    match = BUDGET.search(head)
    if match:
        for resource, observed, budget in (
            ("bytes", size, int(match[1]) * 1024 ** 3),
            ("inodes", count, int(match[2])),
        ):
            if observed > budget:
                print(f"FLOW_FINISH_GATE_TMP_OVERRUN: root={root} resource={resource} observed={observed} budget={budget}")
    return size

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

class ScanError(Exception):
    """The parent could not be listed: an empty answer would read as no gates."""

def roots(parent):
    try:
        names = os.listdir(parent)
    except OSError as e:
        raise ScanError(f"{parent}: {e.strerror or e}") from e
    return [os.path.join(parent, n) for n in sorted(names) if NAME.match(n)]

def destroy_if_present(root):
    """A peer (another gate sweeping, or the owner exiting) may have removed the
    root between our verification and our lock: that is cleanup done, not an
    error that should stop this gate."""
    try:
        destroy(root)
        return True
    except FileNotFoundError:
        return False

def cmd_sweep(parent):
    removed = kept = 0
    freed = 0
    try:
        found = roots(parent)
    except ScanError as e:
        print(f"GATE_TMP_SWEEP: unscanned ({e})")
        return 3
    for root in found:
        got = marker_fd(root, want_head=True)
        if got is None:
            kept += 1
            continue
        fd, _ = got
        try:
            if not try_lock(fd):
                kept += 1
                continue
            usage = allocated(root)
            size = usage[0] if usage else "unknown"
            if destroy_if_present(root):
                removed += 1
                freed = freed + size if usage and freed != "unknown" else "unknown"
                print(f"GATE_TMP_SWEPT: {root} ({size} bytes)")
        finally:
            os.close(fd)
    print(f"GATE_TMP_SWEEP: removed={removed} kept={kept} freed={freed} examined={len(found)}")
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
    try:
        others = roots(parent)
    except ScanError as e:
        print(f"GATE_TMP_FLOOR: refused (the live gates under {parent} could not be read: {e})")
        return 1
    for other in others:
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
              f"{live} verified live root(s) for uid {UID} need {gib(need_bytes)} / {need_inodes} inodes")
    if free_bytes < need_bytes or free_inodes < need_inodes:
        print(f"GATE_TMP_FLOOR: refused ({detail})")
        return 1
    print(f"GATE_TMP_FLOOR: ok ({detail})")
    return 0

def cmd_remove(root, wait):
    got = marker_fd(root, want_head=True)
    if got is None:
        if wait is None:
            return 1  # The caller reports unknown usage and retention once.
        print(f"GATE_TMP_REMOVE: retained {root} (not a verified gate root)")
        return 1
    fd, head = got
    try:
        if wait is None:  # KEEP_BASETEMP: the caller still holds the lock.
            report_usage(root, head)
            return 0
        deadline = time.monotonic() + wait
        while not try_lock(fd):
            if time.monotonic() >= deadline:
                print(f"GATE_TMP_REMOVE: retained {root} (a child still holds the lifetime lock; a later gate sweeps it)")
                return 1
            time.sleep(0.2)
        size = report_usage(root, head)
        if not destroy_if_present(root):
            print(f"GATE_TMP_REMOVE: removed {root} (already removed by a peer sweep)")
            return 0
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
if verb == "identity":
    print(identity())
    sys.exit(0)
if verb == "keep":
    sys.exit(cmd_remove(args[0], None))
if verb == "sweep":
    sys.exit(cmd_sweep(args[0]))
if verb == "probe":
    sys.exit(cmd_probe(args[0]))
if verb == "floor":
    sys.exit(cmd_floor(args[0], positive(args[1], "CPP_GATE_TMP_BUDGET_GIB"), positive(args[2], "CPP_GATE_TMP_INODE_BUDGET")))
if verb == "remove":
    if not WAIT.fullmatch(args[1]):
        print(f"GATE_TMP_REMOVE: retained {args[0]} (wait {args[1]!r} is not 0-300 seconds)")
        sys.exit(1)
    sys.exit(cmd_remove(args[0], float(args[1])))
if verb == "verify":
    # A new root, right after setup: the marker must be readable,
    # verified, and held by us (a failed write or an odd umask would otherwise
    # leave a live root no sweep or floor can see).
    got = marker_fd(args[0], want_head=True)
    if got is None:
        print("GATE_TMP_VERIFY: unverified")
        sys.exit(1)
    fd, head = got
    try:
        held = not try_lock(fd)
    finally:
        os.close(fd)
    print("GATE_TMP_VERIFY: " + ("held" if held else "free"))
    sys.exit(0 if held else 1)
if verb == "wait":
    sys.exit(0 if WAIT.fullmatch(args[0]) else 1)
if verb == "parent":
    # A parent another user (group or other) may write into without the sticky
    # bit lets that user replace our new root between allocation and setup.
    # Under a umask of 0002 that includes an ordinary 0775 directory.
    st = os.stat(args[0])
    if st.st_mode & (stat.S_IWGRP | stat.S_IWOTH) and not st.st_mode & stat.S_ISVTX:
        print(f"{args[0]} is writable by group or other users without the sticky bit "
              "(a 0775 directory, as a umask of 0002 makes, is refused; use /tmp or a 0700 directory)")
        sys.exit(1)
    sys.exit(0)
if verb == "lock":
    fd = int(args[0])
    sys.exit(0 if try_lock(fd) else 1)
sys.exit(2)
'

GATE_TMP_FORMAT="cpp-gate-tmp/1"
GATE_TMP_REFUSAL=""
GATE_TMP_UNMANAGED=""
GATE_TMP_ROOT=""
GATE_TMP_FD=""
GATE_TMP_WAIT=""
GATE_TMP_DEFAULT_GIB=20
GATE_TMP_DEFAULT_INODES=1000000

_gate_tmp_py() {
    GATE_TMP_DEFAULT_GIB="$GATE_TMP_DEFAULT_GIB" GATE_TMP_DEFAULT_INODES="$GATE_TMP_DEFAULT_INODES" \
        python3 -I -c "$_GATE_TMP_PY" "$@"
}

# gate_tmp_begin: sweep stale roots, create ours, take the lock, check the floor,
# export TMPDIR. Prints FLOW_FINISH_GATE_TMP lines. Returns 0 when the gate may
# start, 1 with GATE_TMP_REFUSAL set when it must not.
gate_tmp_begin() {
    GATE_TMP_REFUSAL=""
    # No python3: the gate runs UNMANAGED and says so loudly, on stdout, on
    # stderr and in its verdict line. The gate publishes that an unenrolled
    # repository works without Python (tests/test_counter_model_enrolment_answer
    # .py), and a published contract outranks the counter-model finding that
    # asked for a refusal here (orchestrator ruling, #2048). Residual: a
    # python-less host gets no private root, floor or sweep. Every CPP host has
    # Python, because flow's preflight requires it for the runner.
    if ! command -v python3 >/dev/null 2>&1; then
        GATE_TMP_UNMANAGED="python3 is not on PATH: no private root, free-space floor or sweep"
        echo "FLOW_FINISH_GATE_TMP: unmanaged ($GATE_TMP_UNMANAGED)"
        echo "FLOW_FINISH_GATE_TMP: unmanaged ($GATE_TMP_UNMANAGED)" >&2
        return 0
    fi
    local wait="${CPP_GATE_TMP_REMOVE_WAIT_SECONDS:-5}"
    # ONE parser for this check and for removal (counter-model review, pass 2):
    # a value admitted here must never be refused after the suite has run.
    if ! _gate_tmp_py wait "$wait"; then
        GATE_TMP_REFUSAL="tmp root: CPP_GATE_TMP_REMOVE_WAIT_SECONDS must be 0-300 seconds, got '$wait'"
        return 1
    fi
    GATE_TMP_WAIT="$wait"
    local parent="${TMPDIR:-/tmp}"
    if [[ ! -d "$parent" ]]; then
        GATE_TMP_REFUSAL="tmp root: parent $parent is not a directory"
        return 1
    fi
    # ABSOLUTE, so a recipe that changes directory still finds TMPDIR (a
    # relative one would resolve elsewhere, and Python would fall back to the
    # system temp - the leak this exists to stop).
    parent="$(CDPATH='' cd -- "$parent" 2>/dev/null && pwd -P)" || parent=""
    if [[ -z "$parent" ]]; then
        GATE_TMP_REFUSAL="tmp root: parent ${TMPDIR:-/tmp} could not be resolved"
        return 1
    fi
    local unsafe
    if ! unsafe="$(_gate_tmp_py parent "$parent" 2>&1)"; then
        GATE_TMP_REFUSAL="tmp root: unsafe parent: ${unsafe:-$parent could not be checked}"
        return 1
    fi
    local sweep
    sweep="$(_gate_tmp_py sweep "$parent" 2>&1)"
    local sweep_rc=$?
    [[ -z "$sweep" ]] || printf '%s\n' "$sweep" | sed 's/^GATE_TMP_/FLOW_FINISH_GATE_TMP_/'
    if [[ "$sweep_rc" -ne 0 ]]; then
        GATE_TMP_REFUSAL="tmp root: the parent could not be swept (${sweep##*$'\n'})"
        return 1
    fi
    local root
    if ! root="$(mktemp -d "${parent%/}/cgXXX" 2>/dev/null)"; then
        GATE_TMP_REFUSAL="tmp root: could not create a private directory under $parent"
        return 1
    fi
    chmod 0700 "$root"
    # A setgid parent makes the new directory setgid, and a numeric chmod keeps
    # that bit on GNU/Linux; the root must be exactly 0700 to be verifiable.
    chmod g-s "$root" 2>/dev/null
    GATE_TMP_ROOT="$root"
    # Lock BEFORE the marker says what this is: until the line is written a sweep
    # reads the root as unverified and keeps it, and once it is written the lock
    # is already held. There is no instant at which a sweep could take it.
    # Bash 4.1+ allocates the descriptor; macOS's bash 3.2 has no `{var}`
    # redirection, so it gets fixed fd 8 (the gate already uses 9). Under 3.2 a
    # NESTED gate's fd 8 replaces the enclosing gate's inherited copy in this
    # process only - the enclosing gate itself still holds its lock.
    if (( BASH_VERSINFO[0] > 4 || (BASH_VERSINFO[0] == 4 && BASH_VERSINFO[1] >= 1) )); then
        eval 'exec {GATE_TMP_FD}>>"$root/.cpp-gate"'
    else
        exec 8>>"$root/.cpp-gate"
        GATE_TMP_FD=8
    fi
    if ! _gate_tmp_py lock "$GATE_TMP_FD"; then
        GATE_TMP_REFUSAL="tmp root: could not take the lifetime lock on $root"
        return 1
    fi
    local budget="$GATE_TMP_DEFAULT_GIB" inodes="$GATE_TMP_DEFAULT_INODES" identity_note=""
    case "$(_gate_tmp_py identity)" in
        cpp) budget=40; inodes=6000000 ;;
        other) ;;
        *) identity_note=" (unknown target identity, using non-CPP defaults before overrides)" ;;
    esac
    budget="${CPP_GATE_TMP_BUDGET_GIB:-$budget}"
    inodes="${CPP_GATE_TMP_INODE_BUDGET:-$inodes}"
    chmod 0600 "$root/.cpp-gate"
    if ! printf '%s uid=%s pid=%s start=%s budget_gib=%s inodes=%s\n' "$GATE_TMP_FORMAT" "$(id -u)" "$$" "$(date +%s)" \
            "$budget" "$inodes" >&"$GATE_TMP_FD" \
        || ! _gate_tmp_py verify "$root" >/dev/null; then
        GATE_TMP_REFUSAL="tmp root: the ownership marker in $root could not be written and verified"
        return 1
    fi
    echo "FLOW_FINISH_GATE_TMP: $root"
    local floor
    floor="$(_gate_tmp_py floor "$root" "$budget" "$inodes" 2>&1)"
    local floor_rc=$?
    printf '%s%s\n' "$floor" "$identity_note" | sed 's/^GATE_TMP_/FLOW_FINISH_GATE_TMP_/'
    if [[ "$floor_rc" -ne 0 ]]; then
        GATE_TMP_REFUSAL="tmp floor: ${floor#*\(}"
        GATE_TMP_REFUSAL="${GATE_TMP_REFUSAL%)}"
        [[ "$floor" == GATE_TMP_FLOOR:* ]] || GATE_TMP_REFUSAL="tmp floor: could not be read ($floor)"
        return 1
    fi
    # The temp dir this gate started from, for state that must OUTLIVE the run
    # (CPP's runner keeps its uv cache there, lib/cicd/runner.py).
    export CPP_GATE_TMP_PARENT="$parent"
    export TMPDIR="$root"
    # The lock's descriptor number, for CPP's runner (lib/cicd/steps.py), which
    # launches each step with close_fds and hands this one on explicitly.
    export CPP_GATE_TMP_LOCK_FD="$GATE_TMP_FD"
    return 0
}

# gate_tmp_verdict_note: the suffix the gate's verdict line carries when the
# gate ran unmanaged; empty otherwise.
gate_tmp_verdict_note() {
    [[ -z "$GATE_TMP_UNMANAGED" ]] || printf ' (tmp unmanaged: %s)' "$GATE_TMP_UNMANAGED"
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
        # Only THIS gate's removal is skipped (narrowed at the counter-model
        # ceiling): once this gate exits the root is stale, and a later gate's
        # sweep may remove it. Copy what you need first.
        _gate_tmp_py keep "$root" || echo "FLOW_FINISH_GATE_TMP_USAGE: unknown root=$root"
        echo "FLOW_FINISH_GATE_TMP: retained $root (KEEP_BASETEMP=1: not removed by this gate; a later gate's sweep may remove it, so copy what you need)"
        return 0
    fi
    if [[ -n "$GATE_TMP_FD" ]]; then
        eval "exec ${GATE_TMP_FD}>&-"
        GATE_TMP_FD=""
    fi
    _gate_tmp_py remove "$root" "${GATE_TMP_WAIT:-5}" 2>&1 | sed 's/^GATE_TMP_REMOVE/FLOW_FINISH_GATE_TMP/'
}

if [[ "${BASH_SOURCE[0]}" == "$0" ]]; then
    # The family's exit line, on direct execution only and only with no EXIT
    # trap already set, so sourcing this never replaces the gate's own trap.
    if [[ -z "$(trap -p EXIT 2>/dev/null)" ]]; then
        trap 'printf "GATE_TMP_EXIT=%d\n" "$?" >&2' EXIT
    fi
    case "${1:-}" in
        sweep|probe|floor|remove) _gate_tmp_py "$@"; exit $? ;;
        *) echo "usage: gate-tmp.sh sweep <parent> | probe <root> | floor <root> <GiB> <inodes> | remove <root> <wait-seconds>" >&2; exit 2 ;;
    esac
fi
