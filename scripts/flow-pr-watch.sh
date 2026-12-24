#!/usr/bin/env bash
# flow-pr-watch.sh - Watch ONE PR's pipeline to a CLASSIFIED verdict (issue #788).
#
# Problem:
#   In a wave, the merge-queue critic clears a PR's queue position, the PR's next
#   pipeline runs, and NOTHING watches the result. On the kyle-completion wave
#   (2026-09-05) the owner noticed a red pipeline on a cleared PR before the
#   critic did: the clearance stood unrevised over a red run, because issuing it
#   is where the critic's attention ended.
#
#   Colour alone is not the answer either. A red on a cleared PR is one of three
#   things, and the wrong response to each is expensive:
#
#     cancelled  A superseding push killed the run mid-flight. NOT a defect;
#                re-pushing it only lengthens the queue.
#     flake      A test already on the wave's declared-flaky list. Treating it as
#                the PR's defect stalls a clean merge.
#     red        A real failure. Retrying until it wins hides the defect; the
#                worker should hear the failing test names and assertions.
#
#   Triage was done by hand all evening: `pipeline ps` for the failed step,
#   `pipeline log show` for the pytest summary, then a comparison against the
#   wave's flake baseline and the commit history. Each class has a MECHANICAL
#   signature, so the classification is automatable and this helper automates it.
#
# What it does NOT do, deliberately:
#   - It does not decide what is a flake. That stays a human/critic judgment,
#     recorded in the baseline file; the helper only reports whether the failures
#     are all inside the declared set.
#   - It does not retry, re-push, or merge anything. It reports; the worker acts.
#
# Run it as a BACKGROUND call after issuing a clearance: it blocks until the
# pipeline is terminal and then exits, so the harness re-invokes the critic with
# the verdict in hand - the same wake shape as `flow-wave-mailbox.sh watch`. The
# critic then revises the clearance EXPLICITLY rather than leaving a stale CLEAR
# standing over a red.
#
# Why the check rollup, not `pipeline ls`:
#   For a `pull_request` event Woodpecker records the TARGET branch, not the
#   head - so a branch grep over `pipeline ls` finds the wrong run, or none.
#   GitHub's status-check rollup on the PR head carries the pipeline's own URL,
#   which is the only link from "this PR right now" to "that pipeline number"
#   that cannot drift. The CLI lane below is a fallback and anchors on the exact
#   head SHA, never on list position (the #766/#516 lesson).
#
# Usage:
#   flow-pr-watch.sh <pr-number> [--repo <owner/name>] [--timeout <s>]
#                    [--interval <s>] [--context <ctx>] [--baseline <file>]
#                    [--path <checkout>] [--fallback-provider-probes]
#
#   <pr-number>     The PR to watch (required).
#   --repo          owner/name override; default resolved from `gh`, else the
#                   checkout's origin remote.
#   --timeout <s>   Give up after S seconds (default 1800). `--timeout 0` reads
#                   once and reports whatever state it finds - no blocking.
#   --interval <s>  Poll interval (default 15).
#   --context <ctx> Scope to one context required by the PR base. Default:
#                   every required context for the recorded provider list.
#   --fallback-provider-probes  Permit labelled legacy Woodpecker probing only
#                   when the canonical record cannot select lanes.
#   --baseline <f>  Declared-flaky test ids, one per line; `#` comments and blank
#                   lines ignored. Default:
#                   <checkout>/.claude/flow-flake-baseline.txt when it exists.
#                   An entry may be a full id (`tests/test_x.py::test_y`) or a
#                   bare test name (`test_y`), which matches any id whose last
#                   `::` component equals it.
#   --path <dir>    Checkout used to resolve the repo and the default baseline -
#                   DECLARED by the caller, never inferred (issue #614, the #592
#                   rule): the Bash process cwd drifts on any earlier `cd`.
#                   Default: process cwd.
#
#: NEGATIVE-CONTROL: controls/flow-pr-watch
#
# Output ends with a machine-readable contract - detail lines first, verdict last
# (the flow-wave-mailbox shape, which the issue's own proposal uses):
#   FLOW_PR_WATCH_PR=<number>
#   FLOW_PR_WATCH_HEAD=<sha|->
#   FLOW_PR_WATCH_PIPELINE=<number|->
#   FLOW_PR_WATCH_URL=<url|->
#   FLOW_PR_WATCH_SUPERSEDED_BY=<number|->    (set whenever a newer run exists)
#   FLOW_PR_WATCH_FAILED=<test ids, space-separated|->  (flake and red)
#   FLOW_PR_WATCH_SCRAPE_SCOPE=summary | whole-log   which region the ids came
#                   from. `whole-log` means pytest printed no summary to bound
#                   to, so the set may include lines a negative control echoed
#                   on purpose - unbounded, and said so rather than silently.
#   FLOW_PR_WATCH_ATTRIBUTION=single-summary-region | unresolved (<N> summary regions)
#                   | unbounded (no summary region)   (issue #1262) whether the
#                   ids can be attributed to ONE run. A control that echoes its
#                   BAD case with pytest's own summary header and totals is
#                   byte-for-byte a second run, so more than one region is
#                   UNRESOLVED - not "the first" or "the last", both of which
#                   lose a real failure somewhere. Unresolved attribution reports unknown;
#                   these ids must not be baselined blind.
#   FLOW_PR_WATCH_SUMMARY_FAILED=<count|->  pytest's OWN failure count, read
#                   from its summary line independently of the scrape, so the
#                   two can be seen to disagree. `-` when there is no summary.
#   FLOW_PR_WATCH_BASELINE=<file|->
#   FLOW_PR_WATCH_ASSERT=<test id>: <first `E` line>    (repeated, red only)
#   FLOW_PR_WATCH: green | cancelled | flake | red | timeout | unknown
#
# Exit codes - the same convention as the mailbox watch, and NO new code for a
# new verdict (the #674 rule):
#   0  green, cancelled, flake, unknown   nothing for the caller to fix
#   1  red                                a real failure the worker must hear
#   2  usage error
#   5  timeout                            the pipeline never reached a verdict
#
# `unknown` exits 0 because this helper is ADVISORY and FAIL-OPEN: no `gh`, no
# CLI, no credentials, no pipeline for the head - all report `unknown` rather
# than manufacturing a verdict. A watch that cannot see must never be the reason
# a wave stops.
#
# Cancellation is deliberately conjunctive: a superseding run must exist AND the
# watched run must carry the kill signature (server state `killed`, or every
# stopped step sharing one timestamp with no pytest summary in the log). Either
# half alone would excuse a genuine defect that merely happened to be re-pushed
# over - the expensive direction of this error.
#
# Env (test hooks - unset in normal use):
#   FLOW_PR_WATCH_GH      override the `gh` binary
#   FLOW_PR_WATCH_WPCLI   override the `woodpecker-cli` binary
#   FLOW_PR_WATCH_SLEEP   override `sleep` (makes polling instant in tests)

