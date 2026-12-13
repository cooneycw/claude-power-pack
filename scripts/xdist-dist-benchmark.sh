#!/usr/bin/env bash
# xdist-dist-benchmark.sh - A/B `--dist load` against `--dist worksteal` at a
# FIXED worker count, with every arm's nodes and outcomes accounted for (#1972).
#
# USAGE (from the CPP checkout root, on a clean tree):
#   scripts/xdist-dist-benchmark.sh --workers 4 --out <dir> \
#       [--schedule load,worksteal,worksteal,load] [--max-load <1-min load>] \
#       [--min-free-gib <GiB>] [--allow-other-holders] \
#       [--admit-wait <s>] [--lease-wait <s>]
#
# Run it DETACHED (setsid nohup ... &): four full suites take well over the
# 30 min a session-owned background command survives, and a killed arm leaves
# a lease to confirm-stop by hand.
#
# WHAT IS HELD FIXED, and how:
#   commit      refuses a dirty tree; HEAD is recorded once and re-checked
#               before every arm
#   UID, PATH   recorded once; every arm runs in this same process tree
#   tools       `uv run --extra dev pytest` exactly as `make test` does, with
#               the pytest/xdist versions recorded
#   workers     one `-n` for every arm; only `--dist` differs
#   host load   CANNOT be held fixed on a shared host. Mitigated, not solved:
#               the ABBA default order cancels a linear drift, an arm starts
#               only when the 1-min load average is <= --max-load (default
#               nproc/2), and the load before and after each arm is recorded
#               so a reader can discard a pair whose windows differ
#   disk        each arm gets its own gate-tmp.sh scratch root (free-space
#               floor; removed after the arm), so arms never stack basetemps.
#               An arm is also not ADMITTED below --min-free-gib (default 30)
#               free on the TMPDIR filesystem: a shared host's other heavy
#               runs need that headroom too (kyle19 hold, 2026-12-12)
#   other suites an arm is not admitted while ANY other full-suite lease is
#               held (`kyle-lock status full-suite`), unless
#               --allow-other-holders: a concurrent suite is the largest
#               uncontrolled load term, and the host's coordinator asked that
#               benchmark arms not overlap a held slot. Holding the lease
#               does not exclude a later holder, so this is admission only
#
# WHAT EACH ARM PRODUCES, under <out>/arm-<i>-<mode>/:
#   junit.xml, profile.jsonl (scripts/xdist_worker_profile.py), pytest.log,
#   arm.env (KEY=value: mode, workers, rc, wall seconds, load before/after)
#
# ACCOUNTING. After the last arm, every arm i>1 is compared with arm 1 by
# scripts/pytest-parallel-differential.py (the reference is arm 1, written as
# its --serial side). An arm whose differential is not exit 0 is NOT a timing
# data point: its wall time measured a different population. The A/A pair
# (the two arms of the same mode) is the noise floor for both timing and
# outcomes.
#
# EXIT  0 every arm ran and every differential was taken (read the verdicts)
#       1 an arm or a differential could not be produced
#       2 usage, or a precondition refused (dirty tree, wrong cwd, no kyle-lock)
#
# A RECORDER, not a gate (controls/census.md, Excluded): nothing decides on
# its output without reading it; the accounting verdict is row 81's.
set -u

ROOT_MARK="scripts/pytest-parallel-differential.py"

die() { echo "xdist-dist-benchmark: $*" >&2; exit 2; }
loadavg1() { cut -d' ' -f1 /proc/loadavg; }
free_gib() { df -Pk "${TMPDIR:-/tmp}" | awk 'NR == 2 { printf "%d", $4 / 1048576 }'; }
# Other holders of the full-suite lease, or "?" when the authority cannot be
# read - which is never zero.
other_holders() {
    kyle-lock status full-suite 2>/dev/null | python3 -c '
import json, sys
try:
    print(len(json.load(sys.stdin)["holders"]))
except Exception:
    print("?")'
}
# Why the next arm may not start yet, or nothing when it may.
not_admitted() {
    local l f h
    l="$(loadavg1)"; f="$(free_gib)"
    awk -v l="$l" -v m="$max_load" 'BEGIN { exit !(l > m) }' && { echo "load $l > $max_load"; return; }
    [[ "$f" =~ ^[0-9]+$ ]] || { echo "free space on ${TMPDIR:-/tmp} could not be read"; return; }
    (( f < min_free_gib )) && { echo "free ${f} GiB < ${min_free_gib} GiB"; return; }
    if (( ! allow_others )); then
        h="$(other_holders)"
        [[ "$h" == 0 ]] || { echo "full-suite lease holders: $h"; return; }
    fi
}

