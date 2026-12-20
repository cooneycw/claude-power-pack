#!/usr/bin/env bash
# flow-finish-gate.sh - Deterministic quality-gate runner invocation for the
# flow commands (issue #613, the #581 pattern).
#
# It exists so the flow commands (/flow:auto Step 5 and the Step-6 re-gate,
# /flow:finish Step 2) invoke ONE audited script at a stable path, BARE: a
# leading env-var assignment plus an interpolated $CPP_DIR can never match a
# permission allow-rule PREFIX, so the raw runner line prompts every time (#581).
#
# What it does:
#   Resolves the CPP checkout, checks `uv`, and invokes the runner with the
#   documented PYTHONPATH / `uv run --project` contract (PYTHONPATH names the
#   PARENT of lib/ so `-m lib.cicd` resolves for external projects too, and uv
#   pins the >= 3.11 interpreter plus pydantic - issue #430). When the runner
#   is unavailable it degrades to the same Makefile gates the command docs
#   describe - `make lint`, `make test`, `make typecheck` and, since issue
#   #1147, `make verify`; with no Makefile gates either, it skips loudly. The
#   fallback runs each gate of the runner's `finish` plan that it can (#617,
#   #1147); a gate it cannot run is named in FALLBACK_UNRUNNABLE_GATES.
#
#: NEGATIVE-CONTROL: controls/flow-finish-gate
#: NEGATIVE-CONTROL: controls/flow-finish-coordination
#: NEGATIVE-CONTROL: controls/flow-cpp-runtime
#: NEGATIVE-CONTROL: controls/flow-finish-missing-tools
#: NEGATIVE-CONTROL: controls/flow-finish-gate-declared-gates
#: NEGATIVE-CONTROL: controls/flow-finish-gate-plan-reconciliation
#: NEGATIVE-CONTROL: controls/flow-finish-gate-subsumption
#: NEGATIVE-CONTROL: controls/flow-finish-gate-derivation
#: NEGATIVE-CONTROL: controls/flow-finish-gate-resume
#: NEGATIVE-CONTROL: controls/flow-finish-gate-interrupted
#: NEGATIVE-CONTROL: controls/flow-finish-gate-owner
#
# Usage:
#   flow-finish-gate.sh                  # run the 'finish' quality-gate plan
#   flow-finish-gate.sh --plan check     # pass a different plan through
#   flow-finish-gate.sh --plan check --evidence flow-check
#                                        # /flow:check: also keep a durable
#                                        # execution record (issue #1366)
#   flow-finish-gate.sh --pre-review     # run the 'finish' quality-gate plan
#                                        # plus affected #: NEGATIVE-CONTROL:
#                                        # checks BEFORE counter-model review
#                                        # (skips receipt enrolment; mutually
#                                        # exclusive with --enrolment-only,
#                                        # --check-summary, --branch, and
#                                        # non-'finish' --plan)
#   flow-finish-gate.sh --enrolment-only [--branch NAME]
#                                        # ONLY the counter-model enrolment check
#                                        # (issue #1452): the CI pull_request step
#                                        # runs this, so a PR that never passed
#                                        # through this gate is still checked.
#                                        # Exit: ok=0 fail=1 usage=2 undecidable=5;
#                                        # not-enrolled is a FAIL in this mode
#   flow-finish-gate.sh --check-summary  # lib.cicd check --summary (Makefile
#                                        # completeness, advisory - see the
#                                        # exit-code table below: it no longer
#                                        # always exits 0 either (issue #1027)
#
# Output ends with a machine-readable verdict line:
#   FLOW_FINISH_GATE: ok | fail | warn | skipped
# A first-attempt failure cleared by the one targeted re-run also prints:
#   RERUN_PASSED: <space-separated pytest node ids>
#
# Exit code - each verdict has its OWN code (issue #1027). 2 is a usage error
# and must not be reused for `skipped`, even though other gates in this repo
# use 2 for UNKNOWN: a mistyped flag would then read as an unrunnable gate.
#
#   verdict  exit  meaning
#   -------  ----  -------
#   ok         0   ran, every gate passed, every gate actually executed
#   fail       1   ran, a gate failed
#   (usage)    2   bad argument or missing --plan value - unchanged, not a verdict
#   warn       3   ran and passed, but something is soft-bad - proceed, report it
#   skipped    4   did NOT run - no evidence either way, never a pass
#
#   warn (exit 3) is --check-summary finding gaps (advisory), OR the gate
#           passed but a gate proved nothing: a quality gate was
#           SKIPPED (issue #628 - `warn (skipped gates: ...)`),
#           a gate RAN but examined nothing (issue #1027 -
#           `warn (zero coverage: ...)`: `ruff check .` on a tree with
#           no Python files warns on stderr, prints "All checks
#           passed!" on stdout and exits 0, so a stage with no input
#           is otherwise indistinguishable from a clean one),
#           or a test step exited 0 having executed no tests
#           (issue #621), OR a failed test was re-run against only
#           its failed ids and PASSED (issue #769 - `warn (rerun
#           passed: ...)`), OR a resumed run carried a step's result
#           from an earlier invocation WITHOUT proof the tree was
#           unchanged since (issue #804 - `warn (carried, unverified:
#           ...)`). A carry the runner verified via tree_signature is
#           NOT a warning - see the #804 note below. Every
#           qualification names the reason.
#   skipped (exit 4) is no runner AND no Makefile/pyproject gates to run.
#
# `warn` and `skipped` are deliberately DIFFERENT exit codes from each other,
# not just from `ok`: "ran, passed, something is soft-bad" and "did not run,
# no evidence" are different facts a caller must be able to branch on
# separately - collapsing them into one non-zero code would fix the ok/warn
# confusion #1027 reports while creating the identical collision one level
# down.
#
# A warning is a signal, not a gate: callers proceed on it and report it, which
# is why `warn` has its own exit code and is not folded into `fail`'s 1. A
# gate SKIPS only when it genuinely cannot run, and is then named, never a
# silent ok (#628).
#
# The #769 opt-in reaches the runner as an environment variable, not a CLI flag,
# because this helper invokes whatever CPP checkout is installed. That checkout
# may predate #769: an unknown env var is ignored, while an unknown argparse flag
# is a hard error that prevents the quality gate from running at all.
#
# #804: a resumed run that carried a step's result WITHOUT proof the tree was
# unchanged reads `warn (carried, unverified: ...)`. A carry the runner verified
# via tree_signature is a safe crash-resume and stays silent: warning on every
# legitimate resume would train readers to stop reading the line.
#
# Env (operator policy):
#   FLOW_GATE_REBUILD_CPP_VENV=1 explicitly allow replacing an existing CPP
#                       environment on another Python minor. Stop its users first.
# Env (test hooks - unset in normal use):
#   FLOW_GATE_CPP_DIR   override the CPP checkout path (set empty to force
#                       "no checkout found" and exercise the fallback)
#   FLOW_GATE_RERUN     set to 0 to disable the #769 targeted re-run and get
#                       the pre-#769 first-failure-is-fail behaviour
#
# FLOW_FINISH_GATE_EXIT=<n>, the gate's exit status, is printed exactly once and
# is the last line the GATE writes to stderr. <n> is 128 when the gate ended
# WITHOUT announcing an exit: it was terminated by a signal (a timeout, Ctrl-C,
# a closed session) or the shell aborted. 128 says only that; the process's
# real exit status carries the signal (#1705). After a kill of the whole
# process group by SIGTERM or SIGHUP the shell may add its own job notice
# ("Terminated", "Hangup ...") after that line.
#: END-HELP

set -uo pipefail

# An older installed bundle can lack this rollout helper. Unknown stays on
# the original path; installing a new caller alone never activates coordination.
coordination_admission_on() { return 1; }
_coordination_dir="$(cd "$(dirname "${BASH_SOURCE[0]}")" 2>/dev/null && pwd)"
if [[ -r "$_coordination_dir/coordination-admission.sh" ]]; then
    # shellcheck source=scripts/coordination-admission.sh
    . "$_coordination_dir/coordination-admission.sh"
fi

# Exit status on stderr, last thing written, so it survives `| tail` (issue #1031).
# The trap also removes the runner's JSON temp file (issue #1258): it was removed
# by one straight-line `rm` after parsing, so any exit before that line -
# an interrupt, a killed runner - leaked one, and twelve accumulated on one host.
# `$?` is read FIRST, by the printf, before the `rm` can change it; the `rm`
# writes nothing, so the exit line is still the last thing on stderr.
RUNNER_JSON=""
# A gate continued under the coordination supervisor (below) hands its exit
# status to the parent gate through this file, and the parent alone writes the
# exit line. Honoured only with the continuation marker, and unset at once, so
# a grandchild gate (a nested run) still emits its own line (kyle#2130).
_gate_status_file=""
if [[ "${CPP_KYLE_FULL_SUITE_ACTIVE:-}" == "1" && -n "${CPP_FLOW_FINISH_GATE_STATUS_FILE:-}" ]]; then
    _gate_status_file="$CPP_FLOW_FINISH_GATE_STATUS_FILE"
fi
unset CPP_FLOW_FINISH_GATE_STATUS_FILE
# A signal can reach a pipeline child after fork but before Bash resets its
# inherited EXIT trap. Only this invocation owns the marker and cleanup.
# Bash 3.2 has no BASHPID: leave the guard explicitly unarmed there, retaining
# the prior behavior (including the possible duplicate) without a teardown fork.
_gate_owner_guard_armed=0
_gate_owner_pid=""
if [[ -n "${BASHPID:-}" ]]; then
    _gate_owner_pid="$BASHPID"
    _gate_owner_guard_armed=1
fi
# shellcheck disable=SC2317  # invoked only from the EXIT trap below
_gate_on_exit() {
    if [[ "$_gate_owner_guard_armed" == 1 ]]; then
        [[ "${BASHPID:-}" == "$_gate_owner_pid" ]] || return 0
    else
        : # BASHPID unavailable: the ownership guard is intentionally unarmed.
    fi
    # $1 = `$?` and $2 = `$BASH_COMMAND` as the EXIT trap saw them.
    #
    # AN EXIT NOBODY ANNOUNCED REPORTS 128, NEVER A STALE STATUS (issue #1705).
    # Bash also runs this trap when a fatal signal arrives or the shell aborts
    # (an unbound variable under `set -u`), and `$?` is then the status of the
    # last command that COMPLETED - usually 0 - so a killed gate printed
    # `FLOW_FINISH_GATE_EXIT=0`. Every deliberate way out of this script is the
    # `exit` builtin (directly, or inside gate_exit and gate-lib's refusals), and
    # in the trap `$BASH_COMMAND` is the command that was executing when the
    # shell began to leave: `exit ...` when the exit was announced, the
    # interrupted command otherwise. This script must therefore never END by
    # running off its last line; tests/test_flow_finish_gate.py pins that.
    #
    # 128 is one fixed value meaning "ended without announcing an exit:
    # terminated by a signal, or aborted". It is not a status this gate
    # announces (0-5, and 64 before gate_map runs). The signal is deliberately
    # NOT recovered and NOT trapped: a signal trap is deferred until the
    # foreground child ends, and a gate stopped alone must stop promptly
    # (kyle#2130, #1313). The process's real exit status still carries the signal.
    local rc=$1 announced='^exit([[:space:]]|$)'
    [[ "${2:-}" =~ $announced ]] || rc=128
    # This gate's scratch root (issue #2048), on every way out that reaches this
    # trap, BEFORE the exit line so that line stays last on stderr. Its own
    # line goes to stdout. A no-op when no root was created (the coordination
    # parent, --enrolment-only, a refusal before creation).
    ! declare -F gate_tmp_end >/dev/null 2>&1 || gate_tmp_end
    if [[ -n "$_gate_status_file" ]]; then
        printf "%d\n" "$rc" 2>/dev/null > "$_gate_status_file"
    else
        printf "FLOW_FINISH_GATE_EXIT=%d\n" "$rc" >&2
    fi
    [[ -z "$RUNNER_JSON" ]] || rm -f "$RUNNER_JSON"
    # The coordination parent's private directory, also on an interrupt. The
    # files live inside it so a writer still running after this cleanup - the
    # continued gate's status, the verdict reader - fails to open its path
    # rather than recreating it.
    [[ -z "$_coordination_tmp" ]] || rm -rf -- "$_coordination_tmp"
}
_coordination_tmp=""
trap '_gate_on_exit "$?" "$BASH_COMMAND"' EXIT

# --- The shared gate conventions (issue #1061) ------------------------------
# SIBLING FIRST, like every other helper this repository resolves: a generated
# Codex skill bundles this gate under its own `scripts/`, and a gate running from
# a worktree must read THAT worktree's library rather than the primary checkout's
# through the stable path's symlink.
#
# THIS GATE ADOPTS THREE OF GATE-LIB'S FOUR FUNCTIONS, AND THE FOURTH IS
# DELIBERATELY NOT ADOPTED. `gate_map`, `gate_exit` and `gate_arg_value` carry the
# SAFETY property #1061 exists for - one verdict maps to 0, each verdict gets its
# own code, and an unmapped verdict REFUSES instead of falling through to the good
# exit. `gate_emit` carries a line FORMAT, and this gate's format is load-bearing
# published contract: it emits `FLOW_FINISH_GATE: <verdict> (<detail>)` on STDOUT,
# while gate_emit emits `KEY: verdict - detail` and routes non-zero verdicts to
# STDERR. Measured against the six `controls/flow-finish-gate*` registrations:
# THREE require the parenthesised detail (`declared-gates`, `plan-reconciliation`,
# `subsumption`) and TWO MORE are END-ANCHORED on `^FLOW_FINISH_GATE: fail$`
# (`derivation`, `flow-finish-gate` itself), which any appended detail breaks. Only
# `resume`'s unanchored regex survives a format change - so adopting gate_emit
# risks FIVE of six controls plus 85 stdout assertions in
# tests/test_flow_finish_gate.py. Do not "finish the migration" by adopting it
# without moving those first; the stopping point is a measurement, not fatigue.
# THE FILENAME IS LITERAL ON THE SOURCE LINE, and that is a requirement (issue
# #1061): `codex-skill-sync.py` bundles what a skill's scripts need by READING
# them, and it can only follow a source whose target it can see.
_gate_lib_dir="$(cd "$(dirname "${BASH_SOURCE[0]}")" 2>/dev/null && pwd)"
[[ -f "$_gate_lib_dir/gate-lib.sh" ]] || _gate_lib_dir="$HOME/.claude/scripts"
[[ -f "$_gate_lib_dir/gate-lib.sh" ]] || _gate_lib_dir="${CLAUDE_PLUGIN_ROOT:+$CLAUDE_PLUGIN_ROOT/scripts}"
_gate_lib="${_gate_lib_dir:+$_gate_lib_dir/gate-lib.sh}"

# A MISSING LIBRARY IS FATAL, AND THAT IS THE WHOLE POINT OF THIS BLOCK.
# `set -e` is deliberately NOT in force in this file, so a bare `. "$missing"`
# PRINTS an error and CONTINUES - and every gate_exit call downstream then becomes
# `command not found`, which is also non-fatal: the gate would print `ok` and
# exit 127, a green verdict over a broken instrument, and a mis-typed flag would
# become a full gate run rather than an exit 2.
#
# This gate is bundled into FOUR generated Codex skills while gate-lib is bundled
# into none, so the distributed copies are exactly where this would have bitten and
# exactly where nobody runs the suite. Pinned by
# controls/counter-model-enrolment's sibling case and by
# tests/test_flow_finish_gate.py::test_a_missing_gate_lib_is_fatal_not_advisory.
if [[ ! -f "$_gate_lib" ]]; then
    echo "flow-finish-gate: cannot find gate-lib.sh (looked beside this script, in ~/.claude/scripts, and in \$CLAUDE_PLUGIN_ROOT/scripts)." >&2
    echo "  Refusing to run: without it every verdict would fall through to a clean exit." >&2
    exit 2
fi
# shellcheck source=scripts/gate-lib.sh
. "$_gate_lib_dir/gate-lib.sh"

# SOURCING SUCCEEDING IS NOT THE LIBRARY BEING USABLE. A truncated or partially
# written file sources without error and defines nothing, which lands in the same
# fall-through. Assert the three functions this gate actually calls.
for _fn in gate_map gate_exit gate_arg_value; do
    if ! declare -F "$_fn" >/dev/null 2>&1; then
        echo "flow-finish-gate: $_gate_lib sourced but does not define $_fn; refusing to run." >&2
        exit 2
    fi
done
unset _fn

# THE GATE'S OWN SCRATCH ROOT (issue #2048): created, floored and removed by
# scripts/gate-tmp.sh. Sourced here when present; REQUIRED only in gate mode
# (checked where the root is created, below), because --enrolment-only runs no
# tests and a consumer's CI stages only what enrolment needs. The filename is
# literal so the Codex bundler ships it beside this gate.
_gate_tmp_lib=""
if [[ -f "$_gate_lib_dir/gate-tmp.sh" ]]; then
    # shellcheck source=scripts/gate-tmp.sh
    . "$_gate_lib_dir/gate-tmp.sh"
    if declare -F gate_tmp_begin >/dev/null 2>&1 && declare -F gate_tmp_end >/dev/null 2>&1 \
        && declare -F gate_tmp_refusal >/dev/null 2>&1 && declare -F gate_tmp_verdict_note >/dev/null 2>&1; then
        _gate_tmp_lib="$_gate_lib_dir/gate-tmp.sh"
    fi
fi

