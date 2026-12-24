#!/usr/bin/env bash
#: NEGATIVE-CONTROL: controls/flow-ci-credential-pair
#: NEGATIVE-CONTROL: controls/flow-ci-status-boundary
# flow-ci-status.sh - Resolve the CI outcome for ONE commit SHA (issues #766, #768).
#
# Problem:
#   /flow:auto Step 7a (Verify CI) was the last un-helpered step in the flow. It
#   inlined a curl+jq Woodpecker lookup gated on WOODPECKER_API_TOKEN already
#   being exported - which it usually is not, because the token lives in an AWS
#   secret, not a shell profile. With no helper the model improvises, and on
#   flow:auto #516 the improvisation was a grep over `woodpecker-cli pipeline
#   ls`: it matched an unrelated PR pipeline from a DIFFERENT concurrent fleet
#   session and reported STATUS=failure while the run's own pipeline was still
#   queued. With ~7 sessions merging into one repo, a positional grep over that
#   shared list is a coin flip.
#
#   Pipeline COLOUR is also not the answer Step 7a needs: for kyle's push
#   pipelines a red can mean "tests failed" or "the SSH deploy step hit a
#   connect timeout", which are materially different outcomes.
#
# So this helper anchors on the SHA, never on list position, and names the
# failed STEPS. By default it reads recorded providers through the canonical
# registry, pins one SHA and examines each selected lane independently.
# Woodpecker uses its HTTP API or authenticated CLI; Actions uses gh.
# Unknown records or unexamined evidence exit 2. Probing is available only
# with --fallback-provider-probes; a preset backend alone grants no mode.
# Single-shot unknown/not-found exits 2 on both paths. A valid-ref wait that
# expires remains exit 5, before the unknown/not-found rule. Invalid refs exit
# 2 immediately, before provider requests or polling.
#
# Complete environment credentials are used together. An incomplete pair may
# use AWS Secrets Manager only when its supplied half matches the secret pair.
# Credentials are never echoed, and never passed on a command line
# where `ps` could see it.
#
# Usage:
#   flow-ci-status.sh [SHA] [--path <checkout>] [--repo <owner/name>]
#                     [--event push|pull_request] [--wait [SECONDS]]
#                     [--secret-name <name>] [--region <region>] [--exit-code]
#                     [--fallback-provider-probes]
#
#   SHA            Commit to resolve (default: HEAD of the checkout).
#   --path <dir>   The checkout to read HEAD/remote from - DECLARED by the
#                  caller, not inferred (issue #614, the #592 rule): the Bash
#                  process cwd drifts on any earlier `cd`. Default: process cwd.
#   --repo         owner/name override; default is resolved from the checkout.
#   --event        Prefer this pipeline event when several share the SHA (a
#                  merge commit typically has both `push` and `pull_request`).
#                  Default: DERIVED from the DEFAULT branch's required status
#                  contexts (issue #1262; a PR into another base passes --event) - `ci/woodpecker/pr/*` required alone
#                  means pull_request, `ci/woodpecker/push/*` alone means push.
#                  Required contexts that are ALL non-Woodpecker (GitHub
#                  Actions check names such as `test`, `lint`) mean `any`:
#                  every event counts (issue #1604). Both lanes, no required
#                  context keeps `push`; unreadable protection stops recorded
#                  dispatch (explicit probing keeps the legacy default). The
#                  FLOW_CI_EVENT line says which source decided. `--event any`
#                  may also be passed.
#   --strict-event Treat the event as a FILTER, not a preference (issue #1300):
#                  a pipeline on another event never answers. The wait-then-merge
#                  recipe uses it so a green push pipeline cannot end a wait for
#                  the required pull_request lane.
#   --wait [SECS]  Poll until the status is terminal or SECS elapse
#                  (default 600, 15s interval). Without it, report once.
#                  A wait that did NOT reach a terminal verdict never exits 0
#                  (issue #1684): `unknown` exits 2 and an expired wait exits
#                  5. A pipeline that is FOUND but whose status cannot be read
#                  yet, and a listing that fails mid-wait, are polled to the
#                  deadline rather than ending the wait.
#   --exit-code    Exit 1 on failure or stalled in every mode. Unknown and
#                  not-found exit 2 with or without this flag. A valid-ref
#                  expired wait remains 5; invalid refs are immediate 2.
#   --fallback-provider-probes  Permit labelled legacy probing ONLY when the
#                  record cannot select lanes; valid records still win.
#
# Output ends with a machine-readable contract - the failed-step lines, when
# present, immediately precede the verdict:
#   FLOW_CI_PROVIDER: <selected provider names, comma separated> | none
#   FLOW_CI_SELECTION: recorded | unknown | fallback (...) | worker (<lane>)
#   FLOW_CI_LANES: <per-provider evidence JSON> (recorded dispatch)
#   FLOW_CI_REF: <sha>
#   FLOW_CI_REPO: <owner/name|->           (issue #1262)
#   FLOW_CI_EVENT: <event> (<source>)      (issue #1262; source is `flag`,
#                                           `branch-protection: <contexts>` or
#                                           `default: <why>`)
#   FLOW_CI_PIPELINE: <number|->
#   FLOW_CI_URL: <url|->
#   FLOW_CI_WAIT: none | settled | expired (<N>s)   (issue #1262)
#   FLOW_CI_RETRYABLE: <why>           (only beside `unknown`, issue #1684: the
#                                       pipeline or listing could not be READ,
#                                       which a later look may resolve; every
#                                       other `unknown` is a final judgement)
#   FLOW_CI_RUNS: <n> (<id>:<workflow>:<event>:<result>, ...)
#                                      (GitHub Actions lane only, issue #1604:
#                                       every run the verdict aggregated)
#   FLOW_CI_FAILED_STEP: <name>        (repeated, only on failure; on the
#                                       Actions lane `workflow / job / step`)
#   FLOW_CI_STALL_CHECK: checked | unavailable (<why>)   (issue #1552; only
#                                       when a Woodpecker HTTP pipeline was
#                                       running or terminal - see below)
#   FLOW_CI_STALLED: past-timeout (<E>m > <T>m + <G>m grace)
#                  | terminal-pipeline-live-children     (issue #1552)
#   FLOW_CI_STALLED_STEP: <name>       (repeated, a step still reading running)
#   FLOW_CI_STATUS: success | failure | running | pending | stalled
#                   | not-found | unknown
#
# `stalled` (issue #1552) is a TERMINAL verdict: a workflow the server still
# lists `running` has run more than <grace> minutes past the repository's own
# timeout, measured from THAT workflow's start. Woodpecker's AGENT enforces the
# timeout per workflow, so a workflow its agent still holds cannot outlive it;
# one that does was stranded by an agent restart
# (measured on 3.19.0, cooneycw/woodpecker-baseline#2). It means "dead, kill it
# on the server", never "slow, keep waiting" - and this helper kills nothing.
# A pipeline already `killed`/`failure`/`error` whose workflow or steps still
# read `running` keeps STATUS `failure` and adds the stalled lines: the cancel
# did not land. `FLOW_CI_STALL_CHECK: unavailable` means the timeout, a running
# workflow's start or the pipeline detail could not be read, so a `running` verdict was NOT checked for
# staleness - unchecked, never "not stalled". The GitHub Actions lane runs the
# same check against GitHub's job timeout (issue #1604; see gha_stall_check).
# The woodpecker-cli lane does not run it and prints no STALL_CHECK line.
#
# The GitHub Actions lane AGGREGATES every run on the commit (issue #1604):
# any red run is failure, else any unfinished run is running, else success;
# `cancelled` is the `canceled` origin, a failed `Set up job` or default-named
# `actions/checkout` step is `precode`, and a commit whose runs were all
# skipped or neutral is `unknown`, never success.
#
# Env (test hooks - unset in normal use):
#   FLOW_CI_CURL   override the `curl` binary
#   FLOW_CI_AWS    override the `aws` binary
#   FLOW_CI_WPCLI  override the `woodpecker-cli` binary
#   FLOW_CI_GH     override the `gh` binary
#   FLOW_CI_SLEEP  override the `sleep` binary (make --wait instant in tests)
#   FLOW_CI_NOW    override "now" in epoch seconds (stalled-verdict tests)
#   FLOW_CI_STALL_GRACE_MIN  minutes past the repo timeout before `stalled`
#                  (default 10; not a test hook - a host may widen it)
#   FLOW_CI_GHA_TIMEOUT_MIN  the GitHub Actions job timeout the stall check
#                  measures against (default 360, GitHub's own default; the
#                  API does not expose a job's declared timeout-minutes)

set -uo pipefail

# A backend selector is internal only with explicit worker context. A legacy
# preset alone cannot bypass recorded planning or authorize probing (#1758).
trap 'printf "FLOW_CI_EXIT=%d\n" "$?" >&2' EXIT
_ci_compat_fallback=0
_ci_args=()
for _ci_arg in "$@"; do
    if [[ "$_ci_arg" == "--fallback-provider-probes" ]] && ! command -v python3 >/dev/null 2>&1; then
        export CPP_FLOW_CI_WORKER=1 CPP_FLOW_CI_BACKEND=probe
        _ci_compat_fallback=1
    else
        _ci_args+=("$_ci_arg")
    fi