#: NEGATIVE-CONTROL: controls/flow-pr-watch-actions
set -uo pipefail
_watch_args=()
for _watch_arg in "$@"; do
    if [[ "$_watch_arg" == "--fallback-provider-probes" ]] && ! command -v python3 >/dev/null 2>&1; then
        export CPP_FLOW_PR_WATCH_BACKEND=probe
    else
        _watch_args+=("$_watch_arg")
    fi
done
set -- "${_watch_args[@]}"
_watch_original_args=("$@")
if [[ "${CPP_FLOW_PR_WATCH_BACKEND:-}" == "probe" ]]; then
    echo "FLOW_PR_WATCH_SELECTION=fallback (explicit provider probing)"
fi


# Exit status on stderr, last thing written, so it survives `| tail` (issue #1031).
# Invoked only via the `trap` calls below; shellcheck cannot see that.
# shellcheck disable=SC2317,SC2329
signal_exit() {
    trap - EXIT
    printf 'FLOW_PR_WATCH_EXIT=%d\n' "$1" >&2
    exit "$1"
}
trap 'signal_exit 143' TERM
trap 'signal_exit 130' INT
trap 'signal_exit 129' HUP
trap 'printf "FLOW_PR_WATCH_EXIT=%d\n" "$?" >&2' EXIT

PR_NUMBER=""
WATCH_EXPECT_HEAD=""
REPO=""
TIMEOUT=1800
INTERVAL=15
CONTEXT="ci/woodpecker/pr/woodpecker"
BASELINE=""
CHECK_PATH=""

GH_BIN="${FLOW_PR_WATCH_GH:-gh}"
WPCLI_BIN="${FLOW_PR_WATCH_WPCLI:-woodpecker-cli}"
SLEEP_BIN="${FLOW_PR_WATCH_SLEEP:-sleep}"

die_usage() {
    echo "flow-pr-watch: $1" >&2
    echo "usage: flow-pr-watch.sh <pr-number> [--repo <owner/name>] [--timeout <s>] [--interval <s>] [--context <ctx>] [--baseline <file>] [--path <dir>]" >&2
    exit 2
}

while [[ $# -gt 0 ]]; do
    case "$1" in
        --fallback-provider-probes) shift ;;
        --watch-head) WATCH_EXPECT_HEAD="${2:-}"; [[ "$WATCH_EXPECT_HEAD" =~ ^[0-9a-fA-F]{40}$ ]] || die_usage "--watch-head needs a full SHA"; shift 2 ;;
        --repo)       REPO="${2:-}"; [[ -n "$REPO" ]] || die_usage "--repo needs owner/name"; shift 2 ;;
        --repo=*)     REPO="${1#*=}"; shift ;;
        --timeout)    TIMEOUT="${2:-}"; [[ "$TIMEOUT" =~ ^[0-9]+$ ]] || die_usage "--timeout needs seconds"; shift 2 ;;
        --timeout=*)  TIMEOUT="${1#*=}"; [[ "$TIMEOUT" =~ ^[0-9]+$ ]] || die_usage "--timeout needs seconds"; shift ;;
        --interval)   INTERVAL="${2:-}"; [[ "$INTERVAL" =~ ^[0-9]+$ ]] || die_usage "--interval needs seconds"; shift 2 ;;
        --interval=*) INTERVAL="${1#*=}"; [[ "$INTERVAL" =~ ^[0-9]+$ ]] || die_usage "--interval needs seconds"; shift ;;
        --context)    CONTEXT="${2:-}"; [[ -n "$CONTEXT" ]] || die_usage "--context needs a status context"; shift 2 ;;
        --context=*)  CONTEXT="${1#*=}"; [[ -n "$CONTEXT" ]] || die_usage "--context needs a status context"; shift ;;
        --baseline)   BASELINE="${2:-}"; [[ -n "$BASELINE" ]] || die_usage "--baseline needs a file"; shift 2 ;;
        --baseline=*) BASELINE="${1#*=}"; shift ;;
        --path)       CHECK_PATH="${2:-}"; [[ -n "$CHECK_PATH" ]] || die_usage "--path needs a directory"; shift 2 ;;
        --path=*)     CHECK_PATH="${1#*=}"; shift ;;
        # Print the whole comment header rather than a hand-counted line range.
        # The fixed `2,103p` silently truncated the moment the header grew - it
        # did, in this change, and --help stopped before the env-hook section.
        # Same defect and same repair as flow-wave-registry.sh (#699), and the
        # same species as the issue this change is about: a hardcoded number
        # that keeps returning a plausible answer after it stops being right.
        # `/^$/` is the first TRULY empty line, which the all-`#` header cannot
        # contain, so it tracks the header however long it gets.
        -h|--help)    sed -n '2,/^$/p' "$0" | sed 's/^# \{0,1\}//'; exit 0 ;;
        -*)           die_usage "unknown argument: $1" ;;
        *)
            [[ -z "$PR_NUMBER" ]] || die_usage "unexpected argument: $1"
            PR_NUMBER="${1#\#}"
            shift
            ;;
    esac
done