# `usage=2` IS DECLARED, NEVER DEFAULTED. gate-lib defaults GATE_USAGE_EXIT=64 and
# rebinds it only when a caller declares `usage=N` (gate-lib.sh:224). This gate has
# used 2 for a mis-typed flag since before gate-lib existed, and its header pins
# that deliberately - 2 means "you typed the flag wrong" HERE, and must not collide
# with the repository's usual 2-means-UNKNOWN. Omitting this line would silently
# move every usage error from 2 to 64, which no test that does not assert the usage
# exit specifically would notice.
gate_map ok=0 fail=1 usage=2 warn=3 skipped=4 undecidable=5

COORDINATION_ORIGINAL_ARGS=("$@")
PLAN="finish"
MODE="gate"
PRE_REVIEW=0
CHECK_SUMMARY_GIVEN=0
ENROLMENT_GIVEN=0
CPP_DIR=""
EVIDENCE_SKILL=""
CM_BRANCH_OVERRIDE=""
CM_BRANCH_GIVEN=0
RERUN_ENABLED="${FLOW_GATE_RERUN:-1}"
MAX_RERUN_IDS=25
# A `while`/`shift` loop rather than the `for arg` + deferred-flag shape it
# replaces, because `gate_arg_value` needs to see the REMAINING argument count to
# tell "--plan with a value" from "--plan as the last argument" (issue #1061). The
# old shape carried that state by hand in `expect_plan` and re-checked it after the
# loop; the library does it at the point of use, which is the copying this seam
# removes. `--help` keeps a bare `exit 0`: it is not a verdict, so it is not
# gate_map's to name.
while [[ $# -gt 0 ]]; do
    case "$1" in
        --plan)
            gate_arg_value "$1" "$#" "${2-}"
            PLAN="$GATE_VALUE"
            shift 2
            ;;
        --plan=*) PLAN="${1#--plan=}"; shift ;;
        # The skill whose run this is, for the durable execution record (issue
        # #1366). Exported to the runner as CPP_EXECUTION_EVIDENCE - an env var,
        # so a runner that predates #1366 ignores it rather than failing.
        --evidence)
            gate_arg_value "$1" "$#" "${2-}"
            EVIDENCE_SKILL="$GATE_VALUE"
            shift 2
            ;;
        --evidence=*) EVIDENCE_SKILL="${1#--evidence=}"; shift ;;
        --check-summary) MODE="check-summary"; CHECK_SUMMARY_GIVEN=1; shift ;;
        --enrolment-only) MODE="enrolment"; ENROLMENT_GIVEN=1; shift ;;
        --pre-review) PRE_REVIEW=1; shift ;;
        # The branch whose receipts count (issue #1452). CI checks out a detached
        # SHA, so the gate cannot read the branch from git there; Woodpecker names
        # the PR's source branch in $CI_COMMIT_SOURCE_BRANCH and the step passes it.
        --branch)
            gate_arg_value "$1" "$#" "${2-}"
            CM_BRANCH_OVERRIDE="$GATE_VALUE"
            CM_BRANCH_GIVEN=1
            shift 2
            ;;
        --branch=*) CM_BRANCH_OVERRIDE="${1#--branch=}"; CM_BRANCH_GIVEN=1; shift ;;
        --help|-h)
            awk 'NR == 1 { next } /^#: END-HELP$/ { exit } { sub(/^# ?/, ""); print }' "$0"
            exit 0
            ;;
        *)
            echo "flow-finish-gate: unknown argument: $1" >&2
            gate_exit usage
            ;;
    esac
done
if [[ -z "$PLAN" ]]; then
    echo "flow-finish-gate: --plan requires a value" >&2
    gate_exit usage
fi
# AN EMPTY BRANCH IS REFUSED, NEVER IGNORED (counter-model review, #1452). The
# override applies only when non-empty, so `--branch ""` - an unset
# $CI_COMMIT_SOURCE_BRANCH - would silently fall back to ancestry-only matching,
# which is the weaker check controls/counter-model-enrolment-ci's anchor models.
if [[ "$CM_BRANCH_GIVEN" -eq 1 && -z "$CM_BRANCH_OVERRIDE" ]]; then
    echo "flow-finish-gate: --branch was given an empty value; name the branch whose receipts count (an unset \$CI_COMMIT_SOURCE_BRANCH?)" >&2
    gate_exit usage
fi
if [[ "$CM_BRANCH_GIVEN" -eq 1 && "$MODE" != "enrolment" ]]; then
    echo "flow-finish-gate: --branch is only meaningful with --enrolment-only" >&2
    gate_exit usage
fi
if [[ "$PRE_REVIEW" -eq 1 ]]; then
    if [[ "$CHECK_SUMMARY_GIVEN" -eq 1 || "$ENROLMENT_GIVEN" -eq 1 || "$CM_BRANCH_GIVEN" -eq 1 || "$PLAN" != "finish" ]]; then
        echo "flow-finish-gate: --pre-review cannot be combined with --enrolment-only, --check-summary, --branch, or a non-finish --plan" >&2
        gate_exit usage
    fi