done
set -- "${_ci_args[@]}"
_ci_original_args=("$@")

SHA=""
CHECK_PATH=""
REPO=""
PREFER_EVENT=""
EVENT_SOURCE="flag"
#: The fallback when the required lane cannot be derived. It was the ONLY
#: behaviour until #1262, which is why it stays the fallback: a repo whose
#: protection cannot be read gets exactly what it always got.
DEFAULT_EVENT="push"
WAIT_SECS=0
#: `none` without --wait; `settled` when a terminal verdict ended the wait;
#: `expired (<N>s)` when the deadline did (issue #1262). The STATUS values are
#: deliberately unchanged, so no consumer's parse breaks; this line is what
#: separates "the pipeline never registered in N seconds" from "one look found
#: nothing", which printed identical output before.
WAIT_STATE="none"
#: Why an `unknown` is worth another look (issue #1684): set only when a
#: pipeline was found with a status this helper cannot read, or a listing
#: failed mid-wait. Empty beside every other `unknown` - no credentials, no
#: provider, a zero-population Actions verdict - which no amount of polling
#: resolves, so those still end a wait at once.
RETRYABLE=""
SECRET_NAME="${CPP_WOODPECKER_SECRET:-essent-ai}"
AWS_REGION="${AWS_REGION:-us-east-1}"
WANT_EXIT_CODE=0
STRICT_EVENT=0

CURL_BIN="${FLOW_CI_CURL:-curl}"
AWS_BIN="${FLOW_CI_AWS:-}"
WPCLI_BIN="${FLOW_CI_WPCLI:-woodpecker-cli}"
GH_BIN="${FLOW_CI_GH:-gh}"
SLEEP_BIN="${FLOW_CI_SLEEP:-sleep}"

die_usage() {
    echo "flow-ci-status: $1" >&2
    echo "usage: flow-ci-status.sh [SHA] [--path <dir>] [--repo <owner/name>] [--event <e>] [--strict-event] [--wait [SECS]] [--exit-code]" >&2
    exit 2
}

while [[ $# -gt 0 ]]; do
    case "$1" in
        --fallback-provider-probes) shift ;;
        --path)        CHECK_PATH="${2:-}"; [[ -n "$CHECK_PATH" ]] || die_usage "--path needs a directory"; shift 2 ;;
        --path=*)      CHECK_PATH="${1#*=}"; shift ;;
        --repo)        REPO="${2:-}"; [[ -n "$REPO" ]] || die_usage "--repo needs owner/name"; shift 2 ;;
        --repo=*)      REPO="${1#*=}"; shift ;;
        --event)       PREFER_EVENT="${2:-}"; [[ -n "$PREFER_EVENT" ]] || die_usage "--event needs a value"; EVENT_SOURCE="flag"; shift 2 ;;
        --event=*)     PREFER_EVENT="${1#*=}"; EVENT_SOURCE="flag"; shift ;;
        --secret-name) SECRET_NAME="${2:-}"; [[ -n "$SECRET_NAME" ]] || die_usage "--secret-name needs a value"; shift 2 ;;
        --secret-name=*) SECRET_NAME="${1#*=}"; shift ;;
        --region)      AWS_REGION="${2:-}"; [[ -n "$AWS_REGION" ]] || die_usage "--region needs a value"; shift 2 ;;
        --region=*)    AWS_REGION="${1#*=}"; shift ;;
        --exit-code)   WANT_EXIT_CODE=1; shift ;;
        --strict-event) STRICT_EVENT=1; shift ;;
        --wait)
            # Optional numeric argument: `--wait` alone means the default.
            if [[ "${2:-}" =~ ^[0-9]+$ ]]; then WAIT_SECS="$2"; shift 2; else WAIT_SECS=600; shift; fi
            ;;
        --wait=*)      WAIT_SECS="${1#*=}"; [[ "$WAIT_SECS" =~ ^[0-9]+$ ]] || die_usage "--wait needs seconds"; shift ;;
        -h|--help)     sed -n '2,/^$/p' "$0"; exit 0 ;;
        -*)            die_usage "unknown argument: $1" ;;
        *)             [[ -z "$SHA" ]] || die_usage "unexpected argument: $1"; SHA="$1"; shift ;;
    esac
done

# Public mode is planned once. Workers identify their scope, and the public
# dispatcher suppresses that child line before publishing its own selection.
if [[ -n "${CPP_FLOW_CI_WORKER:-}" ]]; then
    if [[ "$CPP_FLOW_CI_WORKER" != "1" ]] || ! [[ "${CPP_FLOW_CI_BACKEND:-}" =~ ^(probe|woodpecker|github-actions)$ ]]; then
        echo "flow-ci-status: invalid internal CI worker context" >&2
        echo "FLOW_CI_SELECTION: unknown"
        echo "FLOW_CI_PROVIDER: none"
        echo "FLOW_CI_STATUS: unknown"
        exit 2
    fi
    if [[ "$_ci_compat_fallback" == "1" ]]; then
        echo "FLOW_CI_SELECTION: fallback (explicit provider probing)"
    else
        echo "FLOW_CI_SELECTION: worker ($CPP_FLOW_CI_BACKEND)"
    fi
fi

# Resolve CPP source, never parse project YAML in this consumer. Installed
# helpers may be symlinks; generated mirrors can locate their containing checkout.
if [[ "${CPP_FLOW_CI_WORKER:-}" != "1" && "$*" != "--help" && "$*" != "-h" ]]; then
    if ! command -v python3 >/dev/null 2>&1; then
        echo "flow-ci-status: provider reader unavailable; restore Python or explicitly permit fallback probing" >&2
        echo "FLOW_CI_SELECTION: unknown"
        echo "FLOW_CI_PROVIDER: none"
        echo "FLOW_CI_STATUS: unknown"
        exit 2
    fi
    exec python3 -I - "$0" "${_ci_original_args[@]}" <<'PYCODE'
import os, sys
from pathlib import Path
script = Path(sys.argv[1]).resolve()
plugin_root = os.environ.get("CLAUDE_PLUGIN_ROOT")
candidates = [*script.parents,
              *([Path(plugin_root)] if plugin_root and Path(plugin_root).is_absolute() else []),
              Path.home() / "Projects/claude-power-pack", Path("/opt/claude-power-pack"),
              Path.home() / ".claude-power-pack"]
for root in candidates:
    if (root / "lib/cicd/flow.py").is_file():
        runtime = root / ".venv/bin/python"
        if runtime.is_file() and Path(sys.prefix).resolve() != (root / ".venv").resolve():
            code = "import sys; sys.path.insert(0, sys.argv[1]); from lib.cicd.flow import status_entry; raise SystemExit(status_entry(sys.argv[2], sys.argv[3:]))"
            os.execv(str(runtime), [str(runtime), "-I", "-c", code, str(root), str(script), *sys.argv[2:]])
        sys.path.insert(0, str(root))
        from lib.cicd.flow import status_entry
        raise SystemExit(status_entry(str(script), sys.argv[2:]))
print("flow-ci-status: CPP provider reader unavailable; restore the CPP installation", file=sys.stderr)
print("FLOW_CI_SELECTION: unknown")
print("FLOW_CI_PROVIDER: none")
print("FLOW_CI_STATUS: unknown")
print("FLOW_CI_EXIT=2", file=sys.stderr)
raise SystemExit(2)
PYCODE
fi

# Selection is not evidence that a provider answered.
PROVIDER="none"
PIPELINE="-"
URL="-"
STATUS="unknown"
FAILED_STEPS=()
# The provider's TYPE for each failed step, index-aligned with FAILED_STEPS
# (issue #1342). Empty means the lane could not say - never "a code step".
FAILED_STEP_TYPES=()
# The provider's EXIT CODE for each failed step, index-aligned with
# FAILED_STEPS (issue #1411). Empty/absent means the lane could not say -
# never treated as the fetch-failure code, and never treated as evidence of
# anything else either.
FAILED_STEP_EXIT_CODES=()
# Provider cancellation marker, index-aligned with FAILED_STEPS.
FAILED_STEP_ERRORS=()
# Set when the failed-step enumeration itself failed part-way: the names that
# arrived are still reported, but an origin over a partial list is not one.
FAILED_STEPS_INCOMPLETE=0
# Stalled-pipeline evidence (issue #1552). STALL_CHECK stays empty on lanes
# that never run the check, so emit() prints nothing rather than a false
# "checked".
STALL_CHECK=""
STALLED_REASON=""
STALLED_STEPS=()
STALL_GRACE_MIN="${FLOW_CI_STALL_GRACE_MIN:-10}"
[[ "$STALL_GRACE_MIN" =~ ^[0-9]+$ ]] || STALL_GRACE_MIN=10

# The fetch-failure exit code `ci-stage-jq.py`, `ci-stage-git.py` and
# `ci-stage-make.py` all return for "could not fetch" (issue #1411) - 75,
# BSD sysexits.h's EX_TEMPFAIL. Defined once here to cite, not to invent:
# each stager defines the SAME value independently (no shared Python module
# this bash script could import from); `tests/test_ci_stage_exit_codes.py`
# pins all three against drift from this number.
readonly EX_FETCH_FAILED=75