[[ -n "$PR_NUMBER" ]] || die_usage "a PR number is required"
[[ "$PR_NUMBER" =~ ^[0-9]+$ ]] || die_usage "PR number must be numeric: $PR_NUMBER"
[[ "$INTERVAL" -gt 0 ]] || INTERVAL=1

# Resolve CPP source, never parse project YAML in this consumer. Installed
# helpers may be symlinks; generated mirrors can locate their containing checkout.
if [[ -z "${CPP_FLOW_PR_WATCH_BACKEND:-}" && "$*" != "--help" && "$*" != "-h" ]]; then
    exec python3 -I - "$0" "${_watch_original_args[@]}" <<'PYCODE'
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
            code = "import sys; sys.path.insert(0, sys.argv[1]); from lib.cicd.flow import watch_entry; raise SystemExit(watch_entry(sys.argv[2], sys.argv[3:]))"
            os.execv(str(runtime), [str(runtime), "-I", "-c", code, str(root), str(script), *sys.argv[2:]])
        sys.path.insert(0, str(root))
        from lib.cicd.flow import watch_entry
        raise SystemExit(watch_entry(str(script), sys.argv[2:]))
print("flow-pr-watch: CPP provider reader unavailable; restore the CPP installation", file=sys.stderr)
print("FLOW_PR_WATCH: unknown")
print("FLOW_PR_WATCH_EXIT=2", file=sys.stderr)
raise SystemExit(2)
PYCODE
fi


HEAD_SHA="-"
PIPELINE="-"
URL="-"
SUPERSEDED_BY="-"
VERDICT="unknown"
STATE=""
FAILED_IDS=()
ASSERT_LINES=()

emit() {
    echo "FLOW_PR_WATCH_PR=$PR_NUMBER"
    echo "FLOW_PR_WATCH_HEAD=$HEAD_SHA"
    echo "FLOW_PR_WATCH_PIPELINE=$PIPELINE"
    echo "FLOW_PR_WATCH_STATE=${STATE:-unknown}"
    local kill_signature=0
    if [[ "${STATE,,}" == "killed" || "${STATE,,}" == "cancelled" || "${CANCELED_STEP:-0}" -eq 1 ]] \
       || [[ "${SIMULTANEOUS_STOP:-0}" -eq 1 && "${HAS_SUMMARY:-0}" -eq 0 ]]; then
        kill_signature=1
    fi
    if [[ "${HAS_SUMMARY:-0}" -eq 1 && "${#FAILED_IDS[@]}" -gt 0 ]]; then kill_signature=0; fi
    echo "FLOW_PR_WATCH_KILL_SIGNATURE=$kill_signature"
    echo "FLOW_PR_WATCH_URL=$URL"
    echo "FLOW_PR_WATCH_SUPERSEDED_BY=$SUPERSEDED_BY"
    if [[ "${#FAILED_IDS[@]}" -gt 0 ]]; then
        echo "FLOW_PR_WATCH_FAILED=${FAILED_IDS[*]}"
    else
        echo "FLOW_PR_WATCH_FAILED=-"
    fi
    echo "FLOW_PR_WATCH_SCRAPE_SCOPE=${SCRAPE_SCOPE:--}"
    echo "FLOW_PR_WATCH_ATTRIBUTION=${ATTRIBUTION:--}"
    echo "FLOW_PR_WATCH_SUMMARY_FAILED=${SUMMARY_FAILED:--}"
    echo "FLOW_PR_WATCH_BASELINE=${BASELINE:--}"
    for line in ${ASSERT_LINES+"${ASSERT_LINES[@]}"}; do
        echo "FLOW_PR_WATCH_ASSERT=$line"
    done
    echo "FLOW_PR_WATCH: $VERDICT"
    case "$VERDICT" in
        red)     exit 1 ;;
        timeout) exit 5 ;;
        *)       exit 0 ;;
    esac
}

# ── Resolve the checkout and the repo ──────────────────────────────────────
[[ -n "$CHECK_PATH" ]] || CHECK_PATH="$PWD"

if [[ -z "$REPO" ]]; then
    REPO="$("$GH_BIN" repo view --json nameWithOwner --jq .nameWithOwner 2>/dev/null)"
fi
if [[ -z "$REPO" && -d "$CHECK_PATH" ]]; then
    ORIGIN="$(git -C "$CHECK_PATH" remote get-url origin 2>/dev/null)"
    # git@host:owner/name.git  or  https://host/owner/name(.git)
    REPO="$(sed -E 's#^.*[:/]([^/:]+/[^/]+?)(\.git)?$#\1#' <<<"${ORIGIN:-}")"
    [[ "$REPO" == "${ORIGIN:-}" ]] && REPO=""
fi
if [[ -z "$REPO" ]]; then
    echo "flow-pr-watch: could not resolve owner/name (fail-open)" >&2
    emit
fi

# ── Resolve the baseline ───────────────────────────────────────────────────
if [[ -z "$BASELINE" && -f "$CHECK_PATH/.claude/flow-flake-baseline.txt" ]]; then
    BASELINE="$CHECK_PATH/.claude/flow-flake-baseline.txt"
fi
if [[ -n "$BASELINE" && ! -f "$BASELINE" ]]; then
    echo "flow-pr-watch: baseline file not found: $BASELINE (no id will match)" >&2
fi

# ── gh lane ────────────────────────────────────────────────────────────────
gh_pr_json() { # gh_pr_json <json-fields> <jq-filter>
    "$GH_BIN" pr view "$PR_NUMBER" --repo "$REPO" --json "$1" --jq "$2" 2>/dev/null
}