fi
# Supervise one complete gate, including runner/fallback and any retries.
# The continuation marker is scoped to this command's descendant environment;
# it prevents nested reacquisition, and is not a security boundary. The owner
# activates the rollout separately from service-side admission.
if coordination_admission_on && [[ "$MODE" == "gate" && "${CPP_KYLE_FULL_SUITE_ACTIVE:-}" != "1" ]]; then
    _coordination_bin="${CPP_KYLE_LOCK_BIN:-kyle-lock}"
    if ! command -v "$_coordination_bin" >/dev/null 2>&1; then
        echo "flow-finish-gate: coordination enabled but kyle-lock is unavailable; refusing to start." >&2
        gate_exit fail
    fi
    if ! _coordination_tmp="$(mktemp -d "${TMPDIR:-/tmp}/flow-finish-gate-coordination.XXXXXX")"; then
        _coordination_tmp=""
        echo "flow-finish-gate: coordination enabled but no status directory could be created; refusing to start." >&2
        gate_exit fail
    fi
    _coordination_status="$_coordination_tmp/status"
    _coordination_verdict="$_coordination_tmp/verdict"
    _coordination_answer="$_coordination_tmp/answer"
    # The wait for a grant is BOUNDED (issue #1678). Without --wait, kyle-lock
    # retries an unavailable authority forever: the gate never starts, never
    # fails and says nothing after one log line, which reads exactly like a slow
    # suite. kyle-lock has ONE deadline covering queued, frozen and unavailable,
    # so this bound covers a real queue too; the default sits well above a
    # normal full-suite queue. There is no unbounded setting. Read only here,
    # inside the admission-on path: the variable is inert everywhere else.
    _coordination_wait="${CPP_KYLE_LOCK_WAIT_SECONDS:-3600}"
    if [[ ! "$_coordination_wait" =~ ^[1-9][0-9]{0,8}$ ]]; then
        echo "FLOW_FINISH_GATE: fail (coordination wait bound invalid: CPP_KYLE_LOCK_WAIT_SECONDS must be a positive whole number of seconds)"
        gate_exit fail
    fi
    # THE LEASE SAYS WHAT IT IS FOR (issue #1828). Every host-side CPP gate
    # runs under one shared service principal, so without these a queued or
    # stuck gate shows in `kyle-lock status full-suite` as issue null, pr null,
    # purpose "" - indistinguishable from every other. Each part is DERIVED or
    # left out, never guessed: --issue and --pr are integers to the client, so
    # only an all-digit value is passed. The repository is the last two path
    # segments of origin's URL (never the whole URL, which can carry a
    # credential), else the checkout's own directory name.
    _coordination_identity=()
    _coordination_purpose="cpp finish gate:"
    if git rev-parse --git-dir >/dev/null 2>&1; then
        _coordination_repo=""
        _coordination_origin="$(git remote get-url origin 2>/dev/null)"
        if [[ "$_coordination_origin" =~ ([A-Za-z0-9._-]+)/([A-Za-z0-9._-]+)/?$ ]]; then
            _coordination_repo="${BASH_REMATCH[1]}/${BASH_REMATCH[2]%.git}"
        fi
        # The host the PR lookup asks (issue #1831, counter-model review): `-R
        # owner/repo` alone asks gh's DEFAULT host, so an enterprise checkout
        # would be answered by a same-named repository elsewhere. Only the host
        # is taken - never userinfo, which can carry a credential - and only from
        # an scp-like (`user@host:owner/repo`) or URL (`scheme://[user@]host/`)
        # origin. A URL naming a PORT gets no host either (pass 2): `-R host/...`
        # cannot carry one, and the default port may serve a different server.
        # No host, no lookup.
        _coordination_host=""
        if [[ "$_coordination_origin" =~ ^[A-Za-z0-9._-]+@([A-Za-z0-9.-]+):[^/] ]]; then
            _coordination_host="${BASH_REMATCH[1]}"
        elif [[ "$_coordination_origin" =~ ^[A-Za-z][A-Za-z0-9+.-]*://([^/@]*@)?([A-Za-z0-9.-]+)/ ]]; then
            _coordination_host="${BASH_REMATCH[2]}"
        fi
        if [[ -z "$_coordination_repo" ]]; then
            _coordination_common="$(git rev-parse --path-format=absolute --git-common-dir 2>/dev/null)"
            [[ -z "$_coordination_common" ]] || _coordination_repo="$(basename -- "$(dirname -- "$_coordination_common")")"
        fi
        _coordination_branch="$(git symbolic-ref --short -q HEAD 2>/dev/null)"
        _coordination_sha="$(git rev-parse --short HEAD 2>/dev/null)"
        # Kyle refuses a purpose over 300 characters (core/coordination_http.py),
        # and a refused acquire would fail the gate before any work. The branch
        # is the one unbounded part, so it gives way first; repository and sha
        # stay. Lengths are BYTES whatever the locale (never fewer than Kyle's
        # characters), and only plain ASCII is ever cut: under LC_ALL=C bash
        # slices bytes, and a cut through a multi-byte character hands Kyle
        # invalid text. A part that would need such a cut is left out instead.
        _coordination_bytes() { ( LC_ALL=C; printf '%s' "${#1}" ); }
        _coordination_ascii() { ( LC_ALL=C; [[ "$1" =~ ^[\ -~]*$ ]] ); }
        _coordination_room=$(( 300 - $(_coordination_bytes "$_coordination_purpose") \
            - $(_coordination_bytes "$_coordination_repo") - $(_coordination_bytes "$_coordination_sha") - 3 ))
        _coordination_label="$_coordination_branch"
        if (( $(_coordination_bytes "$_coordination_branch") > _coordination_room )); then
            _coordination_label=""
            if _coordination_ascii "$_coordination_branch" && (( _coordination_room > 3 )); then
                _coordination_label="${_coordination_branch:0:$(( _coordination_room - 3 ))}..."
            fi
        fi
        for _coordination_part in "$_coordination_repo" "$_coordination_label" "$_coordination_sha"; do
            [[ -z "$_coordination_part" ]] || _coordination_purpose+=" $_coordination_part"
        done
        # Last resort, for a repository name no budget fits: cut it only if it
        # is ASCII, else keep just the sha.
        if (( $(_coordination_bytes "$_coordination_purpose") > 300 )); then
            if _coordination_ascii "$_coordination_purpose"; then
                _coordination_purpose="${_coordination_purpose:0:300}"
            else
                _coordination_purpose="cpp finish gate: $_coordination_sha"
            fi
        fi
        if [[ "$_coordination_branch" =~ ^issue-([0-9]{1,9})(-|$) ]]; then
            _coordination_identity+=(--issue "${BASH_REMATCH[1]}")
        fi
        # The PR lookup is the one network call; it is bounded and optional.
        # It asks for PRs whose HEAD BRANCH is this one (issue #1831): `gh pr
        # view <branch>` reads an all-digit branch such as `123` as PR #123.
        # A number is passed only when exactly one open PR answers, its head is
        # this branch, and it is not from a fork; anything else is left out.
        if [[ -n "$_coordination_branch" && -n "$_coordination_host" && "$_coordination_repo" == */* ]] \
            && command -v gh >/dev/null 2>&1 && command -v timeout >/dev/null 2>&1; then
            # Output is read only when the bounded call SUCCEEDED (pass 2): a gh
            # that printed one row and then failed, or was cut off by the
            # timeout, has not answered "exactly one".
            _coordination_prs="$(timeout 15 gh pr list -R "$_coordination_host/$_coordination_repo" \
                --head "$_coordination_branch" --state open \
                --json number,headRefName,isCrossRepository \
                --jq '.[] | "\(.number)\t\(.isCrossRepository)\t\(.headRefName)"' 2>/dev/null)" \
                || _coordination_prs=""
            _coordination_pr=""
            if [[ -n "$_coordination_prs" && "$_coordination_prs" != *$'\n'* ]]; then
                # Split by expansion, never a whitespace-IFS read (#698/#700):
                # a tab IFS collapses empty fields and shifts the rest.
                _coordination_pr_number="${_coordination_prs%%$'\t'*}"
                _coordination_pr_rest="${_coordination_prs#*$'\t'}"
                _coordination_pr_fork="${_coordination_pr_rest%%$'\t'*}"
                _coordination_pr_head="${_coordination_pr_rest#*$'\t'}"
                if [[ "$_coordination_pr_fork" == "false" \
                    && "$_coordination_pr_head" == "$_coordination_branch" ]]; then
                    _coordination_pr="$_coordination_pr_number"
                fi
            fi
            [[ ! "$_coordination_pr" =~ ^[1-9][0-9]{0,8}$ ]] \
                || _coordination_identity+=(--pr "$_coordination_pr")
        fi
    fi
    _coordination_identity+=(--purpose "$_coordination_purpose")
    # The authority configuration belongs to the supervisor. Test commands
    # must not inherit its credentials.
    #
    # The supervisor's own codes overlap the gate's (refused 3 is warn here,
    # usage 2 is usage), so its exit code alone cannot say whether the gate ran
    # or what it decided. The continued gate records its status in a file, and
    # its verdict line is held back from stdout: only a matching pair is the
    # gate's verdict, so a lease lost after a green gate prints one fail, never
    # an ok followed by a fail. This process writes the one exit line.
    "$_coordination_bin" run full-suite --wait "$_coordination_wait" "${_coordination_identity[@]}" -- env \
        -u KYLE_LOCK_URL -u KYLE_LOCK_TOKEN -u KYLE_LOCK_TOKEN_FILE \
        CPP_KYLE_FULL_SUITE_ACTIVE=1 CPP_FLOW_FINISH_GATE_STATUS_FILE="$_coordination_status" \
        bash "${BASH_SOURCE[0]}" "${COORDINATION_ORIGINAL_ARGS[@]}" \
        | while IFS= read -r _coordination_line || [[ -n "$_coordination_line" ]]; do
            if [[ "$_coordination_line" == "FLOW_FINISH_GATE: "* ]]; then
                printf '%s\n' "$_coordination_line" 2>/dev/null >> "$_coordination_verdict"
            else
                # The supervisor's own JSON answer, kept so an unavailable
                # ending can name the authority's code. Still printed.
                [[ "$_coordination_line" != "{"* ]] \
                    || printf '%s\n' "$_coordination_line" 2>/dev/null > "$_coordination_answer"
                printf '%s\n' "$_coordination_line"
            fi
        done
    _coordination_rc=${PIPESTATUS[0]}
    _coordination_gate_rc="$(cat -- "$_coordination_status" 2>/dev/null)"
    _coordination_held="$(cat -- "$_coordination_verdict" 2>/dev/null)"
    _coordination_last="$(cat -- "$_coordination_answer" 2>/dev/null)"
    rm -rf -- "$_coordination_tmp"
    _coordination_tmp=""
    if [[ "$_coordination_gate_rc" =~ ^[0-9]+$ ]]; then
        if [[ "$_coordination_gate_rc" == "$_coordination_rc" ]]; then
            [[ -z "$_coordination_held" ]] || printf '%s\n' "$_coordination_held"
            exit "$_coordination_rc"
        fi
        echo "FLOW_FINISH_GATE: fail (coordination supervisor exited $_coordination_rc after the gate exited $_coordination_gate_rc: lease lost or stop unconfirmed)"
        gate_exit fail
    fi
    # No recorded status is refused, queued, frozen, unavailable or usage before
    # the gate started - or a gate killed outright. It never reads as a pass.
    if [[ "$_coordination_rc" == 75 ]]; then
        # kyle-lock's unavailable (issue #1678): no grant arrived inside the
        # bound, or the authority's answer was unusable. Name its code when it
        # gave one. The bound is an upper limit, not a measured wait.
        _coordination_code="exit 75"
        if [[ "$_coordination_last" =~ \"code\"[[:space:]]*:[[:space:]]*\"([A-Za-z0-9_.-]{1,64})\" ]]; then
            _coordination_code="${BASH_REMATCH[1]}"
        fi
        echo "FLOW_FINISH_GATE: fail (coordination unavailable: $_coordination_code; no grant within ${_coordination_wait}s, no gate work started)"
        gate_exit fail
    fi
    # kyle-lock's `run` returns its LAST answer's code when --wait expires
    # (issue #1828, measured on Kyle prod 2026-11-13: a --wait 60 left queued
    # exits 10). So a real queue timeout is 10 or 11, not 75. The code alone
    # does not name the state: kyle-lock's STATE_EXIT maps BOTH queued and
    # blocked to 10 (frozen is 11), and a blocked answer returns at once rather
    # than at the bound. So the state comes from the answer it printed last;
    # only without one does the code speak, and then only as far as it can.
    # "Within" is the bound, an upper limit, not a measured wait.
    if [[ "$_coordination_rc" == 10 || "$_coordination_rc" == 11 ]]; then
        _coordination_state="queued or blocked"
        [[ "$_coordination_rc" == 10 ]] || _coordination_state="frozen"
        if [[ "$_coordination_last" =~ \"state\"[[:space:]]*:[[:space:]]*\"([A-Za-z0-9_.-]{1,64})\" ]]; then
            _coordination_state="${BASH_REMATCH[1]}"
        fi
        echo "FLOW_FINISH_GATE: fail (coordination not granted: no grant within ${_coordination_wait}s, last state $_coordination_state (kyle-lock exit $_coordination_rc), no gate work started)"
        gate_exit fail
    fi
    echo "FLOW_FINISH_GATE: fail (coordination supervisor exited $_coordination_rc and the gate recorded no status)"
    gate_exit fail
fi
# The scratch root and free-space floor (issue #2048, scripts/gate-tmp.sh). Here,
# after admission, because only the gate that runs the work owns the root: the
# coordination parent never reaches this line, and under coordination this is
# the lease-granted continuation, so a refusal releases the lease at once.
# --enrolment-only runs no tests and creates nothing.
if [[ "$MODE" == "gate" ]]; then
    if [[ -z "$_gate_tmp_lib" ]]; then
        echo "flow-finish-gate: gate-tmp.sh is missing or incomplete beside gate-lib.sh in $_gate_lib_dir; refusing to run the gate (re-run /flow:repair)." >&2
        echo "FLOW_FINISH_GATE: fail (tmp root: gate-tmp.sh missing beside the gate; no gate work started)"
        gate_exit fail
    fi
    if ! gate_tmp_begin; then
        echo "FLOW_FINISH_GATE: fail ($(gate_tmp_refusal); no gate work started)"
        gate_exit fail
    fi
fi
if [[ -n "$EVIDENCE_SKILL" ]]; then
    if [[ ! "$EVIDENCE_SKILL" =~ ^[a-z0-9][a-z0-9-]{0,63}$ ]]; then
        echo "flow-finish-gate: --evidence takes a skill name like flow-check" >&2
        gate_exit usage
    fi
    export CPP_EXECUTION_EVIDENCE="$EVIDENCE_SKILL"
fi

#: --- Counter-model enrolment (issue #1171) ---------------------------------
#: NEGATIVE-CONTROL: controls/counter-model-enrolment
#: NEGATIVE-CONTROL: controls/counter-model-enrolment-ci
#: NEGATIVE-CONTROL: controls/counter-model-enrolment-selection
#:
#: WHAT THIS EXISTS FOR. `counter-model-uniformity-check.py` reads the receipts
#: that EXIST. A review that never ran writes no receipt and simply shrinks the
#: population, so a SKIPPED review and a CLEAN one are the same bytes to every
#: instrument here. Measured on #1152 and #1163: both merged green with no
#: receipt, both later found to carry a HIGH. There was no per-issue enrolment -
#: nothing ever said "this issue owes a review", so nothing could say one was
#: missing. This makes absence REPRESENTABLE: every finish-mode run emits a
#: counter-model line, and no line reds the gate.
#:
#: WHY IT LIVES IN `verdict()`. Every one of the 25 verdict call sites in this
#: file is immediately followed by `exit`, so this is the one choke point a pass
#: verdict cannot get past. Enforcing at the two `verdict ok` sites instead
#: would leave `warn` and `skipped` - both of which PROCEED to a commit and a PR
#: - able to ship with no review recorded. The terminality this relies on is
#: pinned by tests/test_flow_finish_gate.py::test_every_verdict_call_is_terminal,
#: which fails if a later edit adds a verdict call that falls through.
#:
#: THE MATCH IS BY ANCESTRY, AND ANCESTRY IS NOT IDENTITY. A receipt satisfies
#: this run when its recorded `head` is the current HEAD *or an ancestor of it*.
#: So a review taken earlier on this branch still counts, and COMMITS MADE AFTER
#: THE REVIEW STILL PASS. That is a real weakening and it is written here rather
#: than only in the PR, because this comment is where the next reader meets it.
#: Strict head EQUALITY was the first design and it is unimplementable on this
#: flow: auto.md writes the receipt at :940, runs this gate at :1021, COMMITS at
#: :1097, merges origin/main at :1230 and re-runs this gate at :1240 - so
#: equality passes at :1021 and reds at :1240 on every run that reaches Step 6
#: behind main, holding a perfectly valid review. Whether a review COVERED the
#: final diff is a different instrument's subject (#1082), not this one's.
#: An ancestor receipt can therefore describe a review that never saw the code
#: that merges; no instrument here says so.
#: A tree signature is the honest tighter thing and is deliberately NOT done
#: here - it is a separate decision under ADR 0009 oscillation control.
#:
#: SCOPED TO THE BRANCH SIDE, DELIBERATELY. This runs at Step 5 and Step 6,
#: where the branch commits are still reachable. DO NOT extend this check to
#: main after a merge: CPP squash-merges, so the branch commits never land and
#: `--is-ancestor` answers NO for every one of them - a main-side copy of this
#: check would red every merged PR in the repository. Pinned by
#: controls/counter-model-enrolment case `bad-squash-merged-main-side`.
CM_ENROLMENT_ENFORCE=0
CM_ENROLMENT_STATE=unevaluated
CM_ENROLMENT_LINE="unevaluated"

pre_review_negative_controls_check() {
    local root checker="" cand ctrl failed="" ran="" base_note="" adopted="0" line
    local _gate_real_dir="" _census_helper="" _receipt_helper="" _ctrl_home=""
    local -a controls=()
    root=$(git rev-parse --show-toplevel 2>/dev/null) || root="$PWD"
    if ! command -v python3 >/dev/null 2>&1; then
        local _has_adopt=0
        if [[ -e "$root/controls/census.md" || -L "$root/controls/census.md" \
            || -e "$root/docs/decisions/0008-instrument-negative-control-bound.md" \
            || -L "$root/docs/decisions/0008-instrument-negative-control-bound.md" ]]; then
            _has_adopt=1
        else
            local _p
            for _p in "$root"/docs/decisions/*negative-control*.md "$root"/docs/adr/*negative-control*.md "$root"/controls/*/control.json; do
                if [[ -e "$_p" || -L "$_p" ]]; then
                    _has_adopt=1
                    break
                fi
            done
        fi
        if [[ "$_has_adopt" -eq 1 ]]; then
            echo "flow-finish-gate: python3 is required to run CPP negative controls in --pre-review mode" >&2
            echo "FLOW_FINISH_GATE_PRE_REVIEW_CONTROLS: fail (python3 unavailable)"
            echo "FLOW_FINISH_GATE: fail (pre-review negative controls: python3 unavailable)"
            gate_exit fail
        fi
        echo "FLOW_FINISH_GATE_PRE_REVIEW_CONTROLS: not-applicable (python3 unavailable and no adoption manifest)"
        return 0
    fi
    # Resolve trusted CPP helpers FIRST (never from the consumer target repo's
    # own scripts/ tree), requiring the check-negative-controls.py +
    # instrument-census-check.py sibling pair so bundled Codex skills stay complete.
    _gate_real_dir=$(python3 -I -B -c 'import os,sys; print(os.path.dirname(os.path.realpath(sys.argv[1])))' "${BASH_SOURCE[0]}" 2>/dev/null) || _gate_real_dir="$_gate_lib_dir"
    for cand in \
        "${_gate_real_dir:+$_gate_real_dir/check-negative-controls.py}" \
        "${CLAUDE_PLUGIN_ROOT:+$CLAUDE_PLUGIN_ROOT/scripts/check-negative-controls.py}" \
        "${CPP_DIR:+$CPP_DIR/scripts/check-negative-controls.py}"; do
        [[ -n "$cand" ]] || continue
        local _cand_census=""
        if [[ -n "$_gate_real_dir" && "$cand" == "$_gate_real_dir/check-negative-controls.py" ]]; then
            _cand_census="$_gate_real_dir/instrument-census-check.py"
        elif [[ -n "${CLAUDE_PLUGIN_ROOT:-}" && "$cand" == "$CLAUDE_PLUGIN_ROOT/scripts/check-negative-controls.py" ]]; then
            _cand_census="$CLAUDE_PLUGIN_ROOT/scripts/instrument-census-check.py"
        elif [[ -n "$CPP_DIR" && "$cand" == "$CPP_DIR/scripts/check-negative-controls.py" ]]; then
            _cand_census="$CPP_DIR/scripts/instrument-census-check.py"
        else
            _cand_census="${cand%/*}/instrument-census-check.py"
        fi
        if [[ -f "$cand" && ! -L "$cand" && -f "$_cand_census" && ! -L "$_cand_census" ]]; then
            checker="$cand"
            _census_helper="$_cand_census"
            break
        fi
    done
    for cand in \
        "${CM_RECEIPT_HELPER:-}" \
        "${_gate_real_dir:+$_gate_real_dir/counter-model-receipt.py}" \
        "${CLAUDE_PLUGIN_ROOT:+$CLAUDE_PLUGIN_ROOT/scripts/counter-model-receipt.py}" \
        "${CPP_DIR:+$CPP_DIR/scripts/counter-model-receipt.py}"; do
        [[ -n "$cand" ]] || continue
        if [[ -f "$cand" && ! -L "$cand" && -d "${cand%/*}/../lib/counter_model" ]]; then
            _receipt_helper="$cand"
            break
        fi
    done
    local discovered
    if ! discovered=$(python3 -I -B - "$root" "$_census_helper" "$_receipt_helper" <<'PYEOF'
import fnmatch
import importlib.util
import json
import pathlib
import posixpath
import re
import subprocess
import sys

root = pathlib.Path(sys.argv[1]).resolve()
census_helper_path = sys.argv[2]
receipt_helper_path = sys.argv[3]

reg_re = re.compile(r"^#:?\s*NEGATIVE-CONTROL:\s*(?P<path>\S+)\s*$", re.MULTILINE)
ctrl_re = re.compile(r"^controls/[A-Za-z0-9._-]+$")

# Defaults mirror scripts/instrument-census-check.py; overridden directly from
# the trusted sibling module whenever present so rules stay single-sourced.
CENSUS_REL = "controls/census.md"
ADR_REL = "docs/decisions/0008-instrument-negative-control-bound.md"
ADR_CANDIDATE_GLOBS = (
    "docs/decisions/*negative-control*.md",
    "docs/adr/*negative-control*.md",
)
_CENSUS_ROW_RE = re.compile(r"^\|\s*\d+\s*\|")
_CENSUS_HEADER_RE = re.compile(r"^\|\s*#\s*\|\s*instrument\s*\|\s*verdict\b", re.IGNORECASE)
_COMMENT_LINE_RE = re.compile(r"^[ \t]*<!--(?:(?!-->).)*-->[ \t]*$\n?", re.MULTILINE | re.DOTALL)
_COMMENT_RE = re.compile(r"<!--.*?-->", re.DOTALL)
_FENCE_RE = re.compile(r"^\s*(`{3,}|~{3,})\s*(.*)$")


def _fallback_census_rows(text: str) -> list[str]:
    out: list[str] = []
    fence: str | None = None
    for line in text.splitlines():
        m = _FENCE_RE.match(line)
        if fence is None:
            if m:
                fence = m.group(1)
            else:
                out.append(line)
            continue
        if m and m.group(1)[0] == fence[0] and len(m.group(1)) >= len(fence) and not m.group(2).strip():
            fence = None
    cleaned = _COMMENT_RE.sub("", _COMMENT_LINE_RE.sub("", "\n".join(out)))
    rows: list[str] = []
    inside = False
    for line in cleaned.splitlines():
        if _CENSUS_HEADER_RE.match(line):
            inside = True
            continue
        if not inside:
            continue
        if not line.startswith("|"):
            inside = False
            continue
        if _CENSUS_ROW_RE.match(line):
            rows.append(line)
    return rows


census_rows_fn = _fallback_census_rows
if census_helper_path:
    try:
        spec = importlib.util.spec_from_file_location("_cpp_census_helper", census_helper_path)
        if spec is not None and spec.loader is not None:
            mod = importlib.util.module_from_spec(spec)
            spec.loader.exec_module(mod)
            CENSUS_REL = getattr(mod, "CENSUS_REL", CENSUS_REL)
            ADR_REL = getattr(mod, "ADR_REL", ADR_REL)
            ADR_CANDIDATE_GLOBS = tuple(getattr(mod, "ADR_CANDIDATE_GLOBS", ADR_CANDIDATE_GLOBS))
            census_rows_fn = getattr(mod, "census_rows", census_rows_fn)
    except Exception as exc:
        print(f"failed to load trusted census helper {census_helper_path}: {exc}", file=sys.stderr)
        raise SystemExit(1)

receipt_resolve_fn = None
receipt_unknown_exc: type[BaseException] = RuntimeError
if receipt_helper_path:
    try:
        spec = importlib.util.spec_from_file_location("_cpp_receipt_helper", receipt_helper_path)
        if spec is not None and spec.loader is not None:
            rmod = importlib.util.module_from_spec(spec)
            spec.loader.exec_module(rmod)
            receipt_resolve_fn = getattr(rmod, "_resolve_authoritative_default_ref", None)
            receipt_unknown_exc = getattr(rmod, "EvidenceUnknown", RuntimeError)
    except Exception as exc:
        print(f"failed to load trusted receipt helper {receipt_helper_path}: {exc}", file=sys.stderr)
        raise SystemExit(1)


def git(*args: str) -> subprocess.CompletedProcess[bytes]:
    return subprocess.run(
        ["git", "-C", str(root), *args],
        capture_output=True,
        check=False,
    )


def git_offline(*args: str) -> subprocess.CompletedProcess[bytes]:
    return subprocess.run(
        ["git", "-c", "protocol.allow=never", "-C", str(root), *args],
        capture_output=True,
        check=False,
    )


def extract_markers(text: str, label: str) -> set[str]:
    found: set[str] = set()
    for m in reg_re.finditer(text):
        target_ctrl = m.group("path")
        if not ctrl_re.fullmatch(target_ctrl) or target_ctrl in ("controls/.", "controls/.."):
            print(f"invalid NEGATIVE-CONTROL path in {label}: {target_ctrl}", file=sys.stderr)
            raise SystemExit(1)
        found.add(target_ctrl)
    return found


def base_ls_tree(base_sha: str, *paths: str) -> list[tuple[str, str, str]]:
    if not base_sha:
        return []
    res = git_offline("ls-tree", "-z", base_sha, "--", *paths)
    if res.returncode != 0:
        err = res.stderr.decode("utf-8", "replace").strip()
        print(f"failed to inspect base tree {base_sha[:12]}: {err or 'git ls-tree failed'}", file=sys.stderr)
        raise SystemExit(1)
    entries: list[tuple[str, str, str]] = []
    for raw in res.stdout.split(b"\0"):
        if not raw:
            continue
        meta, _, rel = raw.partition(b"\t")
        parts = meta.decode("utf-8", "replace").split()
        if len(parts) >= 2 and rel:
            entries.append((parts[0], parts[1], rel.decode("utf-8", "surrogateescape")))
    return entries


def base_has_file(base_sha: str, rel: str) -> bool:
    return any(obj_type == "blob" and path == rel for _mode, obj_type, path in base_ls_tree(base_sha, rel))


def read_base_file(base_sha: str, rel: str) -> str | None:
    if not base_has_file(base_sha, rel):
        return None
    res = git_offline("show", f"{base_sha}:{rel}")
    if res.returncode != 0:
        print(f"cannot read historical {rel} at {base_sha[:12]}", file=sys.stderr)
        raise SystemExit(1)
    return res.stdout.decode("utf-8", errors="replace")


def resolve_base_census(base_sha: str) -> str | None:
    """Resolve the authoritative census path at `base_sha` using the same rules
    as scripts/instrument-census-check.py::resolve_adr, failing closed on
    symlinks or ambiguous multiple ADR candidates."""
    for fixed in (CENSUS_REL, ADR_REL):
        entries = base_ls_tree(base_sha, fixed)
        if entries:
            mode, obj_type, _ = entries[0]
            if mode == "120000" or obj_type != "blob":
                print(f"unsafe census entry in base tree {base_sha[:12]}: {fixed} (mode {mode})", file=sys.stderr)
                raise SystemExit(1)
            return fixed
    # Check candidate parent dirs for symlinks in base tree.
    for parent in ("docs", "docs/decisions", "docs/adr"):
        for mode, _obj_type, path in base_ls_tree(base_sha, parent):
            if path == parent and mode == "120000":
                print(f"unsafe symlink directory in base tree {base_sha[:12]}: {parent}", file=sys.stderr)
                raise SystemExit(1)
    matches: list[str] = []
    for pattern in ADR_CANDIDATE_GLOBS:
        parent_dir = posixpath.dirname(pattern)
        name_glob = posixpath.basename(pattern)
        for mode, obj_type, path in base_ls_tree(base_sha, f"{parent_dir}/"):
            if posixpath.dirname(path) != parent_dir:
                continue
            if not fnmatch.fnmatch(posixpath.basename(path), name_glob):
                continue
            if mode == "120000" or obj_type != "blob":
                print(f"unsafe census ADR candidate in base tree {base_sha[:12]}: {path} (mode {mode})", file=sys.stderr)
                raise SystemExit(1)
            matches.append(path)
    unique = sorted(set(matches))
    if len(unique) > 1:
        print(
            f"ambiguous negative-control ADR candidates in base tree {base_sha[:12]}: {', '.join(unique)}",
            file=sys.stderr,
        )
        raise SystemExit(1)
    return unique[0] if len(unique) == 1 else None


def disk_has_adoption_evidence() -> bool:
    for fixed in (CENSUS_REL, ADR_REL):
        p = root / fixed
        if p.exists() or p.is_symlink():
            return True
    for pattern in ADR_CANDIDATE_GLOBS:
        parent = root / posixpath.dirname(pattern)
        if parent.is_symlink():
            return True
        if parent.is_dir():
            for cand in parent.iterdir():
                if fnmatch.fnmatch(cand.name, posixpath.basename(pattern)):
                    return True
    controls_p = root / "controls"
    if controls_p.is_dir() and not controls_p.is_symlink():
        for mf in controls_p.glob("*/control.json"):
            if mf.exists() or mf.is_symlink():
                return True
    return False


def history_has_adoption_evidence() -> bool:
    pathspecs = [
        CENSUS_REL,
        ADR_REL,
        *(f":(glob){pat}" for pat in ADR_CANDIDATE_GLOBS),
        ":(glob)controls/*/control.json",
    ]
    res = git_offline("log", "-n", "1", "--all", "--format=%H", "--", *pathspecs)
    if res.returncode != 0:
        # Cannot confirm absence of historical adoption -> treat as maybe adopted.
        return True
    return bool(res.stdout.strip())


def resolve_disk_census() -> str:
    """Resolve and validate the current working tree's authoritative census."""
    for parent in ("docs", "docs/decisions", "docs/adr"):
        if (root / parent).is_symlink():
            print(f"unsafe symlink directory in working tree: {parent}", file=sys.stderr)
            raise SystemExit(1)
    for fixed in (CENSUS_REL, ADR_REL):
        p = root / fixed
        if p.is_symlink():
            print(f"unsafe adoption manifest symlink: {fixed}", file=sys.stderr)
            raise SystemExit(1)
    if (root / CENSUS_REL).is_file():
        return CENSUS_REL
    if (root / ADR_REL).is_file():
        return ADR_REL
    matches: list[str] = []
    for pattern in ADR_CANDIDATE_GLOBS:
        parent_rel = posixpath.dirname(pattern)
        parent = root / parent_rel
        if not parent.is_dir():
            continue
        name_glob = posixpath.basename(pattern)
        for cand in sorted(parent.iterdir()):
            if not fnmatch.fnmatch(cand.name, name_glob):
                continue
            rel = f"{parent_rel}/{cand.name}"
            if cand.is_symlink():
                print(f"unsafe adoption manifest symlink: {rel}", file=sys.stderr)
                raise SystemExit(1)
            if cand.is_file():
                matches.append(rel)
    unique = sorted(set(matches))
    if len(unique) > 1:
        print(
            f"ambiguous negative-control ADR candidates in working tree: {', '.join(unique)}; refusing to pick one",
            file=sys.stderr,
        )
        raise SystemExit(1)
    if not unique:
        print("adopted repository removed its negative-control census document", file=sys.stderr)
        raise SystemExit(1)
    return unique[0]


def fallback_resolve_default_ref() -> str:
    """Offline fallback matching scripts/counter-model-receipt.py::_resolve_authoritative_default_ref."""
    allowed_names = ("main", "master")
    if git("config", "--local", "--get", "counterModel.defaultAuthorityFailed").stdout.decode("utf-8", "replace").strip().lower() == "true":
        raise RuntimeError("counterModel.defaultAuthorityFailed is set")
    sym = git("symbolic-ref", "--quiet", "refs/remotes/origin/HEAD")
    if sym.returncode not in (0, 1):
        raise RuntimeError("default-branch symbolic-ref could not be read")
    sym_ref = sym.stdout.decode("utf-8", "replace").strip() if sym.returncode == 0 else ""
    cfg_ref = git("config", "--local", "--get", "counterModel.verifiedDefaultRef").stdout.decode("utf-8", "replace").strip()
    cfg_oid = git("config", "--local", "--get", "counterModel.verifiedDefaultOid").stdout.decode("utf-8", "replace").strip()
    if cfg_ref or cfg_oid:
        if not cfg_ref or not cfg_oid:
            raise RuntimeError("incomplete counterModel.verifiedDefaultRef/verifiedDefaultOid metadata")
        if not re.fullmatch(r"[0-9a-f]{40}", cfg_oid):
            raise RuntimeError("configured counterModel.verifiedDefaultOid is not a 40-hex commit OID")
        if not cfg_ref.startswith("refs/remotes/origin/") or git("show-ref", "--verify", "--quiet", cfg_ref).returncode != 0:
            raise RuntimeError(f"configured counterModel.verifiedDefaultRef {cfg_ref!r} is not an existing origin tracking branch")
        if sym_ref and sym_ref != cfg_ref:
            raise RuntimeError(f"refs/remotes/origin/HEAD ({sym_ref}) disagrees with verified default branch ({cfg_ref})")
        actual_oid = git("rev-parse", "--verify", "--quiet", f"{cfg_ref}^{{commit}}").stdout.decode("utf-8", "replace").strip()
        if actual_oid != cfg_oid:
            raise RuntimeError(f"stale counterModel.verifiedDefaultOid ({cfg_oid}) for {cfg_ref} (actual {actual_oid})")
        return cfg_ref
    remote_res = git("for-each-ref", "--format=%(refname)", "refs/remotes/origin")
    if remote_res.returncode != 0:
        raise RuntimeError("remote default-branch references could not be read")
    remote_refs = [
        r.strip()
        for r in remote_res.stdout.decode("utf-8", "replace").splitlines()
        if r.strip() and r.strip() != "refs/remotes/origin/HEAD"
    ]
    allowed_remote = {f"refs/remotes/origin/{n}" for n in allowed_names}
    present_conv = [r for r in remote_refs if r in allowed_remote]
    if sym_ref:
        if not sym_ref.startswith("refs/remotes/origin/"):
            raise RuntimeError(f"refs/remotes/origin/HEAD -> {sym_ref} is outside refs/remotes/origin/")
        if git("rev-parse", "--verify", "--quiet", f"{sym_ref}^{{commit}}").returncode != 0:
            raise RuntimeError(f"refs/remotes/origin/HEAD -> {sym_ref} does not resolve to a commit")
        if sym_ref not in allowed_remote:
            raise RuntimeError(f"unverified refs/remotes/origin/HEAD ({sym_ref}) names a non-conventional branch")
        if len(present_conv) > 1:
            raise RuntimeError(f"unverified refs/remotes/origin/HEAD with competing conventional branches ({', '.join(present_conv)})")
        return sym_ref
    if remote_refs:
        if len(remote_refs) == 1 and remote_refs[0] in allowed_remote:
            return remote_refs[0]
        raise RuntimeError("ambiguous or unestablished remote default-branch candidates without refs/remotes/origin/HEAD: " + ", ".join(remote_refs))
    local_res = git("for-each-ref", "--format=%(refname)", "refs/heads")
    if local_res.returncode != 0:
        raise RuntimeError("local branch references could not be read")
    local_refs = [r.strip() for r in local_res.stdout.decode("utf-8", "replace").splitlines() if r.strip()]
    allowed_local = {f"refs/heads/{n}" for n in allowed_names}
    head_sym = git("symbolic-ref", "--quiet", "HEAD").stdout.decode("utf-8", "replace").strip()
    cand_locals = [r for r in local_refs if not (r == head_sym and r not in allowed_local)]
    if len(cand_locals) == 1 and cand_locals[0] in allowed_local:
        return cand_locals[0]
    raise RuntimeError("cannot determine authoritative default branch")


try:
    probe = git("rev-parse", "--is-inside-work-tree")
except FileNotFoundError:
    if disk_has_adoption_evidence():
        print("git is unavailable in a directory with negative-control adoption evidence", file=sys.stderr)
        raise SystemExit(1)
    print("ADOPTED:0")
    print("BASE_NOTE:not-a-git-repo")
    raise SystemExit(0)

if probe.returncode != 0:
    probe_err = probe.stderr.decode("utf-8", "replace").strip()
    if "not a git repository" in probe_err.lower():
        print("ADOPTED:0")
        print("BASE_NOTE:not-a-git-repo")
        raise SystemExit(0)
    print(f"git worktree probe failed: {probe_err or f'exit {probe.returncode}'}", file=sys.stderr)
    raise SystemExit(1)
if probe.stdout.decode("utf-8", "replace").strip() != "true":
    print("git worktree probe did not confirm an active work tree", file=sys.stderr)
    raise SystemExit(1)

head_ok = git("rev-parse", "--verify", "--quiet", "HEAD^{commit}").returncode == 0
cur_ref = git("symbolic-ref", "-q", "HEAD").stdout.decode("utf-8", "replace").strip()
shallow_res = git("rev-parse", "--is-shallow-repository")
if shallow_res.returncode != 0:
    print(f"git shallow check failed: {shallow_res.stderr.decode('utf-8', 'replace').strip()}", file=sys.stderr)
    raise SystemExit(1)
is_shallow = shallow_res.stdout.decode("utf-8", "replace").strip() == "true"

# Resolve comparison base first via the shared authority policy so adoption is
# established from a trusted default-branch commit rather than an unreviewed branch.
base_sha = ""
base_note = "unborn-head"
auth_error = ""
if head_ok:
    selected_ref = ""
    try:
        if receipt_resolve_fn is not None:
            selected_ref = receipt_resolve_fn(cwd=root, offline=True)
        else:
            selected_ref = fallback_resolve_default_ref()
    except (receipt_unknown_exc, RuntimeError) as exc:
        auth_error = str(exc)
    if not auth_error:
        # Approved pre-review difference: a single-branch checkout sitting on its
        # own local default branch with no remote tracking base has no independent
        # comparison base (merge-base(HEAD, HEAD) would hide branch commits and
        # let an unreviewed branch self-authorize).
        if cur_ref and selected_ref == cur_ref:
            auth_error = f"no independent comparison base (authoritative default ref {selected_ref} is the current branch)"
        else:
            mb = git_offline("merge-base", selected_ref, "HEAD")
            if mb.returncode == 0 and mb.stdout.strip():
                base_sha = mb.stdout.decode("utf-8", "replace").strip()
                base_note = f"merge-base ({selected_ref} {base_sha[:12]})"
            else:
                auth_error = f"cannot compute merge-base with {selected_ref} (shallow or unrelated history)"
else:
    if disk_has_adoption_evidence():
        auth_error = "unborn HEAD with negative-control adoption evidence on disk"

if auth_error:
    # Fail closed whenever adoption cannot be ruled out: any disk evidence,
    # truncated shallow history, or historical adoption commit prevents a
    # silent not-applicable verdict.
    if is_shallow or disk_has_adoption_evidence() or (head_ok and history_has_adoption_evidence()):
        print(auth_error, file=sys.stderr)
        raise SystemExit(1)
    print("ADOPTED:0")
    print("BASE_NOTE:unadopted")
    raise SystemExit(0)

# Trusted adoption boundary: adoption MUST be established in the comparison base
# commit so an unreviewed branch cannot self-authorize execution of its own
# control manifests, and deleting controls/ or census.md cannot silently disable
# control evaluation.
base_census_rel = resolve_base_census(base_sha) if base_sha else None
if base_census_rel is None:
    print("ADOPTED:0")
    print(f"BASE_NOTE:{base_note}")
    raise SystemExit(0)
base_census_text = read_base_file(base_sha, base_census_rel)
if base_census_text is None or not census_rows_fn(base_census_text):
    print(
        f"base census document ({base_census_rel} at {base_sha[:12]}) contains no parseable census rows",
        file=sys.stderr,
    )
    raise SystemExit(1)

# Repo IS adopted at base_sha: enforce non-symlink safety and authoritative
# census preservation (deleting controls/census.md while a prose-only ADR
# remains MUST fail closed).
controls_dir = root / "controls"
if controls_dir.is_symlink() or not controls_dir.is_dir():
    print("adopted repository removed or symlinked controls/ directory", file=sys.stderr)
    raise SystemExit(1)
cur_census_rel = resolve_disk_census()
if base_census_rel == CENSUS_REL and cur_census_rel != CENSUS_REL:
    print(
        f"adopted repository removed {CENSUS_REL} (falling back to {cur_census_rel} is not allowed)",
        file=sys.stderr,
    )
    raise SystemExit(1)
try:
    cur_census_text = (root / cur_census_rel).read_text(encoding="utf-8")
except (OSError, UnicodeDecodeError) as exc:
    print(f"unreadable adopted census document {cur_census_rel}: {exc}", file=sys.stderr)
    raise SystemExit(1)
if not census_rows_fn(cur_census_text):
    print(
        f"adopted census document ({cur_census_rel}) contains no parseable census rows",
        file=sys.stderr,
    )
    raise SystemExit(1)

changed: set[str] = set()


def add_z(proc: subprocess.CompletedProcess[bytes]) -> None:
    if proc.returncode != 0:
        raise RuntimeError(proc.stderr.decode("utf-8", "replace").strip() or "git diff failed")
    for raw in proc.stdout.split(b"\0"):
        if raw:
            changed.add(raw.decode("utf-8", "surrogateescape"))


if head_ok and base_sha:
    add_z(git_offline("-c", "core.quotePath=false", "diff", "--name-only", "--no-renames", "-z", base_sha, "HEAD"))
    add_z(git_offline("-c", "core.quotePath=false", "diff", "--name-only", "--no-renames", "-z", "HEAD"))
elif head_ok:
    add_z(git_offline("-c", "core.quotePath=false", "diff", "--name-only", "--no-renames", "-z", "HEAD"))
else:
    add_z(git_offline("-c", "core.quotePath=false", "diff", "--cached", "--name-only", "--no-renames", "-z"))
add_z(git_offline("-c", "core.quotePath=false", "ls-files", "--others", "--exclude-standard", "-z"))

# Build index of registered controls and their executable/dependency paths from
# structured control.json fields ONLY (never prose fields like _comment/limits/why).
registered_controls: set[str] = set()
manifest_deps: dict[str, set[tuple[str, str]]] = {}


def _collect_dep_paths(owner_dir: str, spec: dict[str, object]) -> set[tuple[str, str]]:
    raw_paths: list[str] = []
    inv = spec.get("invocation")
    if isinstance(inv, list):
        raw_paths.extend(tok for tok in inv if isinstance(tok, str))
    cases = spec.get("cases")
    if isinstance(cases, list):
        for item in cases:
            if isinstance(item, dict) and isinstance(item.get("input"), str):
                raw_paths.append(item["input"])
    anchors = spec.get("anchors")
    if isinstance(anchors, list):
        for item in anchors:
            if isinstance(item, dict) and isinstance(item.get("path"), str):
                raw_paths.append(item["path"])
    gate = spec.get("gate")
    if isinstance(gate, str):
        raw_paths.append(gate)
    elif isinstance(gate, dict) and isinstance(gate.get("file"), str):
        raw_paths.append(gate["file"])
    deps: set[tuple[str, str]] = set()
    for raw in raw_paths:
        if not raw or raw.startswith("-") or raw.startswith("{"):
            continue
        if raw.startswith("controls/"):
            norm = posixpath.normpath(raw)
        elif "/" in raw:
            norm = posixpath.normpath(f"controls/{owner_dir}/{raw}")
        else:
            continue
        nparts = pathlib.PurePosixPath(norm).parts
        if len(nparts) >= 3 and nparts[0] == "controls" and nparts[1] != owner_dir:
            deps.add((nparts[1], norm))
    return deps


for manifest_path in sorted(controls_dir.glob("*/control.json")):
    if manifest_path.is_symlink():
        print(f"unsafe control manifest symlink: {manifest_path}", file=sys.stderr)
        raise SystemExit(1)
    if manifest_path.is_file():
        owner_dir = manifest_path.parent.name
        cname = f"controls/{owner_dir}"
        registered_controls.add(cname)
        try:
            spec = json.loads(manifest_path.read_text(encoding="utf-8"))
        except (OSError, UnicodeDecodeError, ValueError) as exc:
            print(f"unreadable or invalid {manifest_path}: {exc}", file=sys.stderr)
            raise SystemExit(1)
        if not isinstance(spec, dict):
            print(f"invalid control manifest object: {manifest_path}", file=sys.stderr)
            raise SystemExit(1)
        manifest_deps[cname] = _collect_dep_paths(owner_dir, spec)

controls: set[str] = set()
for rel in sorted(changed):
    parts = pathlib.PurePosixPath(rel).parts
    if len(parts) >= 3 and parts[0] == "controls":
        support_dir = parts[1]
        ctrl_path = f"controls/{support_dir}"
        if not ctrl_re.fullmatch(ctrl_path) or ctrl_path in ("controls/.", "controls/.."):
            print(f"invalid control path: {rel}", file=sys.stderr)
            raise SystemExit(1)
        if ctrl_path in registered_controls or base_has_file(base_sha, f"{ctrl_path}/control.json"):
            controls.add(ctrl_path)
        # ALWAYS union consumer controls whose dependency fields reference this
        # support directory (even when support_dir itself has control.json, e.g.
        # controls/flow-finish-gate/run-case.sh serving six registrations).
        is_case_file = len(parts) >= 3 and parts[2] == "cases"
        for consumer_ctrl, deps in manifest_deps.items():
            for dep_dir, dep_path in deps:
                if dep_dir != support_dir:
                    continue
                if rel == dep_path or rel.startswith(dep_path + "/"):
                    controls.add(consumer_ctrl)
                    break
                if not is_case_file and not dep_path.startswith(f"controls/{support_dir}/cases/"):
                    controls.add(consumer_ctrl)
                    break
    in_scope = (
        rel == "Makefile"
        or (len(parts) >= 2 and parts[0] == "scripts")
        or (len(parts) >= 2 and parts[0] == "lib" and rel.endswith(".py"))
    )
    if not in_scope:
        continue
    p = root / rel
    if p.exists() and not p.is_symlink() and p.is_file():
        try:
            text = p.read_bytes().decode("utf-8", errors="replace")
        except OSError as exc:
            print(f"unreadable {rel}: {exc}", file=sys.stderr)
            raise SystemExit(1)
        controls.update(extract_markers(text, rel))
    prev_text = read_base_file(base_sha, rel)
    if prev_text is not None:
        controls.update(extract_markers(prev_text, f"{base_sha[:12]}:{rel}"))

print("ADOPTED:1")
print(f"BASE_NOTE:{base_note}")
for c in sorted(controls):
    print(f"CTRL:{c}")
PYEOF
    ); then
        echo "flow-finish-gate: failed to discover affected negative controls in --pre-review mode" >&2
        echo "FLOW_FINISH_GATE_PRE_REVIEW_CONTROLS: fail (discovery failed)"
        echo "FLOW_FINISH_GATE: fail (pre-review negative controls: discovery failed)"
        gate_exit fail
    fi
    while IFS= read -r line; do
        case "$line" in
            ADOPTED:*) adopted="${line#ADOPTED:}" ;;
            BASE_NOTE:*) base_note="${line#BASE_NOTE:}" ;;
            CTRL:*) controls+=("${line#CTRL:}") ;;
        esac
    done <<< "$discovered"
    if [[ "$adopted" != "1" ]]; then
        echo "FLOW_FINISH_GATE_PRE_REVIEW_CONTROLS: not-applicable (base branch has not adopted CPP negative controls)"
        return 0
    fi
    if [[ -n "$base_note" ]]; then
        echo "FLOW_FINISH_GATE_PRE_REVIEW_CONTROLS_BASE: $base_note"
    fi
    if [[ "${#controls[@]}" -eq 0 ]]; then
        echo "FLOW_FINISH_GATE_PRE_REVIEW_CONTROLS: none"
        return 0
    fi
    if [[ -z "$checker" ]]; then
        echo "flow-finish-gate: repository adopts CPP negative controls, but no complete trusted check-negative-controls.py + instrument-census-check.py pair is available" >&2
        echo "FLOW_FINISH_GATE_PRE_REVIEW_CONTROLS: fail (trusted checker unavailable)"
        echo "FLOW_FINISH_GATE: fail (pre-review negative controls: trusted checker unavailable)"
        gate_exit fail
    fi
    _ctrl_home=$(mktemp -d "${TMPDIR:-/tmp}/cpp-pre-review-home.XXXXXX") || {
        echo "flow-finish-gate: failed to create isolated HOME for --pre-review controls" >&2
        echo "FLOW_FINISH_GATE_PRE_REVIEW_CONTROLS: fail (isolated home unavailable)"
        echo "FLOW_FINISH_GATE: fail (pre-review negative controls: isolated home unavailable)"
        gate_exit fail
    }
    chmod 0700 "$_ctrl_home" || true
    for ctrl in "${controls[@]}"; do
        echo "flow-finish-gate: --pre-review running negative control '$ctrl'"
        ran="${ran:+$ran }$ctrl"
        if ! env -i \
            "PATH=$PATH" \
            "HOME=$_ctrl_home" \
            "TMPDIR=${TMPDIR:-/tmp}" \
            "LANG=C.UTF-8" \
            "LC_ALL=C.UTF-8" \
            python3 -I -B "$checker" --root "$root" --strict --control "$ctrl"; then
            failed="${failed:+$failed }$ctrl"
        fi
    done
    rm -rf -- "$_ctrl_home"
    if [[ -n "$failed" ]]; then
        echo "FLOW_FINISH_GATE_PRE_REVIEW_CONTROLS: fail ($failed)"
        echo "FLOW_FINISH_GATE: fail (pre-review negative controls: $failed)"
        gate_exit fail
    fi
    echo "FLOW_FINISH_GATE_PRE_REVIEW_CONTROLS: ok ($ran)"
}