# Exit 75 counts as a FETCH failure only from a step that declares itself a
# stager by name (`*-stage`: make-stage, jq-stage, git-stage, shellcheck-stage).
# EX_TEMPFAIL is a general sysexits code - an application test or deploy
# command may exit 75 after running the changed code, and that is a code
# failure (counter-model review, #1411). A naming convention, not a list: a
# new stager joins by its name, and nothing else can.
is_fetch_failure() {
    [[ "$2" == "$EX_FETCH_FAILED" && "$1" == *-stage ]]
}

# A step whose IMAGE could not be pulled never ran the change's code (issue
# #1508). MEASURED, not guessed: CPP repo 1 pipeline 3674 (2026-11-11,
# Woodpecker 3.19.0, a deliberate bad-image run) reported each such step as
# `type=commands state=failure exit_code=0` with the Docker daemon's own
# message in `error`. Both halves are required:
#   - exit code 0: the container never started, so no command exited. This is
#     what keeps the Docker-SOCKET error (exit 126, measured on kyle 3568) and
#     any command that really failed out of this class.
#   - one of the two measured daemon prefixes. A missing tag and an unreachable
#     registry both read `failed to resolve reference`; a missing or private
#     repository reads `pull access denied for`. Any other daemon error on a
#     never-started step (`network with name ... already exists` was measured
#     at workflow level) is NOT a pull failure and stays `code`.
# Wording is the daemon's: a Docker release that rewords it falls back to
# `code` - noisy, never an excused code failure. The origin says WHERE the
# failure happened, not whose fault it is: a change that itself points a step
# at a bad image reads precode too, exactly as a change that breaks `clone` does.
is_image_pull_failure() {
    [[ "$1" == "0" ]] || return 1
    [[ "$2" == "Error response from daemon: failed to resolve reference "* \
        || "$2" == "Error response from daemon: pull access denied for "* ]]
}

# WHERE a failure happened, not only which step (issue #1342). A red `clone`
# step - the checkout that runs before any of the change's code - read exactly
# like a red test suite, so a worker debugged its own diff for a network blip.
# Pre-code is decided by the provider's step TYPE (`clone` on Woodpecker) OR
# its EXIT CODE (issue #1411: `EX_FETCH_FAILED` from a `commands`-type stager
# step, e.g. `jq-stage`) - never by a list of step names: a name list is a
# hardcoded universe, and a step renamed or added later would silently fall
# outside it. The exit-code check does not require a `clone` type (a fetch
# failure is never that type) and does not replace it (a `clone` failure
# carries no exit code of this convention at all) - the two signals name
# disjoint step shapes.
#
# The ORIGIN line is what keeps the marker's ABSENCE from being read as
# evidence. Without it, "no FLOW_CI_PRECODE_FAILURE line" would mean "a code
# failure" on every lane that cannot classify at all - GitHub Actions, whose
# checkout is a step inside a job, or a CLI whose template gave no type. Those
# report `unknown`, which is a different answer from `code`. A step with NO
# type, NO exit code and NO cancellation marker is unknown; a step with a type but
# no exit code (the common case - only a fetch failure sets this convention)
# is classified by type alone, exactly as before.
# Cancellation takes precedence over type/exit code. Only a homogeneous known
# category gets its own origin; known combinations are mixed, missing evidence
# remains unknown. The origin line alone surfaces cancellation.
failure_origin() {
    local i n="${#FAILED_STEPS[@]}" precode=0 code=0 canceled=0 t ec
    if [[ "$n" -eq 0 || "$FAILED_STEPS_INCOMPLETE" -eq 1 ]]; then echo "unknown"; return; fi
    for (( i = 0; i < n; i++ )); do
        t="${FAILED_STEP_TYPES[$i]:-}"
        ec="${FAILED_STEP_EXIT_CODES[$i]:-}"
        if [[ "${FAILED_STEP_ERRORS[$i]:-}" == "Canceled" ]]; then
            canceled=$(( canceled + 1 ))
        elif [[ "$t" == "clone" ]] || is_fetch_failure "${FAILED_STEPS[$i]}" "$ec" \
            || is_image_pull_failure "$ec" "${FAILED_STEP_ERRORS[$i]:-}"; then
            precode=$(( precode + 1 ))
        elif [[ -n "$t" ]]; then
            code=$(( code + 1 ))
        else
            echo "unknown"; return
        fi
    done
    if [[ "$canceled" -eq "$n" ]]; then echo "canceled"
    elif [[ "$precode" -eq "$n" ]]; then echo "precode"
    elif [[ "$code" -eq "$n" ]]; then echo "code"
    else echo "mixed"
    fi
}

#: NEGATIVE-CONTROL: controls/flow-ci-status-wait
#: A --wait must not end, exit 0, on a pipeline it found but could not read
#: (issue #1684).
#: NEGATIVE-CONTROL: controls/flow-ci-status-gha
#: A red GitHub Actions run must surface whatever its list position, and a
#: repo requiring only non-Woodpecker checks must not read not-found (#1604).
#: NEGATIVE-CONTROL: controls/flow-ci-status-stalled
#: A server-listed `running` past the repo timeout is dead, not slow (issue #1552).
#: NEGATIVE-CONTROL: controls/flow-ci-status-cancellation
#: Provider Canceled errors are distinct from code failures (issue #1486).
#: NEGATIVE-CONTROL: controls/flow-ci-status
#: ADR 0008 row 10, class G: FLOW_CI_STATUS decides Step 7a's deploy-or-stop,
#: and nothing re-derives it (issue #1411). The control answers this script's
#: curl from files through a stub on PATH, varying only a failed step's
#: exit_code, and checks that exit 75 (EX_FETCH_FAILED) reports precode while
#: exit 1 still reports code. Since #1508 it also varies the
#: step's error text: a measured image-pull failure reports precode while a
#: Docker-socket error and a bare exit 126 still report code. See its `limits`.