# The pipeline number and its web URL, read off the PR head's status-check
# rollup. The rollup mixes two node shapes - a commit STATUS (context/state/
# targetUrl, what Woodpecker posts) and a GitHub CHECK RUN (name/status/
# conclusion/detailsUrl) - so both are flattened to `context|url|state`. Only
# rows whose context exactly matches the named context and whose URL belongs
# to the selected provider are considered. Woodpecker prefers its latest
# pipeline. Actions can share a check name across push and PR runs on one
# head: any red wins there, then pending, then green; run number breaks ties.
rollup_pipeline() { # -> "<number>|<state>|<url>" or empty
    local fields=statusCheckRollup
    local filter='.statusCheckRollup[]? | "\(.context // .name // "")|\(.targetUrl // .detailsUrl // "")|\(.state // .conclusion // .status // "PENDING")"'
    if [[ -n "$WATCH_EXPECT_HEAD" ]]; then
        # One GraphQL snapshot binds the rollup to its head. A later PR head
        # must never supply the statuses for the pinned watch.
        fields=headRefOid,statusCheckRollup
        filter="select(.headRefOid == \"$WATCH_EXPECT_HEAD\") | $filter"
    fi
    gh_pr_json "$fields" "$filter" \
    | {
        best_num=-1
        best_rank=-1
        best=""
        while IFS='|' read -r ctx url state; do
            [[ "$ctx" == "$CONTEXT" ]] || continue
            rank=0
            if [[ "${CPP_FLOW_PR_WATCH_BACKEND:-woodpecker}" == "github-actions" ]]; then
                [[ "$url" =~ /actions/runs/([0-9]+) ]] || continue
                num="${BASH_REMATCH[1]}"
                case "$(outcome_of "$state")" in
                    failure) rank=2 ;;
                    pending) rank=1 ;;
                esac
            else
                [[ "$url" =~ /pipeline/([0-9]+) ]] || continue
                num="${BASH_REMATCH[1]}"
            fi
            if (( rank > best_rank || (rank == best_rank && num > best_num) )); then
                best_num="$num"
                best_rank="$rank"
                best="$num|$state|$url"
            fi
        done
        [[ -n "$best" ]] && echo "$best"
    }
}

# ── woodpecker-cli lane ────────────────────────────────────────────────────
have_wpcli() {
    if [[ "${CPP_FLOW_PR_WATCH_BACKEND:-woodpecker}" == "github-actions" ]]; then
        command -v "$GH_BIN" >/dev/null 2>&1
    else
        command -v "$WPCLI_BIN" >/dev/null 2>&1
    fi
}

wp_rows() {
    "$WPCLI_BIN" pipeline ls --output-no-headers \
        --output 'go-template={{range .}}{{.Number}}|{{.Status}}|{{.Commit}}|{{.Event}}{{"\n"}}{{end}}' \
        --limit 50 "$REPO" 2>/dev/null
}

# Highest-numbered pipeline whose commit is exactly $1 - anchored on the SHA,
# never on list position, because that shared list is mostly other sessions' runs.
wp_pipeline_for_sha() { # -> "<number>|<status>" or empty
    [[ "${CPP_FLOW_PR_WATCH_BACKEND:-woodpecker}" == "github-actions" ]] && return 0
    local sha="$1" best="" best_num=-1 number status commit event
    while IFS='|' read -r number status commit event; do
        [[ "$commit" == "$sha" ]] || continue
        [[ -z "$WP_EVENT" || "$event" == "$WP_EVENT" ]] || continue
        [[ "$number" =~ ^[0-9]+$ ]] || continue
        if [[ "$number" -gt "$best_num" ]]; then
            best_num="$number"
            best="$number|$status"
        fi
    done < <(wp_rows)
    [[ -n "$best" ]] && echo "$best"
}

wp_status_of() { # wp_status_of <pipeline-number> -> "<status>" or empty
    if [[ "${CPP_FLOW_PR_WATCH_BACKEND:-woodpecker}" == "github-actions" ]]; then
        "$GH_BIN" run view "$1" --repo "$REPO" --json conclusion --jq .conclusion 2>/dev/null
        return
    fi
    local want="$1" number status commit event
    while IFS='|' read -r number status commit event; do
        if [[ "$number" == "$want" ]]; then
            echo "$status"
            return 0
        fi
    done < <(wp_rows)
    return 1
}

wp_steps() { # -> "<name>|<state>|<stopped>|<PID>|<error>" lines
    if [[ "${CPP_FLOW_PR_WATCH_BACKEND:-woodpecker}" == "github-actions" ]]; then
        "$GH_BIN" run view "$1" --repo "$REPO" --json jobs --jq \
            '.jobs[] | "\(.name)|\(.conclusion // .status)|\(.completedAt // "")|\(.databaseId)|\(if .conclusion == "cancelled" then "Canceled" else "" end)"' 2>/dev/null
        return
    fi
    "$WPCLI_BIN" pipeline ps --format '{{ .step.Name }}|{{ .step.State }}|{{ .step.Stopped }}|{{ .step.PID }}|{{ .step.Error }}
' "$REPO" "$1" 2>/dev/null
}

wp_log() {
    if [[ "${CPP_FLOW_PR_WATCH_BACKEND:-woodpecker}" == "github-actions" ]]; then
        "$GH_BIN" run view "$1" --repo "$REPO" --job "$2" --log-failed 2>/dev/null \
            | sed -E 's/^[^\t]+\t[^\t]+\t[0-9]{4}-[0-9T:.Z+\-]+ ?//'
    else
        "$WPCLI_BIN" pipeline log show "$REPO" "$1" "$2" 2>/dev/null
    fi
}

# Map the named GH status context to Woodpecker's own `.Event`
# vocabulary, so the woodpecker-cli lane (which has no context field)
# stays scoped to the same lane instead of reintroducing the bug
# through its own cross-check. Woodpecker composes GitHub contexts as
# `ci/woodpecker/<short-event>/<name>`; only the two observed short
# forms are mapped - an unrecognized context leaves this lane
# unfiltered, exactly like the pre-fix behavior, rather than guessing.
resolve_wp_event() { # resolve_wp_event <context> -> event name, or empty
    local ctx="$1" short
    [[ "$ctx" =~ ^ci/woodpecker/([^/]+)/ ]] || return 0
    short="${BASH_REMATCH[1]}"
    case "$short" in
        pr)   echo "pull_request" ;;
        push) echo "push" ;;
    esac
}