verdict() {
    # A PASS verdict may not be printed while enrolment is unsatisfied. `ok`,
    # every `warn (...)` and `skipped` all PROCEED to a commit and a PR, so all
    # three are pass verdicts for this purpose. `fail` is left alone: a run that
    # is already red does not need a second reason, and rewriting its verdict
    # would hide the failure the developer actually has to fix.
    if [[ "$PRE_REVIEW" -eq 1 ]]; then
        case "$1" in
            ok|warn*|skipped)
                pre_review_negative_controls_check
                ;;
        esac
    fi
    if [[ "$CM_ENROLMENT_ENFORCE" -eq 1 ]]; then
        case "$1" in
            ok|warn*|skipped)
                case "$CM_ENROLMENT_STATE" in
                    # `undecidable` passes ONLY because the shallow cause was
                    # established above - never on exit 128 alone. It is never
                    # rendered as `ok` and never as a receipt id: the line says the
                    # decision was not made here, which is the whole point of
                    # letting it through.
                    receipt|escalated|skipped|not-enrolled|undecidable) ;;
                    *)
                        echo "flow-finish-gate: no counter-model review is recorded for this branch at this commit, so this gate cannot tell a review that found nothing from one that never ran (issue #1171)." >&2
                        echo "  Run the Step 5 counter-model review, or record an explicit skip with a committed reason:" >&2
                        echo "    python3 <cpp>/scripts/counter-model-receipt.py write --status skipped --reason <reason> --head \"\$(git rev-parse HEAD)\" ..." >&2
                        echo "FLOW_FINISH_GATE: fail (counter-model line $CM_ENROLMENT_STATE)"
                        gate_exit fail
                        ;;
                esac
                ;;
        esac
    fi
    # A gate that ran WITHOUT its scratch root (no python3, #2048) says so in
    # the verdict line itself, not only in an earlier line a reader may skip.
    local note=""
    ! declare -F gate_tmp_verdict_note >/dev/null 2>&1 || note="$(gate_tmp_verdict_note)"
    echo "FLOW_FINISH_GATE: $1$note"
}