emit() {
    echo "FLOW_CI_PROVIDER: $PROVIDER"
    echo "FLOW_CI_REF: ${SHA:--}"
    echo "FLOW_CI_REPO: ${REPO:--}"
    echo "FLOW_CI_EVENT: ${PREFER_EVENT:-$DEFAULT_EVENT} (${EVENT_SOURCE}$( (( STRICT_EVENT )) && echo '; strict'))"
    echo "FLOW_CI_PIPELINE: $PIPELINE"
    echo "FLOW_CI_URL: $URL"
    echo "FLOW_CI_WAIT: $WAIT_STATE"
    [[ -n "${GHA_RUNS_LINE:-}" ]] && echo "FLOW_CI_RUNS: $GHA_RUNS_LINE"
    for step in ${FAILED_STEPS+"${FAILED_STEPS[@]}"}; do
        echo "FLOW_CI_FAILED_STEP: $step"
    done
    if [[ "$STATUS" == "failure" ]]; then
        local i
        for (( i = 0; i < ${#FAILED_STEPS[@]}; i++ )); do
            [[ "${FAILED_STEP_ERRORS[$i]:-}" == "Canceled" ]] && continue
            if [[ "${FAILED_STEP_TYPES[$i]:-}" == "clone" ]] \
                || is_fetch_failure "${FAILED_STEPS[$i]}" "${FAILED_STEP_EXIT_CODES[$i]:-}" \
                || is_image_pull_failure "${FAILED_STEP_EXIT_CODES[$i]:-}" "${FAILED_STEP_ERRORS[$i]:-}"; then
                echo "FLOW_CI_PRECODE_FAILURE: ${FAILED_STEPS[$i]}"
            fi
        done
        echo "FLOW_CI_FAILURE_ORIGIN: $(failure_origin)"
    fi
    [[ -n "$STALL_CHECK" ]] && echo "FLOW_CI_STALL_CHECK: $STALL_CHECK"
    if [[ -n "$STALLED_REASON" ]]; then
        echo "FLOW_CI_STALLED: $STALLED_REASON"
        for step in ${STALLED_STEPS+"${STALLED_STEPS[@]}"}; do
            echo "FLOW_CI_STALLED_STEP: $step"
        done
    fi
    [[ "$STATUS" == "unknown" && -n "$RETRYABLE" ]] && echo "FLOW_CI_RETRYABLE: $RETRYABLE"
    echo "FLOW_CI_STATUS: $STATUS"
    if [[ "$WANT_EXIT_CODE" -eq 1 && ( "$STATUS" == "failure" || "$STATUS" == "stalled" ) ]]; then
        exit 1
    fi
    # A wait that was asked for and did not reach a terminal verdict must not
    # exit 0 (issue #1684). Expiry has priority over the unknown/not-found
    # exit 2 below: a valid-ref wait that exhausted its window remains 5.
    if [[ "$WAIT_SECS" -gt 0 ]]; then
        if [[ "$WAIT_STATE" == expired* ]]; then
            echo "flow-ci-status: the --wait window of ${WAIT_SECS}s expired with status '$STATUS' (exit 5)" >&2
            exit 5
        fi
    fi
    if [[ "$STATUS" == "unknown" || "$STATUS" == "not-found" ]]; then
        exit 2
    fi
    exit 0
}

# ── Resolve checkout, SHA, repo ────────────────────────────────────────────
[[ -n "$CHECK_PATH" ]] || CHECK_PATH="$PWD"
if [[ ! -d "$CHECK_PATH" ]]; then
    echo "flow-ci-status: checkout not found: $CHECK_PATH (unknown; exit 2)" >&2
    emit
fi

# Full nonlocal SHAs are legitimate provider queries. Everything else must
# resolve to a commit before any credential lookup, provider request or wait.
if [[ "$SHA" =~ ^[0-9a-fA-F]{40}$ ]]; then
    SHA="$(printf '%s' "$SHA" | tr 'A-F' 'a-f')"
else
    if ! FULL="$(git -C "$CHECK_PATH" rev-parse --verify --end-of-options "${SHA:-HEAD}^{commit}" 2>/dev/null)" \
            || ! [[ "$FULL" =~ ^[0-9a-f]{40}$ ]]; then
        echo "flow-ci-status: commit ref unreadable; name the full commit SHA" >&2
        STATUS="unknown"
        emit
    fi
    SHA="$FULL"
fi

# IN THE DECLARED CHECKOUT, never the caller's cwd (issue #1262). `gh repo
# view` has no -C, so it answered for whatever repository the Bash process
# happened to be standing in - measured: invoked from a kyle clone with
# `--path` naming a CPP checkout, it resolved `cooneycw/kyle`. The SHA was
# anchored to the declared checkout and the repository was not, which is two
# answers about two different trees presented as one.
if [[ -z "$REPO" ]]; then
    REPO="$(cd "$CHECK_PATH" 2>/dev/null && "$GH_BIN" repo view --json nameWithOwner --jq .nameWithOwner 2>/dev/null)"
fi
if [[ -z "$REPO" ]]; then
    ORIGIN="$(git -C "$CHECK_PATH" remote get-url origin 2>/dev/null)"
    # git@host:owner/name.git  or  https://host/owner/name(.git). The suffix is
    # stripped FIRST: `[^/]+?` is not a lazy quantifier in ERE, so the old
    # single expression swallowed `.git` into the name (issue #1262) and every
    # lookup then asked for `owner/name.git`.
    REPO="$(sed -E -e 's#\.git/?$##' -e 's#^.*[:/]([^/:]+/[^/:]+)$#\1#' <<<"${ORIGIN:-}")"
    [[ "$REPO" == "${ORIGIN%.git}" || "$REPO" == "$ORIGIN" ]] && REPO=""
fi
if [[ -z "$REPO" ]]; then
    echo "flow-ci-status: could not resolve owner/name for $CHECK_PATH (unknown; exit 2)" >&2
    emit
fi

# ── Which lane the verdict describes (issue #1262) ─────────────────────────
# A SHA pushed to a PR branch carries BOTH a push and a pull_request pipeline,
# and only one of them is what branch protection requires. The default was a
# hard-coded `push` while this repository (and kyle) require only the pr lane,
# so the helper could report the push pipeline's green over a red required
# check. So the default is now the lane the base branch REQUIRES, read from
# GitHub; when that cannot be decided the old default stands and says so.
PROTECTION_UNREADABLE=0
derive_event() {
    local default_branch contexts ctx pr=0 push=0 other=0
    if ! command -v "$GH_BIN" >/dev/null 2>&1; then
        [[ "${CPP_FLOW_CI_BACKEND:-probe}" != "probe" ]] && PROTECTION_UNREADABLE=1
        EVENT_SOURCE="default: gh unavailable, required contexts unreadable"; return
    fi
    default_branch="$("$GH_BIN" api "repos/$REPO" --jq .default_branch 2>/dev/null)"
    if [[ -z "$default_branch" ]]; then
        [[ "${CPP_FLOW_CI_BACKEND:-probe}" != "probe" ]] && PROTECTION_UNREADABLE=1
        EVENT_SOURCE="default: default branch unreadable, required contexts unreadable"; return
    fi
    local classic="" rules="" answered=0 unreadable=0 protection_source="classic"
    # stdout is the list of context names. Captured together with stderr,
    # anything gh wrote there on a SUCCESSFUL call became a required context
    # (issue #1711). stderr matters only when the call fails, to recognise a
    # 404, so a failed call is asked once more for its stderr alone - no temp
    # file whose creation could fail and change the answer. That is a second
    # question and may get a different answer: "no rule" is concluded ONLY
    # when the second call fails too and says 404. Anything else is unreadable.
    local classic_err=""
    if classic="$("$GH_BIN" api "repos/$REPO/branches/$default_branch/protection/required_status_checks" \
            --jq '((.contexts // []) + ((.checks // []) | map(.context))) | unique | .[]' 2>/dev/null)"; then
        answered=1
    elif classic_err="$("$GH_BIN" api "repos/$REPO/branches/$default_branch/protection/required_status_checks" 2>&1 >/dev/null)"; then
        classic=""; unreadable=1
    elif [[ "$classic_err" == *"(HTTP 404)"* ]]; then
        classic=""; answered=1
    else
        classic=""; unreadable=1
    fi
    if rules="$("$GH_BIN" api "repos/$REPO/rules/branches/$default_branch" \
            --jq '[.[] | select(.type == "required_status_checks") | .parameters.required_status_checks[]?.context] | unique | .[]' 2>/dev/null)"; then
        answered=1
        [[ -n "$rules" ]] && protection_source="classic + rulesets"
    else
        rules=""; unreadable=1
    fi
    if [[ "$unreadable" -eq 1 && "${CPP_FLOW_CI_BACKEND:-probe}" != "probe" ]]; then
        PROTECTION_UNREADABLE=1
        EVENT_SOURCE="unknown: required protection source unreadable on $default_branch"
        return
    fi
    if [[ "$answered" -eq 0 ]]; then
        EVENT_SOURCE="default: required contexts unreadable on $default_branch"; return
    fi
    contexts="$(printf '%s\n%s\n' "$classic" "$rules" | awk 'NF && !seen[$0]++')"
    # ONLY WOODPECKER'S OWN CONTEXTS DECIDE (counter-model review). Matching any
    # `/pr/` or `/push/` let a neighbouring provider's `other-ci/push/tests`
    # turn a pr-only repository into "both lanes required" and hand the verdict
    # back to the push pipeline.
    while IFS= read -r ctx; do
        case "$ctx" in
            ci/woodpecker/pr/*|ci/woodpecker/pull_request/*) pr=1 ;;
            ci/woodpecker/push/*) push=1 ;;
            "") ;;
            *) other=1 ;;
        esac
    done <<<"$contexts"
    local listed
    listed="$(paste -sd, <<<"$contexts")"
    [[ "$protection_source" == *rulesets* ]] && listed="${listed} [classic + rulesets]"
    # The branch NAMED, because it is the DEFAULT branch's protection that was
    # read (counter-model review): this helper resolves a commit, not a PR, so it
    # does not know which base a PR targets. A PR into a differently-protected
    # branch should pass --event; the marker says which branch decided.
    if (( pr && !push )); then
        PREFER_EVENT="pull_request"; EVENT_SOURCE="branch-protection on $default_branch: ${listed}"
    elif (( push && !pr )); then
        PREFER_EVENT="push"; EVENT_SOURCE="branch-protection on $default_branch: ${listed}"
    elif (( pr && push )); then
        EVENT_SOURCE="default: both lanes required on $default_branch (${listed})"
    elif (( other )); then
        # REQUIRED, BUT NOT WOODPECKER (issue #1604). A GitHub Actions repo
        # requires check names like `test` and `lint`, which carry no event, so
        # they cannot say which lane matters - and `push` was then a FILTER
        # under --strict-event over a repository whose PR runs are all
        # `pull_request`: /flow:merge waited out its full 1800s on every PR.
        # `any` makes every event count. That is the conservative direction:
        # with nothing saying a lane is irrelevant, a red on either one is red.
        # An EMPTY required set keeps the `push` default below - nothing is
        # required there, and a Woodpecker-only repo is unchanged.
        PREFER_EVENT="any"; EVENT_SOURCE="branch-protection on $default_branch: ${listed} (no woodpecker lane; every event counts)"
    else
        EVENT_SOURCE="default: no woodpecker lane among required contexts on $default_branch${listed:+ (${listed})}"
    fi
}
if [[ -z "$PREFER_EVENT" ]]; then
    derive_event
fi
[[ -n "$PREFER_EVENT" ]] || PREFER_EVENT="$DEFAULT_EVENT"
if [[ "$PROTECTION_UNREADABLE" -eq 1 ]]; then
    echo "flow-ci-status: required protection unreadable; pass an explicit --event only when its scope is known." >&2
    emit
fi

# ── jq preflight (issue #789) ──────────────────────────────────────────────
# The Woodpecker API lane and the GitHub Actions lane both parse JSON with jq;
# the `woodpecker-cli` lane (issue #768) does not - it asks for go-template
# output precisely so it needs no formatter. So this is a per-lane flag, NOT an
# early exit: short-circuiting here would disable the one lane that still works.
#
# Missing jq leaves the API and Actions lanes unexamined. Name that gap and
# still try the CLI lane, which does not need it. If no lane answers, unknown
# exits 2 rather than allowing a caller to mistake absence of evidence for CI.

HAVE_JQ=1
if ! command -v jq >/dev/null 2>&1; then
    HAVE_JQ=0
    echo "flow-ci-status: jq not found - the Woodpecker API and GitHub Actions lanes need it" >&2
    echo "  Trying the woodpecker-cli lane, which does not. If that is unavailable the" >&2
    echo "  verdict is 'unknown' because of a MISSING TOOL, not because of a CI result." >&2
fi

# ── Woodpecker credentials ─────────────────────────────────────────────────
# Prefer an exported token; otherwise pull host+token from AWS Secrets Manager.
# The secret is read ONCE into shell variables and never printed or argv-passed.
WP_TOKEN="${WOODPECKER_API_TOKEN:-}"
WP_SERVER="${WOODPECKER_SERVER:-${WOODPECKER_HOST:-}}"

if [[ -z "$AWS_BIN" ]]; then
    if [[ -x "$HOME/.local/bin/aws" ]]; then AWS_BIN="$HOME/.local/bin/aws"; else AWS_BIN="aws"; fi
fi

if [[ "${CPP_FLOW_CI_BACKEND:-probe}" != "github-actions" && "$HAVE_JQ" -eq 1 && ( -z "$WP_TOKEN" || -z "$WP_SERVER" ) ]]; then
    # The secret is JSON, so this resolution path needs jq too (issue #789).
    if command -v "$AWS_BIN" >/dev/null 2>&1; then
        SECRET_JSON="$("$AWS_BIN" secretsmanager get-secret-value \
            --secret-id "$SECRET_NAME" --region "$AWS_REGION" \
            --query SecretString --output text 2>/dev/null)"
        if [[ -n "$SECRET_JSON" ]]; then
            SECRET_TOKEN="$(jq -er '.WOODPECKER_API_TOKEN | select(type == "string" and length > 0)' <<<"$SECRET_JSON" 2>/dev/null)"
            SECRET_SERVER="$(jq -er '(.WOODPECKER_HOST // .WOODPECKER_URL) | select(type == "string" and length > 0)' <<<"$SECRET_JSON" 2>/dev/null)"
            if [[ -n "$SECRET_TOKEN" && -n "$SECRET_SERVER" ]]; then
                # Never send secret A's token to environment B's endpoint, or
                # environment A's token to secret B's endpoint (#1644).
                if [[ ( -n "$WP_TOKEN" && "$WP_TOKEN" != "$SECRET_TOKEN" ) \
                   || ( -n "$WP_SERVER" && "${WP_SERVER%/}" != "${SECRET_SERVER%/}" ) ]]; then
                    unset SECRET_JSON SECRET_TOKEN SECRET_SERVER WP_TOKEN WP_SERVER
                    echo "flow-ci-status: Woodpecker credential sources do not match (unknown; exit 2)" >&2
                    emit
                fi
                WP_TOKEN="$SECRET_TOKEN"
                WP_SERVER="$SECRET_SERVER"
            fi
        fi
        unset SECRET_JSON SECRET_TOKEN SECRET_SERVER
    fi
fi
WP_SERVER="${WP_SERVER%/}"

wp_api() {
    # $1 = path. Token travels in a header via --header @-, never in argv.
    printf 'Authorization: Bearer %s\n' "$WP_TOKEN" \
        | "$CURL_BIN" -s --max-time 30 -H @- -H "Accept: application/json" "${WP_SERVER}$1" 2>/dev/null
}

# Stalled-pipeline check (issue #1552). Reads ONE pipeline's detail and decides,
# from the server's own record, whether it is dead rather than slow:
#   - running past the repo timeout + grace -> STATUS=stalled (terminal);
#   - terminal pipeline with a workflow or step still `running` -> stalled
#     lines beside the existing `failure` verdict (a cancel that did not land).
# $1 = pipeline number, $2 = repo timeout in minutes ("" when unreadable).
# Never cancels or kills anything; it only reports.
wp_stall_check() {
    local number="$1" timeout_min="$2" detail detail_state live oldest now elapsed_min step
    STALLED_REASON=""; STALLED_STEPS=()
    # The population is validated as a whole (counter-model review): a
    # malformed `children` must read unavailable, never "checked, none live".
    if ! detail="$(wp_api "/api/repos/$REPO_ID/pipelines/$number")" \
        || ! jq -e '(.workflows | type == "array")
                    and all(.workflows[]; type == "object"
                            and (.state | type == "string")
                            and ((.children // []) | type == "array")
                            and all((.children // [])[]; type == "object" and (.state | type == "string")))' <<<"$detail" >/dev/null 2>&1; then
        STALL_CHECK="unavailable (pipeline detail unreadable)"
        return 0
    fi
    # Reconcile with the DETAIL's status (counter-model review): a pipeline that
    # finished between the list read and this one must not be judged on the
    # list's stale `running`.
    detail_state="$(jq -r '.status // empty' <<<"$detail" 2>/dev/null)"
    if [[ "$STATUS" == "running" && -n "$detail_state" && "$detail_state" != "running" && "$detail_state" != "started" ]]; then
        case "$detail_state" in
            success)                 STATUS="success" ;;
            failure|error|killed)    STATUS="failure" ;;
            pending|blocked|created) STATUS="pending" ;;
            *)                       STATUS="unknown"
                                     RETRYABLE="pipeline #$number found; detail status '$detail_state' is not one this helper reads" ;;
        esac
    fi
    if ! live="$(jq -er '[.workflows[] | select(.state == "running" or .state == "started")]
                         + [.workflows[] | (.children // [])[] | select(.state == "running" or .state == "started")]
                         | length' <<<"$detail" 2>/dev/null)"; then
        STALL_CHECK="unavailable (pipeline detail unreadable)"
        return 0
    fi
    case "$STATUS" in
        failure)
            STALL_CHECK="checked"
            [[ "$live" -gt 0 ]] && STALLED_REASON="terminal-pipeline-live-children" ;;
        running)
            if [[ ! "$timeout_min" =~ ^[0-9]+$ ]] || [[ "$timeout_min" -eq 0 ]]; then
                STALL_CHECK="unavailable (repo timeout unreadable)"
                return 0
            fi
            # The timeout bounds each WORKFLOW, not the pipeline (counter-model
            # review): a healthy workflow can start after a long sibling ends.
            # So measure the oldest RUNNING workflow from its own start.
            # A positive INTEGER epoch, or unreadable (counter-model review: a
            # string or fractional start reached bash arithmetic and aborted).
            if ! oldest="$(jq -er '[.workflows[] | select(.state == "running" or .state == "started") | .started]
                                  | if length == 0 then "none"
                                    elif any(.[]; (type != "number") or (. != floor) or (. <= 0)) then "unreadable"
                                    else min end' <<<"$detail" 2>/dev/null)"; then
                STALL_CHECK="unavailable (pipeline detail unreadable)"
                return 0
            fi
            case "$oldest" in
                # Nothing to time is not "inside the timeout" (counter-model review).
                none) STALL_CHECK="unavailable (no running workflow to time)"; return 0 ;;
                unreadable) STALL_CHECK="unavailable (workflow start time unreadable)"; return 0 ;;
            esac
            [[ "$oldest" =~ ^[0-9]+$ ]] || { STALL_CHECK="unavailable (workflow start time unreadable)"; return 0; }
            now="${FLOW_CI_NOW:-$(date +%s)}"
            [[ "$now" =~ ^[0-9]+$ ]] || now="$(date +%s)"
            elapsed_min=$(( (now - oldest) / 60 ))
            STALL_CHECK="checked"
            if [[ "$elapsed_min" -gt $(( timeout_min + STALL_GRACE_MIN )) ]]; then
                STATUS="stalled"
                STALLED_REASON="past-timeout (${elapsed_min}m > ${timeout_min}m + ${STALL_GRACE_MIN}m grace)"
            fi ;;
        *) return 0 ;;
    esac
    if [[ -n "$STALLED_REASON" ]]; then
        while IFS= read -r step; do
            [[ -n "$step" ]] && STALLED_STEPS+=("$step")
        done < <(jq -r '.workflows[] | (.children // [])[] | select(.state == "running" or .state == "started") | .name' <<<"$detail" 2>/dev/null)
    fi
    return 0
}

# ── Woodpecker lookup ──────────────────────────────────────────────────────
if [[ "${CPP_FLOW_CI_BACKEND:-probe}" != "github-actions" && "$HAVE_JQ" -eq 1 && -n "$WP_TOKEN" && -n "$WP_SERVER" ]]; then
    REPO_JSON="$(wp_api "/api/repos/lookup/$REPO")"
    REPO_ID="$(jq -r '.id // empty' <<<"$REPO_JSON" 2>/dev/null)"
    # Minutes; the AGENT enforces it, which is what makes "past it" evidence
    # of a lost agent rather than of a slow job (issue #1552).
    REPO_TIMEOUT_MIN="$(jq -r '.timeout // empty' <<<"$REPO_JSON" 2>/dev/null)"
    if [[ -n "$REPO_ID" ]]; then
        PROVIDER="woodpecker"
        DEADLINE=$(( $(date +%s) + WAIT_SECS ))
        while :; do
            # Per poll, like the Actions loop: a stall answer from an earlier
            # poll is not evidence about this one (issue #1711).
            RETRYABLE=""; STALL_CHECK=""; STALLED_REASON=""; STALLED_STEPS=()
            MATCHES="$(wp_api "/api/repos/$REPO_ID/pipelines?per_page=50" \
                | jq -c --arg sha "$SHA" --arg ev "$PREFER_EVENT" --argjson strict "$STRICT_EVENT" \
                    '[.[] | select(.commit == $sha) | select($strict == 0 or $ev == "any" or .event == $ev)]
                     | sort_by(.event != $ev)            # preferred event first
                     | map({number, event, status})' 2>/dev/null)"
            COUNT="$(jq -r 'length' <<<"${MATCHES:-[]}" 2>/dev/null || echo 0)"
            if [[ "${COUNT:-0}" -gt 0 ]]; then
                PIPELINE="$(jq -r '.[0].number' <<<"$MATCHES")"
                WP_STATE="$(jq -r '.[0].status' <<<"$MATCHES")"
                URL="${WP_SERVER}/repos/${REPO_ID}/pipeline/${PIPELINE}"
                if [[ "$COUNT" -gt 1 ]]; then
                    echo "flow-ci-status: $COUNT pipelines share $SHA; reporting the '$PREFER_EVENT' one first:" >&2
                    jq -r '.[] | "  #\(.number) \(.event) \(.status)"' <<<"$MATCHES" >&2
                fi
                case "$WP_STATE" in
                    success)                 STATUS="success" ;;
                    failure|error|killed)    STATUS="failure" ;;
                    running|started)         STATUS="running" ;;
                    pending|blocked|created) STATUS="pending" ;;
                    *)                       STATUS="unknown"
                                             RETRYABLE="pipeline #$PIPELINE found; status '$WP_STATE' is not one this helper reads" ;;
                esac
            else
                PIPELINE="-"; STATUS="not-found"
            fi
            # Dead-versus-slow (issue #1552): may turn `running` into the
            # terminal `stalled`, or annotate a `failure` whose children live.
            if [[ "$PIPELINE" != "-" && ( "$STATUS" == "running" || "$STATUS" == "failure" ) ]]; then
                wp_stall_check "$PIPELINE" "$REPO_TIMEOUT_MIN"
            fi

            # Terminal, or out of patience - and SAY which (issue #1262). An
            # `unknown` that only means "could not read it yet" is NOT terminal
            # (issue #1684): it is polled like `pending`.
            if [[ "$STATUS" == "success" || "$STATUS" == "failure" || "$STATUS" == "stalled" \
                || ( "$STATUS" == "unknown" && -z "$RETRYABLE" ) ]]; then
                [[ "$WAIT_SECS" -gt 0 ]] && WAIT_STATE="settled"
                break
            fi
            if [[ "$WAIT_SECS" -eq 0 ]]; then break; fi
            if [[ "$(date +%s)" -ge "$DEADLINE" ]]; then WAIT_STATE="expired (${WAIT_SECS}s)"; break; fi
            "$SLEEP_BIN" 15
        done

        # Name the failed steps: pipeline colour cannot tell a red test suite
        # from a red deploy step, and Step 7a needs that distinction.
        if [[ "$STATUS" == "failure" && "$PIPELINE" != "-" ]]; then
            # Name, TYPE, EXIT CODE and ERROR from the one response (issues #1342,
            # #1411). A step with no `type` or `exit_code` field records an
            # empty value, which classifies as unknown (type) or simply
            # uninvolved (exit code - absence is never read as the
            # fetch-failure code). `|`, not a tab: a tab is IFS WHITESPACE,
            # which collapses an empty field and shifts the rest silently
            # (#698/#700). ONE LINE PER STEP: a newline inside the error is
            # folded to a space, or the rest of it reads as another step
            # (issue #1711).
            while IFS='|' read -r step step_type step_exit_code step_error; do
                if [[ -n "$step" ]]; then
                    FAILED_STEPS+=("$step")
                    FAILED_STEP_TYPES+=("$step_type")
                    FAILED_STEP_EXIT_CODES+=("$step_exit_code")
                    FAILED_STEP_ERRORS+=("$step_error")
                fi
            done < <(wp_api "/api/repos/$REPO_ID/pipelines/$PIPELINE" \
                | jq -r '[.workflows[]?.children[]? | select(.state=="failure" or .state=="error" or .state=="killed") | "\(.name)|\(.type // "")|\(.exit_code // "")|\(.error // "" | tostring | gsub("[\r\n]+"; " "))"] | .[]' 2>/dev/null)
        fi
        emit
    fi
fi

# ── Woodpecker CLI fallback ────────────────────────────────────────────────
if [[ "${CPP_FLOW_CI_BACKEND:-probe}" != "github-actions" ]] && command -v "$WPCLI_BIN" >/dev/null 2>&1; then
    WPCLI_ROWS="$("$WPCLI_BIN" pipeline ls --output-no-headers \
        --output 'go-template={{range .}}{{.Number}}|{{.Status}}|{{.Commit}}|{{.Event}}{{"\n"}}{{end}}' \
        --limit 50 "$REPO" 2>/dev/null)"
    WPCLI_RC=$?
    if [[ "$WPCLI_RC" -eq 0 && -n "$(sed -n '/[^[:space:]]/p' <<<"$WPCLI_ROWS")" ]]; then
        PROVIDER="woodpecker"
        # The canonical web URL needs the numeric repo id, which this lane does not have.
        URL="-"
        DEADLINE=$(( $(date +%s) + WAIT_SECS ))
        WPCLI_RELIST_FAILED=0
        while :; do
            RETRYABLE=""
            MATCHES=()
            while IFS='|' read -r number state commit event; do
                [[ "$commit" == "$SHA" && ( "$PREFER_EVENT" == "any" || "$event" == "$PREFER_EVENT" ) ]] || continue
                MATCHES+=("$number|$state|$commit|$event")
            done <<<"$WPCLI_ROWS"
            while IFS='|' read -r number state commit event; do
                (( STRICT_EVENT )) && continue
                [[ "$PREFER_EVENT" == "any" ]] && continue   # the first pass took every event
                [[ "$commit" == "$SHA" && "$event" != "$PREFER_EVENT" ]] || continue
                MATCHES+=("$number|$state|$commit|$event")
            done <<<"$WPCLI_ROWS"

            COUNT="${#MATCHES[@]}"
            if [[ "$WPCLI_RELIST_FAILED" -eq 1 ]]; then
                # The re-listing failed mid-wait (issue #1684). This used to
                # END the wait with `unknown` and exit 0 while the pipeline it
                # had already found was still running. It says nothing about
                # the pipeline, so the last PIPELINE stands and the next poll
                # asks again.
                STATUS="unknown"
                RETRYABLE="the pipeline listing failed mid-wait"
            elif [[ "$COUNT" -gt 0 ]]; then
                IFS='|' read -r PIPELINE WP_STATE _ _ <<<"${MATCHES[0]}"
                if [[ "$COUNT" -gt 1 ]]; then
                    echo "flow-ci-status: $COUNT pipelines share $SHA; reporting the '$PREFER_EVENT' one first:" >&2
                    for match in "${MATCHES[@]}"; do
                        IFS='|' read -r MATCH_NUMBER MATCH_STATE _ MATCH_EVENT <<<"$match"
                        echo "  #$MATCH_NUMBER $MATCH_EVENT $MATCH_STATE" >&2
                    done
                fi
                case "$WP_STATE" in
                    success)                 STATUS="success" ;;
                    failure|error|killed)    STATUS="failure" ;;
                    running|started)         STATUS="running" ;;
                    pending|blocked|created) STATUS="pending" ;;
                    *)                       STATUS="unknown"
                                             RETRYABLE="pipeline #$PIPELINE found; status '$WP_STATE' is not one this helper reads" ;;
                esac
            else
                PIPELINE="-"; STATUS="not-found"
            fi

            # Terminal, or out of patience - and SAY which (issue #1262); a
            # retryable `unknown` is polled, not terminal (issue #1684).
            if [[ "$STATUS" == "success" || "$STATUS" == "failure" \
                || ( "$STATUS" == "unknown" && -z "$RETRYABLE" ) ]]; then
                [[ "$WAIT_SECS" -gt 0 ]] && WAIT_STATE="settled"
                break
            fi
            if [[ "$WAIT_SECS" -eq 0 ]]; then break; fi
            if [[ "$(date +%s)" -ge "$DEADLINE" ]]; then WAIT_STATE="expired (${WAIT_SECS}s)"; break; fi
            "$SLEEP_BIN" 15
            WPCLI_ROWS="$("$WPCLI_BIN" pipeline ls --output-no-headers \
                --output 'go-template={{range .}}{{.Number}}|{{.Status}}|{{.Commit}}|{{.Event}}{{"\n"}}{{end}}' \
                --limit 50 "$REPO" 2>/dev/null)"
            WPCLI_RC=$?
            WPCLI_RELIST_FAILED=0
            if [[ "$WPCLI_RC" -ne 0 || -z "$(sed -n '/[^[:space:]]/p' <<<"$WPCLI_ROWS")" ]]; then
                WPCLI_RELIST_FAILED=1
            fi
        done

        if [[ "$STATUS" == "failure" && "$PIPELINE" != "-" ]]; then
            # Captured, not process-substituted, so the exit status is seen. A
            # call that printed some rows and then failed keeps the names it
            # gave (the pre-#1342 behaviour) but cannot vouch that the list is
            # complete, so the origin is unknown (counter-model review pass 2).
            if ! WPCLI_STEP_ROWS="$("$WPCLI_BIN" pipeline ps --format '{{ .step.Name }}|{{ .step.State }}
' "$REPO" "$PIPELINE" 2>/dev/null)"; then
                FAILED_STEPS_INCOMPLETE=1
            fi
            while IFS='|' read -r step state; do
                case "$state" in
                    failure|error|killed) [[ -n "$step" ]] && FAILED_STEPS+=("$step") ;;
                esac
            done <<<"$WPCLI_STEP_ROWS"
            # The step TYPE comes from a SEPARATE call (issue #1342). `.step.Type`
            # is untested against a real woodpecker-cli; folded into the call
            # above, a template that cannot render it would erase the failed-step
            # NAMES too. Here a failed or partial answer only leaves a type empty,
            # which reports `unknown`.
            # Plain rows, not an associative array: `declare -A` is bash 4+.
            # A NON-ZERO exit discards the rows even when some were printed: a
            # partial answer is not a classification (counter-model review).
            if ! WPCLI_TYPE_ROWS="$("$WPCLI_BIN" pipeline ps --format '{{ .step.Name }}|{{ .step.Type }}
' "$REPO" "$PIPELINE" 2>/dev/null)"; then
                WPCLI_TYPE_ROWS=""
            fi
            # The join is by NAME, the only identity these rows carry. A name
            # that appears with two different types (the same step name in two
            # workflows) cannot say which one failed, so it stays unknown rather
            # than borrowing a neighbour's type (counter-model review).
            for step in ${FAILED_STEPS+"${FAILED_STEPS[@]}"}; do
                found_type=""
                seen=0
                while IFS='|' read -r row_step row_type; do
                    [[ "$row_step" == "$step" ]] || continue
                    if [[ "$seen" -eq 0 ]]; then
                        found_type="$row_type"; seen=1
                    elif [[ "$row_type" != "$found_type" ]]; then
                        found_type=""; break
                    fi
                done <<<"$WPCLI_TYPE_ROWS"
                FAILED_STEP_TYPES+=("$found_type")
            done
            # Error is isolated from names and types too: a failed or partial
            # template response must not erase names or lend cancellation to
            # another workflow's identically named step.
            if ! WPCLI_ERROR_ROWS="$("$WPCLI_BIN" pipeline ps --format '{{ .step.Name }}|{{ .step.Error }}
' "$REPO" "$PIPELINE" 2>/dev/null)"; then
                WPCLI_ERROR_ROWS=""
            fi
            for step in ${FAILED_STEPS+"${FAILED_STEPS[@]}"}; do
                found_error=""
                seen=0
                while IFS='|' read -r row_step row_error; do
                    [[ "$row_step" == "$step" ]] || continue
                    if [[ "$seen" -eq 0 ]]; then
                        found_error="$row_error"; seen=1
                    elif [[ "$row_error" != "$found_error" ]]; then
                        found_error=""; break
                    fi
                done <<<"$WPCLI_ERROR_ROWS"
                FAILED_STEP_ERRORS+=("$found_error")
            done
        fi
        emit
    fi
fi

# ── GitHub Actions fallback ────────────────────────────────────────────────
# EVERY RUN ON THE COMMIT DECIDES, NOT ONE (issue #1604). A commit on an
# Actions repository carries one run per WORKFLOW - `lint`, `test`, ... - and
# this lane used to take `.[0]`: on one SHA `[success, cancelled]` read
# success and `[cancelled, success]` read failure, so a green lint workflow
# could hide a red test workflow depending on list order. Now:
#
#   - the runs considered are the event's: a FILTER under --strict-event, a
#     PREFERENCE otherwise (the preferred event's runs when any exist, else
#     all), and every run when the event is `any`;
#   - any red run is failure (fail fast: the wait ends on the first red);
#     else any unfinished run is running; else a success is success;
#   - `skipped` and `neutral` PASS, as GitHub branch protection treats them,
#     but a commit whose runs ALL skipped is `unknown`: nothing ran, so a
#     green would rest on nothing (the ADR 0008 zero-population rule);
#   - `cancelled` is red with the `canceled` origin, never a code failure;
#     every other completed conclusion (failure, timed_out, startup_failure,
#     action_required, and any value GitHub adds later) is red.
#
# FLOW_CI_PIPELINE / FLOW_CI_URL name the run that DECIDED the verdict, and
# FLOW_CI_RUNS lists every run considered, so the aggregate is auditable.
#: The listing's cap. A listing that comes back AT the cap may have left runs
#: out, so a green over it is not a green over the commit (counter-model
#: review): `success` is then reported `unknown`. A red seen is still red.
GHA_RUN_LIMIT=100
gha_runs() {
    "$GH_BIN" run list --repo "$REPO" --commit "$SHA" --limit "$GHA_RUN_LIMIT" \
        --json status,conclusion,databaseId,url,event,workflowName,startedAt 2>/dev/null
}
gha_verdict() {
    jq -c --arg ev "$PREFER_EVENT" --argjson strict "$STRICT_EVENT" '
        def cls: if .status != "completed" then "running"
                 elif .conclusion == "success" then "success"
                 elif (.conclusion == "skipped" or .conclusion == "neutral") then "pass"
                 elif .conclusion == "cancelled" then "canceled"
                 else "red" end;
        (if $ev == "any" then .
         elif $strict == 1 then map(select(.event == $ev))
         else (map(select(.event == $ev)) as $p | if ($p | length) > 0 then $p else . end)
         end) | map(. + {cls: cls}) as $runs
        | ($runs | map(select(.cls == "red" or .cls == "canceled"))) as $red
        | ($runs | map(select(.cls == "running"))) as $live
        | ($runs | map(select(.cls == "success"))) as $ok
        | {runs: $runs,
           red: $red,
           live: $live,
           status: (if ($runs | length) == 0 then "not-found"
                    elif ($red | length) > 0 then "failure"
                    elif ($live | length) > 0 then "running"
                    elif ($ok | length) > 0 then "success"
                    else "unknown" end),
           decide: (($red + $live + $ok + $runs) | .[0] // null)}' <<<"$1" 2>/dev/null
}
# Failed jobs and steps of ONE red run, as `name|type|error` rows. The name is
# `workflow / job / step`, because two workflows may share a job name. TYPE is
# `clone` (pre-code) only for the two step names GitHub itself generates
# before a job's own code: `Set up job`, and `Run actions/checkout@<ref>` - the
# default name of a checkout step. A checkout step the workflow renamed reads
# `commands`; the step list carries no type, so the NAME is the only evidence
# there is, and a guessed pattern (`*checkout*`) would send a red
# `test checkout flow` step to the infrastructure. A job that failed with no
# step evidence has an EMPTY type, which classifies unknown, never code.
#
# FIELDS ARE SEPARATED BY US (0x1f), NOT `|` (counter-model review): a job
# named `unit | integration` split its own name across fields and turned a
# precode checkout failure into `code`. US is not IFS whitespace, so an empty
# field survives the split, and no workflow or job name carries it.
#
# A PARTIAL ANSWER IS SAID, NOT INFERRED (counter-model review). This runs in
# a process substitution, so a variable it sets never reaches the parent; it
# prints the sentinel row `!INCOMPLETE` instead, and the parent sets
# FAILED_STEPS_INCOMPLETE from it. The whole job population is validated
# before any row is printed, so a malformed later job cannot leave an earlier
# row standing as a complete classification.
GHA_FS=$'\x1f'
gha_failed_rows() {
    local id="$1" wf="$2" cls="$3" jobs rows canceled=""
    [[ "$cls" == "canceled" ]] && canceled="Canceled"
    if ! jobs="$("$GH_BIN" run view "$id" --repo "$REPO" --json jobs 2>/dev/null)" \
        || ! rows="$(jq -r --arg wf "$wf" '
            def red: (. // "") as $c | $c != "" and ($c | IN("success", "skipped", "neutral") | not);
            def precode: .name == "Set up job" or (.name | startswith("Run actions/checkout@"));
            def ok: (.name | type) == "string" and ((.conclusion // "") | type) == "string";
            (.jobs | if type == "array" and all(.[]; type == "object" and ok
                         and ((.steps // []) | type == "array" and all(.[]; type == "object" and ok)))
                     then . else error("malformed job population") end)[]
            | select(.conclusion | red) | . as $j
            | [(.steps // [])[] | select(.conclusion | red)] as $fs
            | if ($fs | length) > 0 then
                  $fs[] | "\($wf) / \($j.name) / \(.name)\u001f\(if precode then "clone" else "commands" end)\u001f\(if .conclusion == "cancelled" or $j.conclusion == "cancelled" then "Canceled" else "" end)"
              else
                  "\($wf) / \($j.name)\u001f\u001f\(if $j.conclusion == "cancelled" then "Canceled" else "" end)"
              end' <<<"$jobs" 2>/dev/null)"; then
        printf '!INCOMPLETE\n'
        printf '%s%s%s%s\n' "$wf" "$GHA_FS" "$GHA_FS" "$canceled"
        return
    fi
    if [[ -z "$rows" ]]; then
        # Red with no red job: cancelled or refused before any job started.
        printf '%s%s%s%s\n' "$wf" "$GHA_FS" "$GHA_FS" "$canceled"
    else
        printf '%s\n' "$rows"
    fi
}
# Dead-versus-slow on this lane (#1552 parity). GitHub cancels a job at its
# `timeout-minutes` (default 360), so a job still `in_progress` well past it
# lost its runner. The API does not expose a job's declared timeout, so the
# threshold is GitHub's default; FLOW_CI_GHA_TIMEOUT_MIN raises it for a
# repository that declares longer timeouts (self-hosted runners allow up to
# 5 days). Jobs are read only for a run that has itself been going longer than
# the threshold - no job can be older than its run - so a healthy wait costs
# no extra API call. Unreadable evidence reports `unavailable`, never clean.
GHA_TIMEOUT_MIN="${FLOW_CI_GHA_TIMEOUT_MIN:-360}"
[[ "$GHA_TIMEOUT_MIN" =~ ^[0-9]+$ ]] || GHA_TIMEOUT_MIN=360
gha_stall_check() {
    local live="$1" now limit id wf started url jobs rows why="" name elapsed
    STALLED_REASON=""; STALLED_STEPS=(); GHA_STALLED_ID=""; GHA_STALLED_URL=""
    now="${FLOW_CI_NOW:-$(date +%s)}"
    limit=$(( (GHA_TIMEOUT_MIN + STALL_GRACE_MIN) * 60 ))
    while IFS="$GHA_FS" read -r id wf started url; do
        [[ -n "$id" ]] || continue
        if [[ ! "$started" =~ ^[0-9]+$ ]]; then why="a running run's start time is unreadable"; continue; fi
        (( now - started > limit )) || continue
        if ! jobs="$("$GH_BIN" run view "$id" --repo "$REPO" --json jobs 2>/dev/null)" \
            || ! rows="$(jq -r --arg wf "$wf" --argjson now "$now" --argjson limit "$limit" '
                # The POPULATION is validated, not just filtered (counter-model
                # review): a job with no readable status, or an old running run
                # with NO running job, leaves nothing to time - that is
                # `unavailable`, never "checked, inside its timeout".
                (.jobs | if type == "array" then . else error("no jobs") end)
                | if all(.[]; (.status | type) == "string") then . else error("job without a status") end
                | map(select(.status == "in_progress"))
                | if length == 0 then error("no running job to time") else . end
                | .[]
                | ((.startedAt // "") | try fromdateiso8601 catch error("bad startedAt")) as $s
                | select($now - $s > $limit)
                | "\($wf) / \(.name)\u001f\(($now - $s) / 60 | floor)"' <<<"$jobs" 2>/dev/null)"; then
            why="run $id has gone past the timeout with no running job that can be timed"; continue
        fi
        while IFS="$GHA_FS" read -r name elapsed; do
            [[ -n "$name" ]] || continue
            STALLED_STEPS+=("$name")
            STALLED_REASON="past-timeout (${elapsed}m > ${GHA_TIMEOUT_MIN}m + ${STALL_GRACE_MIN}m grace)"
            # The verdict names the STALLED run, not whichever run was listed
            # first (counter-model review): recovery is pointed at this URL.
            if [[ -z "$GHA_STALLED_ID" ]]; then GHA_STALLED_ID="$id"; GHA_STALLED_URL="$url"; fi
        done <<<"$rows"
    done < <(jq -r '.[] | "\(.databaseId)\u001f\(.workflowName // "?")\u001f\((.startedAt // "") | try fromdateiso8601 catch "")\u001f\(.url // "-")"' <<<"$live" 2>/dev/null)
    if [[ -n "$STALLED_REASON" ]]; then
        STALL_CHECK="checked"; STATUS="stalled"
        PIPELINE="$GHA_STALLED_ID"; URL="${GHA_STALLED_URL:--}"
    elif [[ -n "$why" ]]; then STALL_CHECK="unavailable ($why)"
    else STALL_CHECK="checked"; fi
}
if [[ "${CPP_FLOW_CI_BACKEND:-probe}" != "woodpecker" && "$HAVE_JQ" -eq 1 ]] && command -v "$GH_BIN" >/dev/null 2>&1; then
    if ! ALL_RUNS="$(gha_runs)"; then ALL_RUNS=""; fi
    if [[ -n "$ALL_RUNS" ]] && jq -e 'type == "array"' <<<"$ALL_RUNS" >/dev/null 2>&1 && {
        [[ "${CPP_FLOW_CI_BACKEND:-probe}" == "github-actions" ]] ||
        [[ "$(jq -r length <<<"$ALL_RUNS")" -gt 0 ]];
    }; then
        PROVIDER="github-actions"
        # Every `unknown` on this lane is a final judgement (all runs skipped,
        # a capped listing), never a not-yet-readable one (issue #1684).
        RETRYABLE=""
        DEADLINE=$(( $(date +%s) + WAIT_SECS ))
        while :; do
            VERDICT="$(gha_verdict "$ALL_RUNS")"
            STATUS="$(jq -r '.status // "unknown"' <<<"$VERDICT" 2>/dev/null)"
            [[ -n "$STATUS" ]] || STATUS="unknown"
            PIPELINE="$(jq -r '.decide.databaseId // "-"' <<<"$VERDICT" 2>/dev/null)"
            URL="$(jq -r '.decide.url // "-"' <<<"$VERDICT" 2>/dev/null)"
            [[ -n "$PIPELINE" ]] || PIPELINE="-"
            [[ -n "$URL" ]] || URL="-"
            if [[ "$STATUS" == "success" \
                && "$(jq -r 'if type == "array" then length else 0 end' <<<"$ALL_RUNS" 2>/dev/null)" -ge "$GHA_RUN_LIMIT" ]]; then
                echo "flow-ci-status: the run listing hit its cap of $GHA_RUN_LIMIT on ${SHA:0:12}; runs beyond it were not examined, so this green is not complete" >&2
                STATUS="unknown"
            fi
            STALL_CHECK=""; STALLED_REASON=""; STALLED_STEPS=()
            if [[ "$STATUS" == "running" ]]; then
                gha_stall_check "$(jq -c '.live' <<<"$VERDICT")"
            fi
            if [[ "$STATUS" == "success" || "$STATUS" == "failure" || "$STATUS" == "stalled" || "$STATUS" == "unknown" ]]; then
                [[ "$WAIT_SECS" -gt 0 ]] && WAIT_STATE="settled"
                break
            fi
            if [[ "$WAIT_SECS" -eq 0 ]]; then break; fi
            if [[ "$(date +%s)" -ge "$DEADLINE" ]]; then WAIT_STATE="expired (${WAIT_SECS}s)"; break; fi
            "$SLEEP_BIN" 15
            ALL_RUNS="$(gha_runs)"
            [[ -n "$ALL_RUNS" ]] || ALL_RUNS="[]"
        done
        GHA_RUNS_LINE="$(jq -r '.runs | "\(length)" + (if length > 0 then " (" + (map("\(.databaseId):\(.workflowName // "?"):\(.event):\(if .status == "completed" then .conclusion else .status end)") | join(", ")) + ")" else "" end)' <<<"$VERDICT" 2>/dev/null)"
        if [[ "$STATUS" == "unknown" \
            && "$(jq -r '(.runs | length) > 0 and all(.runs[]; .cls == "pass")' <<<"$VERDICT" 2>/dev/null)" == "true" ]]; then
            echo "flow-ci-status: every run on ${SHA:0:12} was skipped or neutral - nothing ran, so this is not a success" >&2
        fi
        if [[ "$STATUS" == "failure" ]]; then
            while IFS="$GHA_FS" read -r id wf cls; do
                [[ -n "$id" ]] || continue
                while IFS="$GHA_FS" read -r step step_type step_error; do
                    [[ -n "$step" ]] || continue
                    if [[ "$step" == "!INCOMPLETE" ]]; then FAILED_STEPS_INCOMPLETE=1; continue; fi
                    FAILED_STEPS+=("$step")
                    FAILED_STEP_TYPES+=("$step_type")
                    FAILED_STEP_EXIT_CODES+=("")
                    FAILED_STEP_ERRORS+=("$step_error")
                done < <(gha_failed_rows "$id" "$wf" "$cls")
            done < <(jq -r '.red[] | "\(.databaseId)\u001f\(.workflowName // "?")\u001f\(.cls)"' <<<"$VERDICT" 2>/dev/null)
        fi
        emit
    fi
fi

echo "flow-ci-status: no selected CI lane answered for $REPO @ ${SHA:0:12} (unknown)" >&2
emit