# ── State mapping ──────────────────────────────────────────────────────────
# Woodpecker states and GitHub rollup states/conclusions land in one of three
# buckets. Anything unrecognized is pending, so an unknown state makes the watch
# keep waiting rather than inventing a terminal verdict.
outcome_of() {
    if [[ "${CPP_FLOW_PR_WATCH_BACKEND:-woodpecker}" == "github-actions" ]]; then
        case "${1,,}" in
            skipped|neutral) echo "success"; return ;;
        esac
    fi
    case "${1,,}" in
        success)                                            echo "success" ;;
        failure|error|killed|cancelled|timed_out|declined)  echo "failure" ;;
        *)                                                  echo "pending" ;;
    esac
}

WP_EVENT="$(resolve_wp_event "$CONTEXT")"

# ── Watch loop ─────────────────────────────────────────────────────────────
WATCH_HEAD="$(gh_pr_json headRefOid '.headRefOid')"
if [[ -z "$WATCH_HEAD" ]]; then
    echo "flow-pr-watch: could not read PR #$PR_NUMBER head from $REPO (fail-open)" >&2
    emit
fi
HEAD_SHA="$WATCH_HEAD"
if [[ -n "$WATCH_EXPECT_HEAD" && "$WATCH_HEAD" != "$WATCH_EXPECT_HEAD" ]]; then
    HEAD_SHA="$WATCH_EXPECT_HEAD"
    echo "flow-pr-watch: head moved before the pinned watch began; no cancellation evidence." >&2
    emit
fi

DEADLINE=$(( $(date +%s) + TIMEOUT ))
SUPERSEDED=0

while :; do
    # 1. A superseding push moves the PR head. That is the cheapest and most
    #    reliable supersession signal there is, and it needs no CI provider.
    CURRENT_HEAD="$(gh_pr_json headRefOid '.headRefOid')"
    if [[ -n "$CURRENT_HEAD" && "$CURRENT_HEAD" != "$WATCH_HEAD" ]]; then
        SUPERSEDED=1
        if [[ -n "$WATCH_EXPECT_HEAD" && "$PIPELINE" == "-" ]]; then
            echo "flow-pr-watch: pinned head moved before any run was examined; no cancellation evidence." >&2
            emit
        fi
        if have_wpcli; then
            NEWER="$(wp_pipeline_for_sha "$CURRENT_HEAD")"
            [[ -n "$NEWER" ]] && SUPERSEDED_BY="${NEWER%%|*}"
        fi
        echo "flow-pr-watch: PR head moved ${WATCH_HEAD:0:12} -> ${CURRENT_HEAD:0:12}; the watched run was superseded by a push." >&2
    fi

    # 2. Resolve the pipeline carrying the head we are watching.
    CUR_NUM="-"
    CUR_STATE=""
    ROLLUP="$(rollup_pipeline)"
    if [[ -n "$ROLLUP" ]]; then
        IFS='|' read -r CUR_NUM CUR_STATE CUR_URL <<<"$ROLLUP"
    fi
    if have_wpcli; then
        WP_MATCH="$(wp_pipeline_for_sha "$WATCH_HEAD")"
        if [[ -n "$WP_MATCH" ]]; then
            WP_NUM="${WP_MATCH%%|*}"
            if [[ "$CUR_NUM" == "-" ]] || [[ "$WP_NUM" -gt "$CUR_NUM" ]]; then
                CUR_NUM="$WP_NUM"
                CUR_STATE="${WP_MATCH##*|}"
                CUR_URL="${CUR_URL:--}"
            elif [[ "$WP_NUM" == "$CUR_NUM" ]]; then
                # The CLI knows `killed`; the rollup only ever reports failure.
                CUR_STATE="${WP_MATCH##*|}"
            fi
        fi
    fi

    if [[ "$CUR_NUM" != "-" ]]; then
        if [[ "$PIPELINE" == "-" ]]; then
            # First resolution: this is the run we are watching.
            PIPELINE="$CUR_NUM"
            STATE="$CUR_STATE"
            [[ -n "${CUR_URL:-}" ]] && URL="$CUR_URL"
        elif [[ "$CUR_NUM" -gt "$PIPELINE" ]]; then
            # A newer run exists for the same head - a re-run supersedes just as
            # a push does. Keep reporting on the run we were asked to watch.
            SUPERSEDED=1
            SUPERSEDED_BY="$CUR_NUM"
            if have_wpcli; then
                OWN_STATE="$(wp_status_of "$PIPELINE")"
                [[ -n "$OWN_STATE" ]] && STATE="$OWN_STATE"
            fi
        else
            STATE="$CUR_STATE"
        fi
    fi

    # 3. Terminate on a terminal state, or on supersession - the issue's two
    #    stopping conditions.
    if [[ "$PIPELINE" != "-" ]]; then
        case "$(outcome_of "${STATE:-}")" in
            success) VERDICT="green";   break ;;
            failure) VERDICT="failure"; break ;;
        esac
    fi
    if [[ "$SUPERSEDED" -eq 1 ]]; then
        VERDICT="failure"
        break
    fi

    if [[ "$TIMEOUT" -eq 0 ]]; then
        if [[ "$PIPELINE" == "-" ]]; then
            echo "flow-pr-watch: no pipeline carries ${WATCH_HEAD:0:12} yet (single-shot read)." >&2
        else
            echo "flow-pr-watch: pipeline #$PIPELINE is '${STATE:-unknown}' (single-shot read)." >&2
        fi
        emit
    fi
    if [[ "$(date +%s)" -ge "$DEADLINE" ]]; then
        VERDICT="timeout"
        echo "flow-pr-watch: pipeline #$PIPELINE for PR #$PR_NUMBER did not finish within ${TIMEOUT}s (state '${STATE:-unknown}')." >&2
        emit
    fi
    "$SLEEP_BIN" "$INTERVAL"
done

[[ "$VERDICT" == "green" ]] && emit