# --- Locate the CPP checkout (same search the command docs use) -------------
if [[ -n "${FLOW_GATE_CPP_DIR+x}" ]]; then
    CPP_DIR="$FLOW_GATE_CPP_DIR"
else
    CPP_DIR=""
    for dir in "$HOME/Projects/claude-power-pack" /opt/claude-power-pack "$HOME/.claude-power-pack"; do
        if [[ -d "$dir" && -f "$dir/CLAUDE.md" ]]; then
            CPP_DIR="$dir"
            break
        fi
    done
fi

RUNNER_OK=0
if [[ -n "$CPP_DIR" ]] && command -v uv >/dev/null 2>&1; then
    RUNNER_OK=1
else
    REASON=$([[ -z "$CPP_DIR" ]] && echo "CPP checkout not found" || echo "uv not installed")
fi

# Select only CPP's outer interpreter. Do not export UV_PYTHON: the runner's
# child gates must retain the target's pin or the caller's explicit policy.
CPP_RUN=(env -u UV_PROJECT_ENVIRONMENT
    "CPP_RUNNER_TARGET_PATH=${PATH-}"
    "CPP_RUNNER_TARGET_PATH_PRESENT=${PATH+x}"
    "CPP_RUNNER_TARGET_UV_PROJECT_ENVIRONMENT=${UV_PROJECT_ENVIRONMENT-}"
    "CPP_RUNNER_TARGET_UV_PROJECT_ENVIRONMENT_PRESENT=${UV_PROJECT_ENVIRONMENT+x}"
    uv run --python 3.11 --no-python-downloads --project "$CPP_DIR" python -m lib.cicd)

# uv otherwise replaces an incompatible environment before it starts Python.
# Read both sources directly: asking uv would already have performed the repair.
cpp_environment_check() {
    local venv="$CPP_DIR/.venv" cfg_version python_version cfg_minor python_minor
    local cfg_versions="" candidate canonical cfg_canonical="" cfg_valid=1 marker probe=""
    [[ -e "$venv" || -L "$venv" ]] || return 0
    if [[ -f "$venv/pyvenv.cfg" && -r "$venv/pyvenv.cfg" && -x "$venv/bin/python" ]]; then
        cfg_versions=$(awk '/^[[:space:]]*(version|version_info)[[:space:]]*=/ {
            sub(/^[^=]*=[[:space:]]*/, ""); sub(/[[:space:]]*$/, ""); print
        }' "$venv/pyvenv.cfg") || cfg_versions=""
        marker="CPP_VENV_PROBE_${BASHPID:-$$}_${RANDOM}_${RANDOM}"
        # -S keeps site/.pth hooks out of the probe. On Python 3.11 it also
        # suppresses venv sys.prefix, so verify the invoked executable instead.
        probe=$("$venv/bin/python" -I -S -c '
import os, sys
if os.path.abspath(sys.executable) != os.path.abspath(sys.argv[2]):
    raise SystemExit(1)
print(sys.argv[1] + ":" + ".".join(map(str, sys.version_info[:3])))
' "$marker" "$venv/bin/python" 2>/dev/null) || probe=""
    fi
    cfg_version="${cfg_versions//$'\n'/, }"
    python_version=""
    if [[ -n "${marker:-}" && "$probe" == "$marker:"* ]]; then
        python_version="${probe#"$marker:"}"
    fi
    cfg_minor=""
    python_minor=""
    # virtualenv appends release metadata (for example 3.11.14.final.0). uv,
    # built against its minor-version Python link, may record only X.Y
    # (issue #1824): that is minor evidence alone, and every value's minor
    # must agree; full values must still agree with each other in full.
    local minor
    while IFS= read -r candidate; do
        if [[ "$candidate" =~ ^(([0-9]+\.[0-9]+)\.[0-9]+)(\.(alpha|beta|candidate|final)\.[0-9]+)?$ ]]; then
            minor="${BASH_REMATCH[2]}"
            canonical="${BASH_REMATCH[1]}${BASH_REMATCH[3]:-.final.0}"
            if [[ -n "$cfg_canonical" && "$canonical" != "$cfg_canonical" ]]; then
                cfg_valid=0
            fi
            cfg_canonical="$canonical"
        elif [[ "$candidate" =~ ^([0-9]+\.[0-9]+)$ ]]; then
            minor="${BASH_REMATCH[1]}"
        else
            cfg_valid=0
            continue
        fi
        if [[ -n "$cfg_minor" && "$minor" != "$cfg_minor" ]]; then
            cfg_valid=0
        fi
        cfg_minor="$minor"
    done <<< "$cfg_versions"
    if [[ "$python_version" =~ ^([0-9]+\.[0-9]+)\.[0-9]+$ ]]; then
        python_minor="${BASH_REMATCH[1]}"
    fi
    if [[ "$cfg_valid" != 1 || -z "$cfg_minor" || -z "$python_minor" || "$cfg_minor" != "$python_minor" ]]; then
        echo "FLOW_FINISH_GATE: fail (cpp-runtime-environment-unverified: $venv; pyvenv.cfg=${cfg_version:-unreadable}, bin/python=${python_version:-unavailable}; wanted Python 3.11)"
        gate_exit fail
    fi
    if [[ "$python_minor" != 3.11 ]]; then
        if [[ "${FLOW_GATE_REBUILD_CPP_VENV:-0}" == 1 ]]; then
            echo "flow-finish-gate: explicitly allowing CPP environment rebuild: found Python $python_version, wanted 3.11 ($venv)" >&2
        else
            echo "FLOW_FINISH_GATE: fail (cpp-runtime-environment-mismatch: found Python $python_version (pyvenv.cfg=$cfg_version), wanted Python 3.11; $venv preserved)"
            echo "Stop users of this environment, then explicitly sync it with Python 3.11 or set FLOW_GATE_REBUILD_CPP_VENV=1 for an intentional in-place rebuild." >&2
            printf '  uv sync --project %q --python 3.11 --no-python-downloads --extra dev\n' "$CPP_DIR" >&2
            gate_exit fail
        fi
    fi
}

# --- Advisory Makefile-completeness mode (/flow:check Step 5) ---------------
if [[ "$MODE" == "check-summary" ]]; then
    if [[ "$RUNNER_OK" -eq 0 ]]; then
        echo "NOTE: lib.cicd unavailable ($REASON); skipping Makefile completeness check." >&2
        verdict skipped
        gate_exit skipped
    fi
    if [[ ! -f Makefile ]]; then
        echo "NOTE: no Makefile here; skipping Makefile completeness check." >&2
        verdict skipped
        gate_exit skipped
    fi
    cpp_environment_check
    if PYTHONPATH="$CPP_DIR:${PYTHONPATH:-}" "${CPP_RUN[@]}" check --summary; then
        verdict ok
        gate_exit ok
    else
        verdict warn
        gate_exit warn
    fi
fi

# --- Evaluate counter-model enrolment (issue #1171) -------------------------
# THE PLACEMENT IS THE /flow:check EXCLUSION. Every branch of the check-summary
# block above exits, so check-summary mode never reaches this line and never has
# enrolment enforced. It must not: /flow:check Step 5 is an advisory
# Makefile-completeness read that produces no PR, so it has nothing to enrol, and
# a check that fired there would red a command with no way to satisfy it. Do not
# move this evaluation above that block. Pinned by the control case
# `good-check-summary-mode-not-enforced`.

cm_enrolment_evaluate() {
    local root receipts _cm_answer _cm_code
    local -a _cm_args=()
    # Bootstrap only: an unenrolled repository still works without Python.
    # No receipt is read here. All enrolled-repository decisions are Python's.
    root=$(git rev-parse --show-toplevel 2>/dev/null) || root="$PWD"
    receipts="$root/docs/measurements/counter-model"
    if [[ -L "$receipts" && ! -d "$receipts" ]]; then
        CM_ENROLMENT_STATE=unknown
        CM_ENROLMENT_LINE="unknown: the counter-model receipts path is a dangling symlink"
        return
    fi
    if [[ ! -d "$receipts" ]]; then
        CM_ENROLMENT_STATE=not-enrolled
        CM_ENROLMENT_LINE="not-enrolled: this repository carries no counter-model receipts directory"
        return
    fi
    if [[ -z "$CM_RECEIPT_HELPER" || ! -f "$CM_RECEIPT_HELPER" ]]; then
        CM_ENROLMENT_STATE=unknown
        CM_ENROLMENT_LINE="unknown: the receipt helper is missing, failed, or returned no declared enrolment answer"
        return
    fi
    [[ -n "$CM_BRANCH_OVERRIDE" ]] && _cm_args+=(--branch "$CM_BRANCH_OVERRIDE")
    _cm_answer=$(python3 "$CM_RECEIPT_HELPER" enrolment --root "$root" --mode "$MODE" "${_cm_args[@]}")
    _cm_code=$?
    # Fixed private codes only, never receipt fields. Zero is deliberately not
    # an answer: a missing, crashed or blind helper cannot establish enrolment.
    case "$_cm_code" in
        10) CM_ENROLMENT_STATE=receipt ;;
        11) CM_ENROLMENT_STATE=escalated ;;
        12) CM_ENROLMENT_STATE=skipped ;;
        13) CM_ENROLMENT_STATE=not-enrolled ;;
        14) CM_ENROLMENT_STATE=not-applicable ;;
        15) CM_ENROLMENT_STATE=missing ;;
        16) CM_ENROLMENT_STATE=unknown ;;
        17) CM_ENROLMENT_STATE=undecidable ;;
        18) CM_ENROLMENT_STATE=unresolvable ;;
        19) CM_ENROLMENT_STATE=receipt-without-scope ;;
        *) _cm_answer="" ;;
    esac
    if [[ "$_cm_answer" != "FLOW_FINISH_GATE_COUNTER_MODEL: "* || "$_cm_answer" == *$'\n'* ]]; then
        CM_ENROLMENT_STATE=unknown
        CM_ENROLMENT_LINE="unknown: the receipt helper is missing, failed, or returned no declared enrolment answer"
        return
    fi
    # Strip a fixed public marker, not a JSON field or a receipt-derived token.
    CM_ENROLMENT_LINE="${_cm_answer#FLOW_FINISH_GATE_COUNTER_MODEL: }"
    local _cm_declared=0
    case "$CM_ENROLMENT_STATE" in
        receipt-without-scope)
            case "$CM_ENROLMENT_LINE" in receipt:\ ?*|escalated:\ ?*|skipped:\ ?*) _cm_declared=1 ;; esac ;;
        undecidable)
            case "$CM_ENROLMENT_LINE" in "undecidable: "?*|"undecidable (shallow clone): "?*) _cm_declared=1 ;; esac ;;
        *) case "$CM_ENROLMENT_LINE" in "$CM_ENROLMENT_STATE: "?*) _cm_declared=1 ;; esac ;;
    esac
    if [[ "$_cm_declared" -ne 1 ]]; then
        CM_ENROLMENT_STATE=unknown
        CM_ENROLMENT_LINE="unknown: the receipt helper returned an answer inconsistent with its declared state"
    fi
}

# Resolve the receipt helper the same way every other flow helper resolves
# (#581/#590): stable path, then the plugin copy, then the CPP checkout.
# INJECTABLE, like FLOW_GATE_CPP_DIR above and for the same reason. The stable
# path is a SYMLINK into the primary checkout, so a run inside a worktree reads
# the primary checkout's helper, not the one under test - which makes a control
# case non-hermetic and silently scores the wrong copy. A case sets this to the
# copy it means (issue #1171).
if [[ -z "${CM_RECEIPT_HELPER:-}" ]]; then
    # SIBLING FIRST. A generated Codex skill ships this gate under its own
    # `scripts/` directory with no Claude install or CPP checkout beside it. And
    # the stable path is a SYMLINK into the PRIMARY checkout, so a gate running
    # from a worktree must validate against its own helper, not the primary's.
    _cm_self_dir="$(cd "$(dirname "${BASH_SOURCE[0]}")" 2>/dev/null && pwd)"
    CM_RECEIPT_HELPER="${_cm_self_dir}/counter-model-receipt.py"
    [[ -f "$CM_RECEIPT_HELPER" ]] || CM_RECEIPT_HELPER="$HOME/.claude/scripts/counter-model-receipt.py"
    [[ -f "$CM_RECEIPT_HELPER" ]] || CM_RECEIPT_HELPER="${CLAUDE_PLUGIN_ROOT:+$CLAUDE_PLUGIN_ROOT/scripts/counter-model-receipt.py}"
    [[ -f "$CM_RECEIPT_HELPER" ]] || CM_RECEIPT_HELPER="${CPP_DIR:+$CPP_DIR/scripts/counter-model-receipt.py}"