# --------------------------------------------------------------------------- #
# Inner mode: one arm, already inside the lease.
# --------------------------------------------------------------------------- #
if [[ "${1:-}" == "--arm" ]]; then
    mode="$2"; workers="$3"; armdir="$4"
    [[ -f "$ROOT_MARK" ]] || die "--arm must run from the CPP root"
    # shellcheck source=scripts/gate-tmp.sh
    . scripts/gate-tmp.sh
    if ! gate_tmp_begin; then
        echo "XDIST_BENCH_ARM: refused ($(gate_tmp_refusal))"
        exit 1
    fi
    trap 'gate_tmp_end' EXIT
    plugdir="$armdir/plugin"
    mkdir -p "$plugdir"
    ln -sf "$PWD/scripts/xdist_worker_profile.py" "$plugdir/xdist_worker_profile.py"
    load_before="$(loadavg1)"
    t0="$(date +%s.%N)"
    PYTHONPATH="$plugdir${PYTHONPATH:+:$PYTHONPATH}" \
        uv run --extra dev pytest -n "$workers" --dist "$mode" \
        -p xdist_worker_profile --xdist-profile="$armdir/profile.jsonl" \
        --junitxml="$armdir/junit.xml" -q > "$armdir/pytest.log" 2>&1
    rc=$?
    t1="$(date +%s.%N)"
    load_after="$(loadavg1)"
    {
        echo "mode=$mode"
        echo "workers=$workers"
        echo "rc=$rc"
        echo "wall=$(python3 -c "print(round($t1 - $t0, 3))")"
        echo "load_before=$load_before"
        echo "load_after=$load_after"
        echo "head=$(git rev-parse HEAD)"
        echo "summary=$(tail -n 1 "$armdir/pytest.log")"
    } > "$armdir/arm.env"
    echo "XDIST_BENCH_ARM: done mode=$mode rc=$rc $(grep '^wall=' "$armdir/arm.env")"
    exit 0
fi

# --------------------------------------------------------------------------- #
# Outer mode: preconditions, admission, one lease per arm, accounting.
# --------------------------------------------------------------------------- #
workers=""; out=""; schedule="load,worksteal,worksteal,load"
max_load=""; admit_wait=3600; lease_wait=3600; min_free_gib=30; allow_others=0
while [[ $# -gt 0 ]]; do
    case "$1" in
        --workers) workers="${2:-}"; shift 2 ;;
        --out) out="${2:-}"; shift 2 ;;
        --schedule) schedule="${2:-}"; shift 2 ;;
        --max-load) max_load="${2:-}"; shift 2 ;;
        --admit-wait) admit_wait="${2:-}"; shift 2 ;;
        --min-free-gib) min_free_gib="${2:-}"; shift 2 ;;
        --allow-other-holders) allow_others=1; shift ;;
        --lease-wait) lease_wait="${2:-}"; shift 2 ;;
        *) die "unknown argument '$1'" ;;
    esac
done
[[ "$workers" =~ ^[1-9][0-9]*$ ]] || die "--workers must be a positive integer"
[[ -n "$out" ]] || die "--out is required"
[[ "$admit_wait" =~ ^[0-9]+$ && "$lease_wait" =~ ^[1-9][0-9]*$ ]] || die "waits must be whole seconds"
[[ -z "$max_load" ]] && max_load="$(( $(nproc) / 2 ))"
[[ "$max_load" =~ ^[0-9]+(\.[0-9]+)?$ ]] || die "--max-load must be a number"
[[ "$min_free_gib" =~ ^[0-9]+$ ]] || die "--min-free-gib must be a whole number"
IFS=',' read -r -a arms <<< "$schedule"
[[ "${#arms[@]}" -ge 2 ]] || die "--schedule needs at least two arms"
for m in "${arms[@]}"; do
    [[ "$m" == load || "$m" == worksteal ]] || die "schedule arm '$m' is not load or worksteal (loadfile/loadscope are out of scope, #1972)"