# ── Failure triage ─────────────────────────────────────────────────────────
# Reaching here means the watched run ended red, or was superseded before it
# could finish. Which of the three reds it is decides what the worker does next.
if ! have_wpcli; then
    # Honest degradation: without the CLI there is no log to read and no step
    # timing to inspect, so the ids and the kill signature are unavailable. A
    # bare supersession still answers cancelled; anything else reports red
    # rather than guessing.
    if [[ "$SUPERSEDED" -eq 1 ]]; then
        VERDICT="cancelled"
        echo "flow-pr-watch: superseded, and '$WPCLI_BIN' is not on PATH - reporting cancelled without step evidence." >&2
    else
        VERDICT="red"
        echo "flow-pr-watch: '$WPCLI_BIN' not on PATH - reporting red without test ids (no log to read)." >&2
    fi
    emit
fi

if [[ "$PIPELINE" == "-" ]]; then
    # Superseded before any pipeline was observed for this head.
    VERDICT="cancelled"
    echo "flow-pr-watch: no pipeline was ever observed for ${WATCH_HEAD:0:12} before it was superseded." >&2
    emit
fi

STEP_ROWS="$(wp_steps "$PIPELINE")"
ALL_LOG=""
ALL_FAILED_IDS=()
UNRESOLVED=0
UNRESOLVED_ATTRIBUTION=""
UNBOUNDED=0
TOTAL_FAILED=0
COUNT_SEEN=0
CANCELED_STEP=0
HAS_SUMMARY=0
NON_TEST_FAILURE=0
failed_watch_step() {
    if [[ "${CPP_FLOW_PR_WATCH_BACKEND:-probe}" == "github-actions" ]]; then
        case "${1,,}" in success|skipped|neutral) return 1 ;; *) return 0 ;; esac
    fi
    case "${1,,}" in failure|error|killed) return 0 ;; *) return 1 ;; esac
}
while IFS='|' read -r name state _ pid error; do
    failed_watch_step "$state" || continue
    if [[ "${CPP_FLOW_PR_WATCH_BACKEND:-probe}" == "github-actions" && "$state" != "failure" ]]; then
        NON_TEST_FAILURE=1
        echo "flow-pr-watch: non-test Actions conclusion '$state' in $name cannot be baselined." >&2
    fi
    [[ "$error" == "Canceled" ]] && CANCELED_STEP=1
    LOG=""
    if [[ -n "$pid" ]] && ! LOG="$(wp_log "$PIPELINE" "$pid")"; then
        VERDICT="red"
        ATTRIBUTION="unavailable (failed log fetch)"
        echo "flow-pr-watch: failed to fetch the red job log; baseline classification is unavailable." >&2
        emit
    fi
    ALL_LOG+="$LOG"$'\n'

# A pytest run that reached its own conclusion prints a summary. Its ABSENCE is
# half the cancellation signature: a killed run's log stops mid-suite.
if grep -qE 'short test summary info|^=+ .*(passed|failed|error)' <<<"$LOG"; then
    HAS_SUMMARY=1
fi

# Failed ids come from pytest's own summary lines, which name the id straight
# after the FAILED/ERROR token. The id must contain `::` so that the word
# "ERROR" in ordinary log prose cannot be mistaken for a summary line, and the
# token is matched field-wise rather than by regex so a parametrized id full of
# brackets and dots cannot corrupt the pattern.
# BOUND THE SCRAPE TO PYTEST'S OWN SUMMARY REGION (#1190).
#
# Walking the WHOLE log harvests any line shaped like a summary line, and a
# repository that commits its red cases prints exactly those on purpose: a
# two-sided control runs a BAD case that MUST fail and `tail`s its log, so the
# BAD case's `FAILED <id>` lines land in the step output. Measured on pipeline
# 2512 (PR #1310) this reported FOUR failures where pytest reported `1 failed`,
# three of them the control's own - and the control's verdict four lines later
# was `XDIST_ISOLATION: ok`.
#
# It is not cosmetic, which is why this is bounded rather than merely reported.
# `--baseline` matches declared-flaky ids against FLOW_PR_WATCH_FAILED, so the
# natural response to seeing a control's test named red on an unrelated PR is to
# add it to the baseline - and from that point the REAL failure of that test,
# whose whole job is to say an isolation assertion is being made about an
# isolation that is not there, is silently excused. A misattribution that feeds
# an excuse list is a route to a hidden defect, and the better a repo is about
# committing red cases the more of this it generates.
#
# EVERY REGION, AND EACH ONE ENDS AT ITS OWN TOTALS LINE.
#
# The first cut of this fix took only the LAST marker and ran to end-of-log.
# Both halves were wrong, and a counter-model review reproduced both:
#
#   - Discarding earlier regions EXCUSES A REAL FAILURE. A log with two pytest
#     runs - a first carrying a non-baselined regression, a second carrying only
#     a baselined failure - kept just the second, so every reported id was in the
#     baseline and the verdict became `flake`, exit 0. That is strictly worse
#     than the over-reporting this issue is about: over-reporting is noisy and
#     visible, a false flake is silent, and it is the same excuse-list harm
#     arriving through the repair.
#   - Running to end-of-log re-admits the contamination. A control that echoes
#     `FAILED <id>` AFTER the totals line was scraped anyway, while the scope
#     label still claimed `summary` - a caveat overstating its own coverage.
#
# So: collect from every region, and close each at the totals line that belongs
# to it, which is the run's own conclusion. BOTH totals spellings count: the
# decorated `==== N failed, M passed ====` and `pytest -q`'s bare
# `N failed, M passed in 0.4s` - a re-review reproduced a quiet-mode run whose
# region never closed, so a later echo stayed inside it and the count read `-`
# for a run that had concluded.
#
# The header is ANCHORED to pytest's own section shape rather than matched as a
# substring: an assertion message containing the words "short test summary info"
# would otherwise reset the region and DISCARD the failure carrying it.
SUMMARY_REGION="$(awk '
    /^=+ short test summary info =+$/ { inregion = 1; next }
    inregion && (/^=+ .*(passed|failed|error)/ || /^[0-9]+ (passed|failed|error|skipped)/) { inregion = 0; next }
    inregion { print }