fi

# `--plan check` IS THE SECOND /flow:check EXCLUSION (issue #1366), for the
# reason the check-summary placement above gives: /flow:check produces no PR, so
# it has nothing to enrol and no way to satisfy the check. It routes its lint /
# test / typecheck through this helper only because the inline runner shape
# cannot be allowlisted (#613). The exclusion is the PLAN, not a flag, so the
# finish plan - the one that leads to a PR - stays enforced. Pinned by the control
# cases `good-plan-check-not-enforced` and `bad-explicit-plan-finish-no-receipt`.
if [[ "$PLAN" == "check" && "$MODE" != "enrolment" ]]; then
    CM_ENROLMENT_STATE=not-applicable
    CM_ENROLMENT_LINE="not-applicable: plan 'check' (/flow:check) produces no PR, so there is nothing to enrol"
elif [[ "$PRE_REVIEW" -eq 1 ]]; then
    CM_ENROLMENT_STATE=not-applicable
    CM_ENROLMENT_LINE="not-applicable: --pre-review runs deterministic gates before counter-model review"
else
    cm_enrolment_evaluate
    CM_ENROLMENT_ENFORCE=1
fi
# Emitted on EVERY finish-mode run, pass or fail, because the issue's fix shape
# is that the gate's own output carries the line - not that it carries one when
# something is wrong. A line that appears only on failure is a line no reader
# learns to look for.
echo "FLOW_FINISH_GATE_COUNTER_MODEL: $CM_ENROLMENT_LINE"

# --- Enrolment-only mode (issue #1452) --------------------------------------
# The check above runs only when someone runs THIS gate, and a pull request that
# never passed through it merged with no receipt and nothing noticed: 7 of the 40
# merged PRs before #1452. The CI pull_request step runs this mode, so the merge
# boundary itself carries the check - the same evaluation, not a second copy.
#
# UNDECIDABLE IS NOT A PASS HERE. The finish-mode verdict() lets it through
# because a finish run cannot do better on a shallow clone, and says so. This
# mode is the step whose whole job is to decide, so it exits with its own code,
# never ok: a CI step that passed whenever history was missing would be a check
# that cannot fail in the one place it runs. The step deepens the clone first.
if [[ "$MODE" == "enrolment" ]]; then
    case "$CM_ENROLMENT_STATE" in
        receipt|escalated|skipped)
            echo "FLOW_FINISH_GATE: ok"
            gate_exit ok
            ;;
        # NOT-ENROLLED IS A FAIL HERE (counter-model review pass 2, #1452). In
        # finish mode it lets other repositories through, which never ran a
        # review; this mode is invoked only where participation is REQUIRED, so
        # a PR that deleted the receipts directory must not pass by having done so.
        receipt-without-scope)
            echo "FLOW_FINISH_GATE: fail (counter-model line receipt-without-scope)"
            gate_exit fail
            ;;
        not-enrolled)
            echo "flow-finish-gate: --enrolment-only found no counter-model receipts directory; this mode runs where participation is required, so its absence is not a pass." >&2
            echo "FLOW_FINISH_GATE: fail (counter-model line $CM_ENROLMENT_STATE)"
            gate_exit fail
            ;;
        undecidable)
            echo "flow-finish-gate: the enrolment check could not decide (history is shallow or truncated here). Deepen the clone and re-run; this is not a pass." >&2
            echo "FLOW_FINISH_GATE: undecidable (counter-model line $CM_ENROLMENT_STATE)"
            gate_exit undecidable
            ;;
        *)
            echo "flow-finish-gate: this pull request carries no counter-model receipt for its branch at a commit reachable from its head (issue #1452)." >&2
            echo "  A review that ran: write its receipt (/flow:auto Step 5, item 1d) and commit it." >&2
            echo "  No review could run: commit an explicit skip, with a reason from the committed set:" >&2
            echo "    python3 scripts/counter-model-receipt.py write --status skipped --reason <codex-absent|reviewer-unavailable> --issue <N> --branch <branch> --head \"\$(git rev-parse HEAD)\"" >&2
            echo "FLOW_FINISH_GATE: fail (counter-model line $CM_ENROLMENT_STATE)"
            gate_exit fail
            ;;
    esac
fi

# --- Primary path: the deterministic runner ---------------------------------
# Pytest ids travel ONE PER LINE and are joined with spaces only for display:
# an id can contain a space, so a count of words is not a count of ids (issue
# #1728).
count_id_lines() { awk 'NF { n++ } END { print n + 0 }' <<< "$1"; }
join_id_lines() { awk 'NF { printf "%s%s", sep, $0; sep = " " }' <<< "$1"; }