done
[[ -f "$ROOT_MARK" ]] || die "run from the CPP checkout root"
[[ -z "$(git status --porcelain)" ]] || die "the tree is dirty; every arm must run the same commit"
command -v kyle-lock >/dev/null 2>&1 || die "kyle-lock is not on PATH; benchmark arms count toward the full-suite limit and must hold its lease"
mkdir -p "$out" || die "cannot create $out"
out="$(cd "$out" && pwd -P)"
head="$(git rev-parse HEAD)"

{
    echo "head=$head"
    echo "uid=$(id -u)"
    echo "path_sha256=$(printf '%s' "$PATH" | sha256sum | cut -d' ' -f1)"
    echo "workers=$workers"
    echo "schedule=$schedule"
    echo "max_load=$max_load"
    echo "min_free_gib=$min_free_gib"
    echo "allow_other_holders=$allow_others"
    echo "nproc=$(nproc)"
    echo "versions=$(uv run --extra dev python -c 'import sys, pytest, xdist; print(sys.version.split()[0], pytest.__version__, xdist.__version__)' 2>/dev/null)"
    echo "started=$(date -u +%Y-%m-%dT%H:%M:%SZ)"
} > "$out/run.env"
echo "XDIST_BENCH: head=$head workers=$workers schedule=$schedule max_load=$max_load out=$out"

status=0
i=0
for mode in "${arms[@]}"; do
    i=$((i + 1))
    armdir="$out/arm-$i-$mode"
    mkdir -p "$armdir"
    [[ "$(git rev-parse HEAD)" == "$head" ]] || { echo "XDIST_BENCH: HEAD moved before arm $i; stopping"; status=1; break; }
    waited=0
    while why="$(not_admitted)"; [[ -n "$why" ]]; do
        if (( waited >= admit_wait )); then
            echo "XDIST_BENCH: arm $i not admitted after ${admit_wait}s ($why); stopping"
            status=1
            break 2
        fi
        sleep 30; waited=$((waited + 30))
    done
    echo "XDIST_BENCH: arm $i ($mode) admitted at load $(loadavg1), $(free_gib) GiB free, after ${waited}s; requesting lease"
    kyle-lock run full-suite --wait "$lease_wait" --issue 1972 \
        --purpose "cpp #1972 xdist benchmark arm $i/${#arms[@]} --dist $mode -n $workers" -- \
        env -u KYLE_LOCK_URL -u KYLE_LOCK_TOKEN -u KYLE_LOCK_TOKEN_FILE CPP_KYLE_FULL_SUITE_ACTIVE=1 \
        bash "$0" --arm "$mode" "$workers" "$armdir"
    lease_rc=$?
    if [[ ! -f "$armdir/arm.env" ]]; then
        echo "XDIST_BENCH: arm $i produced no record (lease exit $lease_rc); stopping"
        status=1
        break
    fi
done

echo "XDIST_BENCH: accounting against arm 1"
ref="$out/arm-1-${arms[0]}"
for armdir in "$out"/arm-*; do
    [[ "$armdir" == "$ref" || ! -f "$armdir/arm.env" ]] && continue
    python3 scripts/pytest-parallel-differential.py --serial "$ref/junit.xml" --parallel "$armdir/junit.xml" \
        > "$armdir/differential.txt" 2>&1
    echo "differential_rc=$?" >> "$armdir/arm.env"
done
for armdir in "$out"/arm-*; do
    [[ -f "$armdir/profile.jsonl" ]] || continue
    python3 scripts/xdist_worker_profile.py analyze "$armdir/profile.jsonl" > "$armdir/profile.txt" 2>&1
    python3 scripts/xdist_worker_profile.py analyze --json "$armdir/profile.jsonl" > "$armdir/profile.json" 2>/dev/null
done
echo "finished=$(date -u +%Y-%m-%dT%H:%M:%SZ)" >> "$out/run.env"
for armdir in "$out"/arm-*; do
    [[ -f "$armdir/arm.env" ]] || continue
    echo "XDIST_BENCH_RESULT: $(basename "$armdir") $(grep -E '^(rc|wall|load_before|load_after|differential_rc)=' "$armdir/arm.env" | tr '\n' ' ')"
done
exit "$status"