' <<<"$LOG")"

# Whether a region EXISTED is a different question from whether it held any
# failures - a green run prints a summary with nothing under it. Keying the
# scope on the region's CONTENT would report `whole-log` for a clean run and
# invite the caveat to be read as contamination.
HAS_SUMMARY_REGION="$(awk '
    /^=+ short test summary info =+$/ { found = 1 }
    END { print (found ? 1 : 0) }
' <<<"$LOG")"

# NO SUMMARY REGION IS A REPORTED STATE, NOT A SILENT FALLBACK. A killed or
# truncated log never printed one; bounding to nothing would drop real failures,
# which is worse than the over-reporting this fixes. So the scrape stays
# whole-log there and SAYS which region it read. Unbounded must never render as
# clean - that is the same defect one level up.
if [[ "$HAS_SUMMARY_REGION" -eq 1 ]]; then
    SCRAPE_SCOPE="summary"
    SCRAPE_INPUT="$SUMMARY_REGION"
else
    SCRAPE_SCOPE="whole-log"
    SCRAPE_INPUT="$LOG"
fi

# HOW MANY RUNS THE IDS COULD HAVE COME FROM (issue #1262). The region parser
# above excludes a control's BARE `FAILED` echoes, but a control that echoes a
# COMPLETE summary - header, ids and a totals line - is syntactically a second
# run, and was admitted as one: measured, a pipeline with one real failure was
# reported red with four ids and `SUMMARY_FAILED=4`. A header cannot establish
# provenance, and "take the first/last region" is already known to excuse a
# real regression (the two-run case #1190 fixed). So the helper reports what it
# CAN establish - whether exactly one run is in play - and says, when it is not,
# that the ids must not be baselined without reading the log. That is the
# consequence that matters: a mis-attributed id added to a baseline excuses the
# control's real failures forever.
SUMMARY_REGIONS="$(grep -cE '^=+ short test summary info =+$' <<<"$LOG" || true)"
if [[ "$HAS_SUMMARY_REGION" -eq 0 ]]; then
    ATTRIBUTION="unbounded (no summary region)"
elif [[ "${SUMMARY_REGIONS:-0}" -le 1 ]]; then
    ATTRIBUTION="single-summary-region"
else
    ATTRIBUTION="unresolved (${SUMMARY_REGIONS} summary regions)"
    echo "flow-pr-watch: ${SUMMARY_REGIONS} pytest summary regions in one step log - a negative control" >&2
    echo "  that echoes its BAD case with a full summary looks exactly like a second run. These ids" >&2
    echo "  cannot all be attributed to the pipeline: do not add any of them to a baseline without" >&2
    echo "  reading the log (issue #1262)." >&2
fi

# pytest's OWN count, read from its summary line and never from the scrape, so
# the two are independent and can be seen to disagree. `-` when the run printed
# no summary: a log with no conclusion has no authoritative count, and emitting
# 0 there would assert a measurement nobody took.
# SUM THE TOTALS THAT BELONG TO THE SELECTED RUNS, and keep `0` apart from `-`.
#
# The first cut remembered the last line anywhere containing `N failed`, which a
# control's echoed totals could supply while the real run ended `1 error` - the
# count then described a different run from the ids. It also printed `-` for a
# completed error-only run, conflating AN OBSERVED ZERO with NO MEASUREMENT,
# which is the absent-is-not-empty confusion this issue exists to remove.
#
# So the count is read only from a totals line that CLOSES a summary region, and
# `-` is reserved for "no region concluded at all".
SUMMARY_FAILED="$(awk '
    /^=+ short test summary info =+$/ { inregion = 1; next }
    inregion && (/^=+ .*(passed|failed|error)/ || /^[0-9]+ (passed|failed|error|skipped)/) {
        inregion = 0; seen = 1
        if (match($0, /[0-9]+ failed/)) {
            n = substr($0, RSTART, RLENGTH); sub(/ failed/, "", n); total += n
        }
        next
    }
    END { if (seen) print total + 0; else print "-" }
' <<<"$LOG")"