# The elements of one top-level array-of-strings field in the runner's JSON,
# one per line (issue #1692: `gates`, `dropped_gates` and
# `subsumption_refusals` each carried their own copy of this reader). Matched
# by LAYOUT - the two-space indent json.dumps(indent=2) gives a top-level key -
# and by whole-line string comparison, so the inline empty form (`[]`) and
# `null` end the read on their own line instead of running on to the next `]`
# in the document.
runner_json_strings() {
    awk -v key="$1" '
        BEGIN { head = "  \"" key "\": " }
        $0 == head "[]" || $0 == head "[]," || $0 == head "null" || $0 == head "null," { exit }
        $0 == head "[" { in_array = 1; next }
        in_array && /^  \][,]?$/ { exit }
        in_array {
            v = $0
            sub(/^[[:space:]]*"/, "", v)
            sub(/",?$/, "", v)
            if (v != "") print v
        }
    ' "$RUNNER_JSON" 2>/dev/null
}

if [[ "$RUNNER_OK" -eq 1 ]]; then
    echo "flow-finish-gate: running deterministic gate (lib.cicd run --plan $PLAN, CPP at $CPP_DIR)"
    # Tee the runner's JSON (stdout) so the #621 qualification can be read back
    # while the user still sees it live; stderr - the per-step progress log -
    # streams straight through untouched.
    cpp_environment_check
    RUNNER_JSON=$(mktemp "${TMPDIR:-/tmp}/flow-finish-gate.XXXXXX")
    # WRITTEN THROUGH ONE DESCRIPTOR, NEVER RE-OPENED BY NAME (issue #1313).
    # `tee` is a pipeline member that can outlive this shell: killed mid-run,
    # the EXIT trap removed the file and a late `tee` then opened the NAME and
    # re-created it, leaking one per interrupted run under load. Opened here, on
    # fd 9, the pipeline reaches the same inode through /dev/fd/9 - after the
    # trap's `rm` that inode is unlinked, and nothing can bring the name back.
    # A fixed number, not `{fd}>`, because macOS ships bash 3.2.
    exec 9>"$RUNNER_JSON"
    # ALWAYS an explicit 1 or 0, never an omitted assignment: an opt-out that
    # only declines to set the variable does not disable anything when
    # CPP_GATE_RERUN_FAILED=1 is already exported, which is the normal case
    # for a NESTED gate (CPP's own suite runs under an outer gate that
    # exported it). FLOW_GATE_RERUN=0 has to override an inherited value.
    _rerun_flag=0
    [[ "$RERUN_ENABLED" == "1" ]] && _rerun_flag=1
    CPP_GATE_RERUN_FAILED="$_rerun_flag" PYTHONPATH="$CPP_DIR:${PYTHONPATH:-}" "${CPP_RUN[@]}" run --plan "$PLAN" \
        | tee /dev/fd/9
    RUNNER_EXIT=${PIPESTATUS[0]}
    QUALIFIED=0
    if grep -q '"warnings"' "$RUNNER_JSON" 2>/dev/null; then
        QUALIFIED=1
    fi
    # Quality gates the runner skip_if-skipped (issue #628): a skipped gate
    # verified nothing about the change, so the marker must report `warn` and
    # NAME the skipped gates rather than flatten the run to a bare `ok` - the
    # false green this helper exists to prevent one level up. The runner emits
    # them as a top-level "skipped": [...] JSON array; pull the gate ids out of
    # that block without needing jq (the validate container has none). Anchor on
    # the array-opening bracket so the scalar "skipped": <n> INSIDE the #621
    # "tests" object is not mistaken for the array (json.dumps(indent=2) always
    # multi-lines the array).
    #
    # WHICH IDS ARE GATES IS READ FROM THE JSON, never restated here (#1147,
    # #890): the runner emits the derived set, so there is one declaration
    # (`gate=` on the step) and readers follow it. A hardcoded list here drifts.
    # The "skipped" array carries every skipped step, gate or not, so it is
    # filtered to gates below.
    GATE_IDS=$(runner_json_strings gates | tr '\n' ' ' | sed 's/ *$//')

    # THE #1155 RECONCILIATION, read beside its sibling and for the same reason
    # (the JSON is removed before the verdict lanes). Three states, and they are
    # deliberately three:
    #
    #   [...]  the manifest DROPPED a gate the built-in plan of this name
    #          declares - it is not in the plan at all, so it never ran and was
    #          never recorded as skipped
    #   []     reconciled, nothing missing
    #   null   NOT APPLICABLE - no built-in plan of this name, so there is
    #          nothing to reconcile against
    #
    # `null` must never render as `[]`. A plan nobody can check would then
    # report exactly what a clean plan reports, which is unscanned reading as
    # clean - the failure this family of guards exists to refuse.
    DROPPED_FIELD_PRESENT=0
    grep -q '"dropped_gates":' "$RUNNER_JSON" 2>/dev/null && DROPPED_FIELD_PRESENT=1
    DROPPED_NOT_APPLICABLE=0
    grep -q '"dropped_gates": null' "$RUNNER_JSON" 2>/dev/null && DROPPED_NOT_APPLICABLE=1
    DROPPED_GATES=$(runner_json_strings dropped_gates | tr '\n' ' ' | sed 's/ *$//')
    # Gates an aggregate already ran (issue #1152), and the prerequisite make
    # stopped at when an aggregate failed. Read here with the rest, while the
    # JSON still exists.
    SUBSUMED_GATES=$(awk '
        /^  "subsumed_gates": \{\},?$/ { exit }
        /^  "subsumed_gates": \{$/ { in_s = 1; next }
        in_s && /^  \}[,]?$/ { exit }
        in_s {
            id = $0
            sub(/^[[:space:]]*"/, "", id)
            sub(/":.*$/, "", id)
            if (id != "") print id
        }
    ' "$RUNNER_JSON" 2>/dev/null | tr '\n' ' ' | sed 's/ *$//')
    SUBSUMED_BY=$(awk '
        /^  "subsumed_gates": \{$/ { in_s = 1; next }
        in_s && /^  \}[,]?$/ { exit }
        in_s { v = $0; sub(/^.*": "/, "", v); sub(/",?$/, "", v); print v }
    ' "$RUNNER_JSON" 2>/dev/null | head -1)
    # WHY nothing was subsumed (issue #1192). Without this the gate prints a
    # SUBSUMED line when dedup happens and NOTHING when it is refused, so
    # "your makefile is outside the grammar and every gate ran twice" and
    # "there was nothing to deduplicate" are the same output - to the one
    # reader who pays the difference. `null` (not derived) and `[]` (derived,
    # nothing refused) both yield no lines here, and that is correct: neither
    # is a refusal to report.
    SUBSUMPTION_REFUSALS=$(runner_json_strings subsumption_refusals)
    # Gates recorded NOT-RUN: deferred to an aggregate that then failed, so
    # they never ran (issue #1152). Read from the per-step records because that
    # is where the runner puts them.
    NOT_RUN_IDS=$(awk '
        /^  "step_details": \[$/ { in_details = 1; next }
        in_details && /^  \][,]?$/ { exit }
        in_details && /^      "id": "[^"]*",?$/ {
            id = $0
            sub(/^[[:space:]]*"id": "/, "", id)
            sub(/",?$/, "", id)
        }
        in_details && /^      "status": "not-run",?$/ { if (id != "") print id }
    ' "$RUNNER_JSON" 2>/dev/null | tr '\n' ' ' | sed 's/ *$//')
    FAILED_PREREQ=$(sed -n 's/^  "failed_prerequisite": "\([^"]*\)",\?$/\1/p' "$RUNNER_JSON" 2>/dev/null | head -1)

    # The plan name, so the not-applicable line can NAME the plan it could not
    # reconcile rather than reporting an anonymous abstention.
    PLAN_NAME=$(sed -n 's/^  "plan": "\([^"]*\)",\?$/\1/p' "$RUNNER_JSON" 2>/dev/null | head -1)

    # Does the runner SAY, at all? Read here, beside the parse and while the
    # JSON still exists - the temp file is removed further down, before the
    # verdict lanes, so a presence test down there reads a deleted file and
    # reports every run as unreadable. Caught by the existing suite, which is
    # the second time in this issue a check placed away from its input answered
    # a question about something that was no longer there.
    GATE_FIELD_PRESENT=0
    grep -q '"gates":' "$RUNNER_JSON" 2>/dev/null && GATE_FIELD_PRESENT=1

    # WHICH STEPS ACTUALLY EXECUTED, read from the per-step record rather than
    # inferred (issue #1147). The runner emits one object per executed step in
    # `step_details`; anchor on that block so the scalar `"id"` keys inside a
    # nested coverage object or a rerun entry are not mistaken for step ids.
    RAN_IDS=$(awk '
        /^  "step_details": \[$/ { in_details = 1; next }
        in_details && /^  \][,]?$/ { exit }
        in_details && /^      "id": "[^"]*",?$/ {
            id = $0
            sub(/^[[:space:]]*"id": "/, "", id)
            sub(/",?$/, "", id)
            print id
        }
    ' "$RUNNER_JSON" 2>/dev/null | tr '\n' ' ' | sed 's/ *$//')

    SKIPPED_GATES=""
    for _sg in $(sed -n '/"skipped": \[/,/\]/{ /"skipped": \[/d; p; }' "$RUNNER_JSON" 2>/dev/null \
        | grep -oE '"[a-z_]+"' | tr -d '"'); do
        for _gid in $GATE_IDS; do
            if [[ "$_sg" == "$_gid" ]]; then
                SKIPPED_GATES="${SKIPPED_GATES:+$SKIPPED_GATES }$_sg"
                break
            fi
        done
    done
    # Pull ids only from #769 entries whose outcome is "passed-in-isolation" -
    # the token the runner records for a re-run that greened when the failed ids
    # ran alone. It was "passed" until issue #900; the rename is the point, since
    # passing alone is the signature of a flake AND of an order-dependent real
    # failure, so the record must not claim the first. This match is ANCHORED, so
    # it does not silently keep working on the old token: a drift between the two
    # stops RERUN_PASSED being emitted and the marker reverts to `ok`, which is
    # #900's exact symptom. tests/test_runner.py pins both directions. The runner's
    # json.dumps(indent=2) shape gives the top-level array and each entry stable
    # indentation, so this small state machine stays readable without jq (which
    # is absent from the validate container). Failed/inconclusive entries are
    # deliberately discarded because their non-zero runner exit already wins.
    RERUN_PASSED_IDS=$(awk '
        /^  "reruns": \[$/ { in_reruns = 1; next }
        in_reruns && /^  \][,]?$/ { exit }
        in_reruns && /^    \{$/ {
            in_entry = 1
            in_ids = 0
            passed = 0
            ids = ""
            next
        }
        in_entry && /^      "ids": \[$/ { in_ids = 1; next }
        in_ids && /^      \][,]?$/ { in_ids = 0; next }
        in_ids {
            id = $0
            sub(/^[[:space:]]*"/, "", id)
            sub(/"[,]?$/, "", id)
            ids = ids (ids ? "\n" : "") id
            next
        }
        in_entry && /^      "outcome": "passed-in-isolation"[,]?$/ { passed = 1; next }
        in_entry && /^    \}[,]?$/ {
            if (passed && ids) {
                print ids
            }
            in_entry = 0
        }
    ' "$RUNNER_JSON" 2>/dev/null)
    RERUN_PASSED_COUNT=$(count_id_lines "$RERUN_PASSED_IDS")
    RERUN_PASSED_IDS=$(join_id_lines "$RERUN_PASSED_IDS")
    # A step killed by its own budget is NOT a step that failed (issue #812).
    # The runner emits it as a distinct top-level field; read it before the
    # JSON is removed. Anchored on the field name rather than on the error
    # prose, which is the string-matching that would drift.
    TIMED_OUT_STEP=$(sed -n 's/^  "timed_out_step": "\([^"]*\)",\?$/\1/p' \
        "$RUNNER_JSON" 2>/dev/null | head -1)
    TIMED_OUT_AFTER=$(sed -n 's/^  "timed_out_after": \([0-9]*\),\?$/\1/p' \
        "$RUNNER_JSON" 2>/dev/null | head -1)
    # A resumed run may carry a step's result from an earlier invocation
    # (issue #838 follow-up) - fine when the runner PROVED the tree hadn't
    # changed since (issue #804, tree_verified), unverifiable otherwise. Same
    # bracket-anchored array pull as SKIPPED_GATES above; step ids are free-
    # form (not limited to lint/test/typecheck the way gates are), so match
    # any quoted token instead of the fixed alternation.
    CARRIED=$(sed -n '/"carried_from_previous_run": \[/,/\]/p' "$RUNNER_JSON" 2>/dev/null \
        | grep -v ':' | grep -oE '"[^"]+"' | tr -d '"' | tr '\n' ' ' | sed 's/ *$//')
    TREE_VERIFIED=0
    if grep -q '"tree_verified": true' "$RUNNER_JSON" 2>/dev/null; then
        TREE_VERIFIED=1
    fi
    # Gates that ran, exited 0, and examined NOTHING (issue #1027). A step's
    # exit code says the tool did not error, never that it looked at anything:
    # `ruff check .` on a tree with no Python files warns on stderr, prints
    # "All checks passed!" on stdout and exits 0. The runner emits the parsed
    # evidence as a top-level "coverage" object keyed by step id; pull the ids
    # whose state is "zero" without needing jq (the validate container has none).
    #
    # Only "zero" is collected. "unknown" is present in the JSON and stays out
    # of the verdict on purpose - it means the tool said nothing measurable,
    # which is true of every lint harness CPP cannot parse, so grading on it
    # would warn on every run of those repos. The distinction is the whole
    # point: "unknown" makes an unproven stage VISIBLE without making it loud.
    ZERO_COVERAGE_GATES=$(awk '
        /^  "coverage": \{$/ { in_cov = 1; next }
        in_cov && /^  \}[,]?$/ { exit }
        in_cov && /^    "[^"]+": \{$/ {
            id = $0
            sub(/^[[:space:]]*"/, "", id)
            sub(/": \{$/, "", id)
            next
        }
        in_cov && /^      "state": "zero"[,]?$/ { if (id != "") print id; next }
    ' "$RUNNER_JSON" 2>/dev/null | tr '\n' ' ' | sed 's/ *$//')
    # The failing tests BY NAME (issue #1258). The runner records
    # tests.<step>.failed_ids for every step whose parsed outcome failed,
    # re-run or not; an EMPTY list means the ids could not be read, which is
    # said out loud below rather than left looking like "nothing failed".
    FAILED_IDS_PRESENT=0
    grep -q '"failed_ids":' "$RUNNER_JSON" 2>/dev/null && FAILED_IDS_PRESENT=1
    FAILED_IDS=$(awk '
        /"failed_ids": \[$/ { in_f = 1; next }
        in_f && /^[[:space:]]*\][,]?$/ { in_f = 0; next }
        in_f {
            l = $0
            sub(/^[[:space:]]*"/, "", l)
            sub(/"[,]?$/, "", l)
            print l
        }
    ' "$RUNNER_JSON" 2>/dev/null | tr '\n' ' ' | sed 's/ *$//')
    # Removed here AND by the EXIT trap: this keeps the file's life as short as
    # the parse, the trap covers every exit before this line.
    exec 9>&-
    rm -f "$RUNNER_JSON"
    RUNNER_JSON=""
    # Print the #769 evidence before verdict precedence is applied: a later
    # failing step or skipped gates are more serious, but must not erase a flake
    # that also occurred earlier in the same run.
    if [[ -n "$RERUN_PASSED_IDS" ]]; then
        echo "RERUN_PASSED: $RERUN_PASSED_IDS"
    fi
    # REPORTED WHATEVER THE OUTCOME (counter-model review, issue #1192). This
    # sat inside the success branch, so a repository outside the grammar whose
    # gates then FAILED learned nothing about why it had also paid for every
    # gate twice - and that is the run where the duplicate cost hurts most,
    # because the failure is about to be re-run. The refusal is a fact about
    # the DERIVATION, not about the verdict, so it belongs with the
    # unconditional evidence above rather than behind the outcome.
    if [[ -n "$SUBSUMPTION_REFUSALS" ]]; then
        while IFS= read -r _refusal; do
            [[ -n "$_refusal" ]] || continue
            echo "flow-finish-gate: SUBSUMPTION REFUSED: $_refusal (issue #1192)."
        done <<< "$SUBSUMPTION_REFUSALS"
    fi
    if [[ "$RUNNER_EXIT" -eq 0 ]]; then
        # FAIL CLOSED, and do it FIRST in this lane. A runner too old to emit
        # the field leaves this script unable to tell which skipped steps were
        # gates; the filter then matches nothing and the marker reads `ok`.
        # That is the silent-subset failure #1147 exists to remove, arriving
        # through the fix for it.
        #
        # It sits INSIDE the green lane rather than beside the parse because
        # this is the only lane where the unreadable set can turn into a pass.
        # A non-zero runner already fails on its own cause, and reporting a
        # version problem there would send a reader whose tests just failed
        # looking at the wrong thing.
        #
        # `verdict` PRINTS, it does not exit: pair it with an explicit exit, or
        # the run falls through to `verdict ok` and prints two markers. Pinned by
        # a single-marker assertion in tests/test_flow_finish_gate.py.
        # PRESENCE, not emptiness. An EMPTY gate set is a legitimate answer -
        # `--plan deploy` resolves to bootstrap/drift/deploy steps and has no
        # quality gate in it at all - so testing `-z "$GATE_IDS"` would fail
        # every run of such a plan while claiming the runner was too old.
        # Conflating the two is the same error one level down as emitting the
        # field conditionally: "this plan has no gates" and "this runner does
        # not say" have to stay distinguishable, and the field's PRESENCE is
        # what carries that. Found by counter-model review (#1147).
        if [[ "$GATE_FIELD_PRESENT" -ne 1 ]]; then
            echo "flow-finish-gate: the runner JSON carries no 'gates' field, so which steps are quality gates could not be determined." >&2
            echo "  This is NOT a pass: a gate set that cannot be read filters nothing, and every skipped gate would go unreported (#1147)." >&2
            echo "  Expect this against a runner older than #1147; re-run with the current lib/cicd." >&2
            verdict "fail (gate set unreadable)"
            gate_exit fail
        fi
        # EVERY DECLARED GATE MUST BE ACCOUNTED FOR: it ran, or it was recorded
        # as skipped. A gate that is in neither list was declared and then
        # silently dropped from the plan, and nothing else in this script can
        # see that - `skipped` is empty, the filter finds nothing, and the
        # marker reads `ok`.
        #
        # `get_plan_steps` prefers `.claude/cicd_tasks.yml` over `BUILTIN_PLANS`
        # while GATE_STEP_IDS is derived from BUILTIN_PLANS alone, so a manifest can
        # drop any gate at any time with nothing comparing the two (#1147, #617).
        # So the check is here, where the verdict is decided.
        #
        # `fail`, NOT `warn`, and the distinction is the reason. #628's
        # `warn (skipped gates: X)` means "could not run, and here is why" - a
        # RECORDED reason, from a runner whose accounting is consistent. This
        # has no reason: the runner declared a gate and then its own two
        # records of what happened to that gate both omit it. A green from an
        # inconsistent runner is the false green this whole chain exists to
        # stop, so it fails closed rather than degrading to a softer verdict.
        # A gate the manifest DROPPED FROM THE PLAN (issue #1155). Distinct
        # from "declared but never ran" below: that one is an inconsistency
        # inside a single run's own accounting, this one is a disagreement
        # between two FILES - `.claude/cicd_tasks.yml` wins over BUILTIN_PLANS,
        # so a manifest can drop a declared gate and, before #1155, nothing
        # compared them. #1147 shipped a green over four of five gates that
        # way. It fails by name, because a dropped gate is silent where a
        # SKIPPED one is loud: a repository that lacks a target should LIST the
        # step and let `skip_if` skip it, which reports #628's warn WITH the
        # reason attached.
        if [[ "$DROPPED_FIELD_PRESENT" -ne 1 ]]; then
            echo "flow-finish-gate: the runner JSON carries no 'dropped_gates' field, so whether this plan dropped a declared gate was NOT checked." >&2
            echo "  Not checked is not clean: re-run with a lib/cicd carrying #1155." >&2
            verdict "fail (reconciliation unavailable)"
            gate_exit fail
        fi
        if [[ "$DROPPED_NOT_APPLICABLE" -eq 1 ]]; then
            echo "flow-finish-gate: gate reconciliation not applicable: no builtin plan named '${PLAN_NAME:-?}', so there is no declaration to compare this plan against (#1155)." >&2
        elif [[ -n "$DROPPED_GATES" ]]; then
            echo "WARNING: this repository's .claude/cicd_tasks.yml DROPPED quality gate(s) the builtin '${PLAN_NAME:-?}' plan declares: $DROPPED_GATES." >&2
            echo "  The manifest WINS over lib/cicd/steps.py, so those gates are not in the plan at all - they did not run and nothing recorded them as skipped." >&2
            echo "  This gate proved nothing about them. Add each id under plans.${PLAN_NAME:-<plan>}.steps; if this repo has no such target, LIST the step anyway and let skip_if skip it, which reports it by name instead of silently (#617, #1147, #1155)." >&2
            verdict "fail (gate dropped from the plan: $DROPPED_GATES)"
            gate_exit fail
        fi

        UNACCOUNTED_GATES=""
        for _gid in $GATE_IDS; do
            _seen=0
            for _rid in $RAN_IDS $SKIPPED_GATES; do
                if [[ "$_gid" == "$_rid" ]]; then _seen=1; break; fi
            done
            [[ "$_seen" -eq 1 ]] || UNACCOUNTED_GATES="${UNACCOUNTED_GATES:+$UNACCOUNTED_GATES }$_gid"
        done
        if [[ -n "$UNACCOUNTED_GATES" ]]; then
            echo "WARNING: the runner DECLARED these quality gates and then neither ran them nor recorded them as skipped: $UNACCOUNTED_GATES. They were dropped from the executed plan, so this gate proved nothing about them - do not read as 'safe to merge'. Check that .claude/cicd_tasks.yml lists each one under its plan: that manifest WINS over lib/cicd/steps.py, so a gate defined there and not referenced is dead config (issues #617, #1147)." >&2
            verdict "fail (declared but never ran: $UNACCOUNTED_GATES)"
            gate_exit fail
        fi
        # Report the DERIVATION by name, never silently (issue #1152). A reader
        # seeing three gates absent from the executed list must be able to see
        # WHY without re-deriving it - and `subsumed` is the one status here
        # that means a gate RAN, so leaving it unsaid would look exactly like
        # the silent omissions #1147 and #1155 exist to refuse.
        # A NOT-RUN GATE CANNOT COEXIST WITH A PASS (issue #1152). `not-run`
        # means a gate was deferred to an aggregate that then failed, so make
        # stopped before reaching it. If the runner nonetheless reports overall
        # success, its own two records disagree - and the reading that lets the
        # run through is the one that says three quality gates were never
        # executed. Fail closed on the disagreement rather than believing the
        # top-level verdict, which is what a gate reading only `success` did.
        if [[ -n "$NOT_RUN_IDS" ]]; then
            echo "WARNING: the runner reported SUCCESS while recording quality gate(s) as NOT RUN: $NOT_RUN_IDS." >&2
            echo "  A gate is recorded not-run when it was deferred to an aggregate that FAILED - make stops at its first failing prerequisite - so these were never executed and nothing proved anything about them." >&2
            echo "  A success verdict and a not-run gate cannot both be true; this gate believes the per-step record (issue #1152)." >&2
            verdict "fail (recorded not-run: $NOT_RUN_IDS)"
            gate_exit fail
        fi
        if [[ -n "$SUBSUMED_GATES" ]]; then
            echo "flow-finish-gate: SUBSUMED: $SUBSUMED_GATES ran as direct prerequisite(s) of 'make ${SUBSUMED_BY:-the aggregate}', which passed - not re-run (issue #1152)."
        fi
        if [[ -n "$SKIPPED_GATES" ]]; then
            echo "WARNING: quality gates did NOT run: $SKIPPED_GATES (no Makefile target and no configured tool at the repository root). This gate proved nothing about those checks - do not read as 'safe to merge' (issue #628)." >&2
            verdict "warn (skipped gates: $SKIPPED_GATES)"
            gate_exit warn
        fi
        if [[ -n "$ZERO_COVERAGE_GATES" ]]; then
            echo "WARNING: quality gate(s) RAN but a MEASURED PART of them examined NOTHING: $ZERO_COVERAGE_GATES. A green from a check with no input is not evidence about this change - do not read as 'safe to merge'. The runner warning above names what was measured; for a multi-check gate it is that check, not the whole gate (issue #1027)." >&2
            verdict "warn (zero coverage: $ZERO_COVERAGE_GATES)"
            gate_exit warn
        fi
        # A carried step is fine when the runner PROVED the tree hadn't
        # changed (tree_verified) - that is a genuine crash-resume, and
        # warning on it would fire on every ordinary killed-and-resumed run
        # in this fleet, training readers to ignore the line (issue #804).
        # Warn ONLY when something was carried AND that proof is missing -
        # no git, or a state file older than the tree_signature field - which
        # is exactly the case this helper, not the runner, has to catch.
        if [[ -n "$CARRIED" && "$TREE_VERIFIED" -ne 1 ]]; then
            echo "WARNING: step(s) carried a result from an earlier invocation WITHOUT proof the tree was unchanged since: $CARRIED. This gate did not verify those steps against the current tree - do not read as 'safe to merge' until you know why verification was unavailable (issue #804)." >&2
            verdict "warn (carried, unverified: $CARRIED)"
            gate_exit warn
        fi
        if [[ -n "$RERUN_PASSED_IDS" ]]; then
            echo "WARNING: $RERUN_PASSED_COUNT test(s) FAILED on the first attempt and PASSED when re-run against only their failed ids (issue #769): $RERUN_PASSED_IDS. The flow is not stopped - but this run is NOT a clean pass: either these are the documented host-state flakes, or you have a real intermittent failure. Never summarize this run as \"tests passed\"." >&2
            verdict "warn (rerun passed: $RERUN_PASSED_IDS)"
            gate_exit warn
        fi
        if [[ "$QUALIFIED" -eq 1 ]]; then
            # Do NOT name a single cause here (issue #939). QUALIFIED is set by
            # the mere PRESENCE of "warnings" in the runner JSON, and that
            # collection carries three different findings: #621 "exited 0 having
            # executed no tests", #838 "SOME invocation executed nothing while
            # the total looked healthy", and #939 "no summary could be parsed
            # from either stream, so the result is UNKNOWN" - and any kind
            # added later. Only the first means no tests executed; the list is
            # illustrative and deliberately NOT repeated in the message, since
            # a message that enumerates causes goes stale the moment a fourth
            # is added. For #939 the suite may have run thousands, and failing to
            # RECOGNIZE a summary establishes nothing about what ran. The property
            # is pinned in tests/test_flow_finish_gate.py rather than the wording.
            echo "WARNING: the gate passed but the runner QUALIFIED it (see \"warnings\" above) - at least one test step's result is not a clean pass, and the warnings state which. Do not read this as 'safe to merge' until you know why." >&2
            verdict warn
            gate_exit warn
        fi
        verdict ok
        gate_exit ok
    fi
    if [[ -n "$TIMED_OUT_STEP" ]]; then
        # Distinguished from a test failure deliberately. A reader told
        # "FAILED" debugs a suite that never finished; the useful facts are
        # that the step ran out of budget, that this says NOTHING about
        # whether it would have passed, and how to give it more. Still exit 1:
        # an unfinished gate has not shown the tree is good.
        echo "TIMEOUT: step '$TIMED_OUT_STEP' was killed after ${TIMED_OUT_AFTER:-its}s - it did NOT fail, it did not finish." >&2
        echo "  This proves nothing about the tree either way. Do not triage the tests; they were still running." >&2
        echo "  A suite grows every merge and no constant tracks that, so this budget will need raising again:" >&2
        echo "        CPP_GATE_TEST_TIMEOUT=<seconds> <re-run the gate>" >&2
        echo "  This knob applies to built-in budgets or manifest timeout: CPP_GATE_TEST_TIMEOUT." >&2
        echo "  A numeric manifest timeout stays fixed: edit steps.$TIMED_OUT_STEP.timeout or opt in with that token." >&2
        echo "  If it times out at a budget far above the suite's real cost, suspect a hang rather than growth (issue #812)." >&2
        verdict "fail (timeout: $TIMED_OUT_STEP after ${TIMED_OUT_AFTER:-?}s)"
        gate_exit fail
    fi
    if [[ "$FAILED_IDS_PRESENT" -eq 1 ]]; then
        if [[ -n "$FAILED_IDS" ]]; then
            echo "FAILED_IDS: $FAILED_IDS"
        else
            echo "FAILED_IDS: none readable - a test failed and the runner output did not name it; the failing test is NOT identified (issue #1258)."
        fi
    fi
    if [[ -n "$FAILED_PREREQ" ]]; then
        # An aggregate has many prerequisites - `verify` has 29 in this repo -
        # so `fail` alone asks the reader to search all of them. make named the
        # one it stopped at; carry it (issue #1152).
        echo "flow-finish-gate: the failing step is an aggregate; make stopped at prerequisite '$FAILED_PREREQ'." >&2
        verdict "fail (at prerequisite $FAILED_PREREQ)"
        gate_exit fail
    fi
    verdict fail
    gate_exit fail
fi

# --- Fallback: Makefile gates (same degrade path the command docs document) --
# Mirrors the runner's #628 gate discovery and #769 targeted re-run: each gate
# prefers its Makefile target but falls back to `uv run --extra dev <tool>` when
# pyproject configures the tool and no target exists, and a gate that can run
# NEITHER is reported as `warn` with the skipped gates named - never a bare `ok`.
echo "NOTE: deterministic runner unavailable ($REASON); using Makefile fallback." >&2
# Stated, never silent (issue #1152). This lane cannot import the Python
# Makefile reader the runner lane derives subsumption with, and adding a second
# reader here would be the duplicate-parser defect this repository keeps
# removing. So it runs every gate - correct, just slower - and SAYS so, because
# a reader comparing the two lanes' timings deserves the reason.
echo "flow-finish-gate: subsumption: not derived in the fallback lane; all gates run." >&2
echo "flow-finish-gate: CPP runner unavailable ($REASON); evaluating the target's own gates. Failures remain failures." >&2
# Stated for the same reason (issue #1366): only the runner writes the durable
# execution record, so a request for one is answered here, not dropped.
if [[ -n "$EVIDENCE_SKILL" ]]; then
    echo "CPP_EXECUTION_EVIDENCE: none - runner unavailable ($REASON); the Makefile fallback writes no record" >&2
fi
RAN=0
FAILED=0
SKIPPED_GATES=""
# Initialized explicitly because `set -uo pipefail` is in force above: the
# fallback verdict below reads this unconditionally, and an unset variable
# there aborts the gate rather than reporting one. The runner lane assigns it
# from the JSON before its own read, so the two lanes never share this value.
ZERO_COVERAGE_GATES=""
# What actually executed, and by which route (issue #808). The marker alone
# cannot distinguish a repo where this fallback IS the gate from one where it
# is a fraction of it, and a reader should not have to infer coverage from an
# absence of complaints.
RAN_GATES=""
# The same information as RAN_GATES, as bare ids. RAN_GATES is display text
# ("make lint uv:test") and the #808 aggregate detector needs to MATCH on ids,
# so it gets its own accumulator rather than a parse of the display string.
RAN_GATE_IDS=""
UNRUN_AGGREGATE=""
AGGREGATE_TARGET=""
RERUN_PASSED_IDS=""
RERUN_PASSED_COUNT=0
UV_OK=0
command -v uv >/dev/null 2>&1 && UV_OK=1

# Zero-coverage markers a NON-test gate prints when it examined nothing
# (issue #1027). The runner lane gets this from lib/cicd/coverage.py via the
# JSON; this fallback lane has no runner and no step_details, and in a
# container it is the ORDINARY path rather than the degraded one - so the
# same question has to be answerable here or the container case, which is
# exactly where #1027 measured the problem, stays blind.
#
# Deliberately only the POSITIVE statements of zero. A tool that says nothing
# about its coverage yields nothing here, matching the Python side's `unknown`:
# warning on silence would fire on every non-Python gate, on every run.
detect_zero_coverage() {
    # $1 = captured combined output of one gate
    awk '
        /^[[:space:]]*warning:[[:space:]]*No Python files found under the given path/ { found = 1 }
        /no issues found in 0 source files/ { found = 1 }
        /checked 0 source files/ { found = 1 }
        /SECURITY_GATE:/ && /secrets-scanned=0([^0-9]|$)/ { found = 1 }
        END { exit !found }
    ' "$1" 2>/dev/null
}

parse_fallback_failed_ids() {
    # pytest's short summary is enough for the human report; --last-failed uses
    # pytest's cache for the actual narrowed selection (issue #769). The re-run
    # APPENDS to any host PYTEST_ADDOPTS rather than replacing it, the way the
    # runner's rerun_env does - overwriting it would silently drop the caller's
    # own pytest options only on the re-run, so the two attempts would not be
    # the same invocation.
    #
    # ONE ID PER LINE, the same ids as lib/cicd/outcomes.py parse_failed_node_ids
    # (issue #1728; tests/fixtures/pytest-failed-summary.txt holds the shared
    # input). The id runs to the first " - " reason separator; when that split
    # lands inside a parameter, the unclosed "[" is extended to its "]".
    awk '
        /^[[:space:]]*(FAILED|ERROR)[[:space:]]+/ {
            id = $0
            sub(/^[[:space:]]*(FAILED|ERROR)[[:space:]]+/, "", id)
            rest = ""
            if (match(id, /[[:space:]]+-[[:space:]]/)) {
                rest = substr(id, RSTART)
                id = substr(id, 1, RSTART - 1)
            }
            if (index(id, "[") && !index(id, "]") && index(rest, "]")) {
                id = id substr(rest, 1, index(rest, "]"))
            }
            sub(/[[:space:]]+$/, "", id)
            if ((id ~ /::/ || id ~ /\.py$/) && !seen[id]++) print id
        }
    ' "$1" 2>/dev/null
}

# `mypy` when the config mypy would use declares `files`, else `mypy .` (issue
# #1258). The runner lane calls lib/cicd/mypy_scope.py; this lane runs where the
# runner is unavailable - and in generated Codex skills that bundle this script
# without lib/ - so it carries its own copy of the same rule (the first of
# mypy.ini, .mypy.ini, pyproject.toml, setup.cfg with a [mypy]/[tool.mypy]
# section decides). tests/test_flow_finish_gate.py pins it against a
# runner-unavailable invocation.
mypy_fallback_args() {
    local c r
    for c in mypy.ini .mypy.ini pyproject.toml setup.cfg; do
        [[ -f "$c" ]] || continue
        r=$(awk '
            /^[[:space:]]*\[/ { s = ($0 ~ /^[[:space:]]*\[(tool\.)?mypy\][[:space:]]*(#.*)?$/); if (s) m = 1 }
            s && /^[[:space:]]*"?files"?[[:space:]]*[=:]/ { f = 1 }
            END { print (m ? (f ? "files" : "nofiles") : "none") }
        ' "$c")
        [[ "$r" == none ]] && continue
        if [[ "$r" == files ]]; then echo "mypy"; return; fi
        break
    done
    echo "mypy ."
}

run_fallback_gate() {
    # $1=id  $2=uv-tool-args  $3=pyproject-token
    local id="$1" uvargs="$2" token="$3"
    local -a cmd
    if grep -q "^${id}:" Makefile 2>/dev/null; then
        cmd=(make "${id}")
        echo "flow-finish-gate: running fallback gate 'make ${id}'"
        RAN_GATES="${RAN_GATES:+$RAN_GATES }make ${id}"
    # `-n "$token"` is load-bearing (#1147). `grep -q ""` matches EVERY line, so
    # a gate with no tool equivalent - `verify`, which is a Makefile aggregate -
    # would otherwise fall into this branch on any pyproject.toml at all and run
    # `uv run --extra dev` with no arguments. An empty token means "there is no
    # degraded form of this gate", and the skip below is the honest answer.
    elif [[ "$UV_OK" -eq 1 && -n "$token" ]] && grep -q "${token}" pyproject.toml 2>/dev/null; then
        # shellcheck disable=SC2206
        cmd=(uv run --extra dev ${uvargs})
        echo "flow-finish-gate: running fallback gate 'uv run --extra dev ${uvargs}' (no '${id}' Makefile target)"
        RAN_GATES="${RAN_GATES:+$RAN_GATES }uv:${id}"
    else
        SKIPPED_GATES="${SKIPPED_GATES:+$SKIPPED_GATES }${id}"
        return
    fi
    # ONE body for both commands (issue #1692): the make and uv forms differ
    # only in `cmd`, so the re-run and zero-coverage handling is written once.
    RAN_GATE_IDS="${RAN_GATE_IDS:+$RAN_GATE_IDS }${id}"
    if [[ "$id" == "test" && "$RERUN_ENABLED" == "1" ]]; then
        local first_output step_exit failed_ids failed_count
        first_output=$(mktemp "${TMPDIR:-/tmp}/flow-finish-gate-test.XXXXXX")
        "${cmd[@]}" 2>&1 | tee "$first_output"
        step_exit=${PIPESTATUS[0]}
        if [[ "$step_exit" -ne 0 ]]; then
            failed_ids=$(parse_fallback_failed_ids "$first_output")
            failed_count=$(count_id_lines "$failed_ids")
            failed_ids=$(join_id_lines "$failed_ids")
            if [[ -n "$failed_ids" && "$failed_count" -le "$MAX_RERUN_IDS" ]]; then
                echo "flow-finish-gate: RE-RUNNING failed id(s) once (issue #769): $failed_ids"
                if PYTEST_ADDOPTS="${PYTEST_ADDOPTS:+$PYTEST_ADDOPTS }--last-failed --last-failed-no-failures none" "${cmd[@]}"; then
                    RERUN_PASSED_IDS="${RERUN_PASSED_IDS:+$RERUN_PASSED_IDS }${failed_ids}"
                    RERUN_PASSED_COUNT=$((RERUN_PASSED_COUNT + failed_count))
                else
                    FAILED=1
                fi
            else
                FAILED=1
            fi
        fi
        rm -f "$first_output"
    else
        local gate_output
        gate_output=$(mktemp "${TMPDIR:-/tmp}/flow-finish-gate-cov.XXXXXX")
        "${cmd[@]}" 2>&1 | tee "$gate_output"
        [[ "${PIPESTATUS[0]}" -eq 0 ]] || FAILED=1
        if detect_zero_coverage "$gate_output"; then
            ZERO_COVERAGE_GATES="${ZERO_COVERAGE_GATES:+$ZERO_COVERAGE_GATES }${id}"
        fi
        rm -f "$gate_output"
    fi
    RAN=1
}

# Find a Makefile target whose prerequisites are a SUPERSET of the three gates
# this fallback knows (issue #808). Such a target is the repo's real gate, and
# running three of its nine prerequisites while reporting `ok` is a true
# statement about a fraction of the gate presented as a verdict on the tree.
#
# Derived from the Makefile rather than a hardcoded name like `verify` or
# `check`: a list of names someone has to remember to extend is the enumeration
# this whole ticket is about. The test is structural - does a target depend on
# at least two of lint/test/typecheck AND on something else we did not run.
#
# Line continuations are joined first: this repo's own `verify` spans four
# lines, so a line-at-a-time scan would see one prerequisite and miss five.
detect_aggregate_gate() {
    [[ -f Makefile ]] || return 0
    # $1 = the gate ids this lane actually ran, space separated.
    awk '
        # Join backslash continuations into one logical line.
        { line = line $0
          if (line ~ /\\$/) { sub(/\\$/, " ", line); next }
          print line; line = "" }
        END { if (line != "") print line }
    ' Makefile 2>/dev/null | awk -F: -v ran="$1" '
        # The known-set is DERIVED from what this lane ran, never restated.
        # It used to be the literal lint/test/typecheck - a second hardcoded
        # copy of the gate list in the same file whose first copy is what
        # #1147 deleted, and it went stale the moment `verify` was added: the
        # detector would have called a `verify` prerequisite unrun while this
        # lane was running `make verify` three lines above.
        BEGIN { n = split(ran, r, /[[:space:]]+/); for (i = 1; i <= n; i++) if (r[i] != "") RAN[r[i]] = 1 }
        # Special targets (.PHONY, .DEFAULT_GOAL) list gate names as DATA, not
        # as prerequisites - .PHONY names every phony target in the file, so it
        # trivially "depends on" lint, test and typecheck and matched first.
        # Caught by running the detector against this repo rather than a
        # fixture: the real Makefile has a .PHONY line and a synthetic one
        # would not.
        /^\./ { next }
        # BUFFERED, because the question needs two passes. Pass one expands the
        # ran-set with the prerequisites of targets this lane actually invoked;
        # pass two looks for an aggregate whose prerequisites are not covered.
        # A streaming scan cannot do that: whether `check-all` names an unrun
        # prerequisite depends on whether `verify`, possibly defined LATER in
        # the file, already ran it. Counter-model review found the missing
        # expansion - with `verify: lint test typecheck extra-check` and
        # `check-all: lint test typecheck extra-check`, running `make verify`
        # executes extra-check and the detector still called it unrun, so
        # adding a second aggregate that names the same prerequisites changed
        # the verdict without changing what was verified.
        /^[a-zA-Z0-9_-]+[[:space:]]*:[^=]/ { line[++count] = $0 }
        END {
            # Pass 1: running a target ran its prerequisites.
            #
            # One level deep, deliberately. A transitive walk would need a
            # full dependency graph and cycle handling to answer a question
            # whose remedy is the same either way ("run the aggregate
            # yourself"); one level covers the shape that occurs - an
            # aggregate naming checkers directly - and a deeper chain simply
            # leaves the warning on, which is the safe direction.
            for (i = 1; i <= count; i++) {
                split(line[i], part, ":")
                target = part[1]
                gsub(/[[:space:]]/, "", target)
                if (!(target in RAN)) continue
                n = split(part[2], dep, /[[:space:]]+/)
                for (j = 1; j <= n; j++) if (dep[j] != "") COVERED[dep[j]] = 1
            }
            for (d in COVERED) RAN[d] = 1

            # Pass 2: an aggregate this lane did NOT run, naming prerequisites
            # nothing ran either.
            for (i = 1; i <= count; i++) {
                split(line[i], part, ":")
                target = part[1]
                gsub(/[[:space:]]/, "", target)
                # A target this lane RAN is not an unrun aggregate - running it
                # ran its prerequisites, whatever they are. Without this the
                # #1147 fallback call to `make verify` would be followed by a
                # warning saying the prerequisites of verify "did NOT run
                # here", which is the gate asserting a fact its own previous
                # line falsified.
                if (target in RAN) continue
                known = 0; extra = ""
                n = split(part[2], dep, /[[:space:]]+/)
                for (j = 1; j <= n; j++) {
                    d = dep[j]
                    if (d == "") continue
                    if (d in RAN) { known++ }
                    else { extra = extra (extra == "" ? "" : " ") d }
                }
                # Two of the gates we ran, plus at least one we did not.
                if (known >= 2 && extra != "") {
                    print target "\t" extra
                    exit
                }
            }
        }
    '
}

if [[ -f Makefile || -f pyproject.toml ]]; then
    run_fallback_gate lint "ruff check ." "ruff"
    run_fallback_gate test "pytest" "pytest"
    # Typecheck is a hard step in every shipped CI template, so the fallback
    # runs it too - otherwise a repo that degrades here gets the same
    # local-green-then-CI-red the runner plan had before #617.
    run_fallback_gate typecheck "$(mypy_fallback_args)" "mypy"
    # `verify` runs HERE TOO (#1147). A gate declared in the finish plan must be
    # either invoked by this lane or named in FALLBACK_UNRUNNABLE_GATES with a
    # reason - tests/test_runner.py asserts it - so leaving it out would have
    # been a decision, not an omission, and the wrong one: this lane runs make
    # targets directly, which is exactly what `verify` is.
    #
    # The degraded lane exists when the runner is unavailable, and that is
    # precisely when a full local verification matters most; a lane that
    # covered three of verify's prerequisites and called itself a gate would
    # reproduce #1147 inside the fallback for it. The empty tool argument says
    # there is no `uv run` equivalent: a repo with no verify target SKIPS, and
    # run_fallback_gate reports the skip by name.
    # NOT for `--plan check` (issue #1366, counter-model review): the check plan
    # is lint/test/typecheck, and a `verify` it never asked for would decide
    # /flow:check's verdict - a red from outside the plan, or a skipped-gate warn
    # in every repository without the target. The fallback follows the plan.
    if [[ "$PLAN" != "check" ]]; then
        run_fallback_gate verify "" ""
    fi
fi

# Report what actually executed, before any verdict (issue #808). A reader
# should be able to see the coverage rather than infer it from the absence of a
# complaint.
if [[ -n "$RAN_GATES" ]]; then
    echo "flow-finish-gate: gates executed: $RAN_GATES"
fi

# Does this repo define a larger gate we did not run?
if [[ "$RAN" -gt 0 ]]; then
    _aggregate="$(detect_aggregate_gate "$RAN_GATE_IDS")"
    if [[ -n "$_aggregate" ]]; then
        AGGREGATE_TARGET="${_aggregate%%$'\t'*}"
        UNRUN_AGGREGATE="${_aggregate#*$'\t'}"
    fi
fi

if [[ "$RAN" -eq 0 && -z "$SKIPPED_GATES" ]]; then
    echo "WARNING: no deterministic runner and no Makefile/pyproject lint/test/typecheck gates - quality gates SKIPPED." >&2
    verdict skipped
    gate_exit skipped
fi
# Print the #769 evidence BEFORE verdict precedence, exactly as the runner path
# does: a later gate failing is the more serious verdict, but it must not erase a
# flake that already happened in the same run. Printing this after the `fail`
# branch lost the ids on precisely the red-and-flaky run that is hardest to read
# - the fallback silently diverging from the runner is the #617/#621/#628 trap.
if [[ -n "$RERUN_PASSED_IDS" ]]; then
    echo "RERUN_PASSED: $RERUN_PASSED_IDS"
fi
if [[ "$FAILED" -eq 1 ]]; then
    verdict fail
    gate_exit fail
fi
if [[ -n "$SKIPPED_GATES" ]]; then
    echo "WARNING: quality gates did NOT run: $SKIPPED_GATES (no Makefile target and no runnable tool). This gate proved nothing about those checks - do not read as 'safe to merge' (issue #628)." >&2
    verdict "warn (skipped gates: $SKIPPED_GATES)"
    gate_exit warn
fi
if [[ -n "$ZERO_COVERAGE_GATES" ]]; then
    echo "WARNING: quality gate(s) RAN but a MEASURED PART of them examined NOTHING: $ZERO_COVERAGE_GATES. A green from a check with no input is not evidence about this change - do not read as 'safe to merge'. The runner warning above names what was measured; for a multi-check gate it is that check, not the whole gate (issue #1027)." >&2
    verdict "warn (zero coverage: $ZERO_COVERAGE_GATES)"
    gate_exit warn
fi
if [[ -n "$UNRUN_AGGREGATE" ]]; then
    # Same sentence as #628's, for the same reason: this gate proved nothing
    # about those checks. The difference is only how they came to be unrun -
    # #628's could not run, these were never looked for.
    echo "WARNING: this repo's 'make $AGGREGATE_TARGET' also runs: $UNRUN_AGGREGATE. Those did NOT run here - the fallback ran only: $RAN_GATES. This gate proved nothing about them; run 'make $AGGREGATE_TARGET' for the repo's full gate (issue #808)." >&2
    verdict "warn (not run by fallback: $UNRUN_AGGREGATE)"
    gate_exit warn
fi
if [[ -n "$RERUN_PASSED_IDS" ]]; then
    echo "WARNING: $RERUN_PASSED_COUNT test(s) FAILED on the first attempt and PASSED when re-run against only their failed ids (issue #769): $RERUN_PASSED_IDS. The flow is not stopped - but this run is NOT a clean pass: either these are the documented host-state flakes, or you have a real intermittent failure. Never summarize this run as \"tests passed\"." >&2
    verdict "warn (rerun passed: $RERUN_PASSED_IDS)"
    gate_exit warn
fi
verdict ok
gate_exit ok