mapfile -t FAILED_IDS < <(awk '
    {
        for (i = 1; i < NF; i++) {
            if (($i == "FAILED" || $i == "ERROR") && $(i + 1) ~ /::/) {
                if (!seen[$(i + 1)]++) print $(i + 1)
                break
            }
        }
    }
' <<<"$SCRAPE_INPUT")
[[ "${#FAILED_IDS[@]}" -eq 1 && -z "${FAILED_IDS[0]}" ]] && FAILED_IDS=()

    ALL_FAILED_IDS+=("${FAILED_IDS[@]}")
    if [[ "$ATTRIBUTION" == unresolved* ]]; then
        UNRESOLVED=1
        UNRESOLVED_ATTRIBUTION="$ATTRIBUTION"
    fi
    if [[ "$HAS_SUMMARY_REGION" -eq 0 ]]; then
        UNBOUNDED=1
        UNRESOLVED=1
        UNRESOLVED_ATTRIBUTION="$ATTRIBUTION"
    fi
    if [[ "$SUMMARY_FAILED" != "-" ]]; then
        COUNT_SEEN=1
        TOTAL_FAILED=$((TOTAL_FAILED + SUMMARY_FAILED))
    fi
done <<<"$STEP_ROWS"
LOG="$ALL_LOG"
SUMMARY_FAILED="-"
[[ "$COUNT_SEEN" -eq 1 ]] && SUMMARY_FAILED="$TOTAL_FAILED"
SCRAPE_SCOPE="summary"
[[ "$UNBOUNDED" -eq 1 ]] && SCRAPE_SCOPE="whole-log"
if [[ "$UNRESOLVED" -eq 1 ]]; then
    ATTRIBUTION="${UNRESOLVED_ATTRIBUTION:-unresolved (failed step without summary)}"
fi
# Preserve the union when the same id occurs in multiple failed steps.
mapfile -t FAILED_IDS < <(printf '%s\n' "${ALL_FAILED_IDS[@]}" | awk 'NF && !seen[$0]++')

# The other half of the signature: every stopped step shares ONE stop timestamp,
# because the server killed them together rather than each finishing on its own.
SIMULTANEOUS_STOP=0
STOPPED_ROWS="$(awk -F'|' 'NF>=3 && $3 != "" && $3 != "0" { print $3 }' <<<"$STEP_ROWS")"
STOP_COUNT="$(grep -c . <<<"$STOPPED_ROWS")"
DISTINCT_STOPS="$(sort -u <<<"$STOPPED_ROWS" | grep -c .)"
if [[ "$STOP_COUNT" -ge 2 && "$DISTINCT_STOPS" -eq 1 ]]; then
    SIMULTANEOUS_STOP=1
fi

# `cancelled` requires supersession AND the kill signature - never either alone.
if [[ "$SUPERSEDED" -eq 1 ]]; then
    if [[ "${STATE,,}" == "killed" || "${STATE,,}" == "cancelled" ]] \
       || [[ "$CANCELED_STEP" -eq 1 ]] \
       || [[ "$SIMULTANEOUS_STOP" -eq 1 && "$HAS_SUMMARY" -eq 0 ]] \
       || [[ "$(outcome_of "${STATE:-}")" == "pending" ]]; then
        VERDICT="cancelled"
        SUPERSEDED_LABEL="${SUPERSEDED_BY}"
        [[ "$SUPERSEDED_LABEL" == "-" ]] && SUPERSEDED_LABEL="a newer push"
        echo "flow-pr-watch: pipeline #$PIPELINE was superseded by $SUPERSEDED_LABEL and shows the kill signature (canceled-step=$CANCELED_STEP, state '${STATE:-unknown}', simultaneous-stop=$SIMULTANEOUS_STOP, pytest-summary=$HAS_SUMMARY)." >&2
        emit
    fi
    if [[ "$HAS_SUMMARY" -eq 1 ]]; then
        echo "flow-pr-watch: pipeline #$PIPELINE was superseded, but its log carries a real pytest summary - classifying on the failures, not on the supersession." >&2
    else
        echo "flow-pr-watch: pipeline #$PIPELINE was superseded, but its log carries no pytest summary - classifying on the failures, not on the supersession." >&2
    fi
fi

if [[ "$NON_TEST_FAILURE" -eq 1 ]]; then
    VERDICT="red"
    emit
fi

if [[ "$UNRESOLVED" -eq 1 ]]; then
    VERDICT="unknown"
    while IFS='|' read -r name state _ pid error; do
        case "$state" in failure|error|killed) echo "flow-pr-watch: failed step: $name" >&2 ;; esac
    done <<<"$STEP_ROWS"
    emit
fi

if [[ "${#FAILED_IDS[@]}" -eq 0 ]]; then
    VERDICT="red"
    echo "flow-pr-watch: pipeline #$PIPELINE is red but its log names no failed test (a non-pytest step, or a truncated log)." >&2
    while IFS='|' read -r name state _ pid error; do
        case "$state" in
            failure|error|killed) [[ -n "$name" ]] && echo "flow-pr-watch: failed step: $name" >&2 ;;
        esac
    done <<<"$STEP_ROWS"
    emit
fi

# ── Baseline comparison ────────────────────────────────────────────────────
# The helper does NOT decide what is a flake. It reports whether every failure is
# inside the set the wave has already declared flaky.
in_baseline() { # in_baseline <test-id>
    local id="$1" entry short
    short="${id##*::}"
    [[ -n "$BASELINE" && -f "$BASELINE" ]] || return 1
    while IFS= read -r entry || [[ -n "$entry" ]]; do
        entry="${entry%%#*}"
        entry="${entry#"${entry%%[![:space:]]*}"}"
        entry="${entry%"${entry##*[![:space:]]}"}"
        [[ -n "$entry" ]] || continue
        [[ "$entry" == "$id" ]] && return 0
        [[ "$entry" != *"::"* && "$entry" == "$short" ]] && return 0
    done < "$BASELINE"
    return 1
}

ALL_BASELINE=1
for id in "${FAILED_IDS[@]}"; do
    if ! in_baseline "$id"; then
        ALL_BASELINE=0
        break
    fi
done

if [[ "$ALL_BASELINE" -eq 1 ]]; then
    VERDICT="flake"
    echo "flow-pr-watch: every failed test on pipeline #$PIPELINE is in the declared baseline ($BASELINE) - reporting flake, which is not a clearance." >&2
    emit
fi

# ── Real failure: name the tests and the assertions ────────────────────────
# The first `E` line under a test's own traceback header is what the worker
# needs; the `- <message>` tail of the summary line is the fallback when the
# traceback section is missing from a truncated log. Both are matched with
# fixed-string comparisons so a parametrized id cannot corrupt a pattern.
VERDICT="red"
for id in "${FAILED_IDS[@]}"; do
    short="${id##*::}"
    assertion="$(awk -v name="$short" '
        /^_{3,}.*_{3,}$/ { inblock = (index($0, name) > 0); next }
        inblock && /^E +/ {
            line = $0
            sub(/^E +/, "", line)
            print line
            exit
        }
    ' <<<"$LOG")"
    if [[ -z "$assertion" ]]; then
        assertion="$(awk -v id="$id" '
            {
                for (i = 1; i < NF; i++) {
                    if (($i == "FAILED" || $i == "ERROR") && $(i + 1) == id) {
                        rest = ""
                        for (j = i + 2; j <= NF; j++) rest = rest (rest == "" ? "" : " ") $j
                        sub(/^- /, "", rest)
                        print rest
                        exit
                    }
                }
            }
        ' <<<"$LOG")"
    fi
    [[ -n "$assertion" ]] || assertion="(no assertion line in the log)"
    ASSERT_LINES+=("$id: $assertion")
done

echo "flow-pr-watch: pipeline #$PIPELINE is a REAL failure - ${#FAILED_IDS[@]} test(s) outside the baseline. Tell the worker before it retries." >&2
emit
