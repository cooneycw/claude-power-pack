#!/usr/bin/env bash
# delegated-run-check.sh - Did a delegated-model run actually succeed? (issue #798)
#
# Problem:
#   Every delegated lane (/qwen:*, /gemma:*, /codex:*) decided a run's fate by
#   testing `$?` against zero, and in all six command documents that test could
#   not observe the CLI's exit status:
#
#     1. `... | tee "$OUT"` then `EXIT=$?` reads TEE's status, not the CLI's.
#        `pipefail` was set nowhere (grepped: zero hits across all three lanes),
#        so the documented `exit 124 = timeout` branch was unreachable - a run
#        that blew its 1800s timeout reported success.
#     2. In the three `auto` documents the invocation and the check sat in
#        SEPARATE fenced bash blocks with prose between them. Executed as
#        written those are separate shells, so `$?` had no relationship to the
#        run at all.
#     3. The Qwen CLI reports success on a failed run outright (verified
#        2026-09-07, @qwen-code/qwen-code 0.15.10, unreachable endpoint):
#        `EXIT=0  subtype: "success"  is_error: false  num_turns: 1` with the
#        only evidence of failure being `[API Error: ...]` inside the terminal
#        `result` string. So even a CORRECT exit-code check still passes.
#
#   A dead endpoint, a timeout, or an API error therefore read as a completed
#   task, and `/*:auto` marched on into review, quality gates, /flow:finish and
#   /flow:merge on an empty diff. Found while diagnosing why /qwen:* had been
#   pointed at an offline MacBook: the endpoint was wrong long enough to matter
#   and nothing surfaced it, because the harness reported success throughout.
#
# This helper is the answer to (3), and the thing the fixed exit-code capture
# hands its verdict to. It NEVER trusts the exit code alone: it inspects the
# JSONL payload the run produced and reports every failure signal it finds.
#
# It is written DEFENSIVELY for all three harnesses rather than assuming they
# share the Qwen behaviour - the issue verified the false-success only for
# Qwen Code, and explicitly declined to assume it of OpenCode (gemma) or the
# Codex CLI. Signals absent from a format simply never fire.
#
# Usage:
#   delegated-run-check.sh <output-file> <exit-code> [--lane qwen|gemma|codex]
#                          [--expect-tools] [--quiet] [--stderr <stderr-file>]
#                          [--worktree <dir>] [--seal-state initial|retry --issue <N>]
#                          [--expected-run-id <32-hex>]
#
#   <output-file>      The JSONL the run was captured to. REQUIRED.
#   <exit-code>        The CLI's own status, captured in the SAME shell as the
#                      run. REQUIRED - pass it even when it is 0; a 0 that the
#                      payload contradicts is precisely case (3).
#   --lane             Which lane produced the file.
#   --expect-tools     Promote "did no work" signals to FAILING.
#   --quiet            Contract lines only; suppress the human-readable summary.
#   --stderr           Explicit paired stderr capture for this run. When given,
#                      the file must be a readable non-symlink regular file
#                      (and current-UID owned under --seal-state); fatal
#                      `[API Error` lines fail the run and unreadable/missing
#                      declared stderr files fail visibly (`stderr-unreadable`).
#                      When omitted, legacy JSONL-only behavior is preserved.
#   --worktree         Explicit worktree checkout directory for --seal-state
#                      (derives Git identity and enrollment from this worktree
#                      instead of caller cwd, refusing cross-worktree captures).
#   --seal-state       On DELEGATED_RUN_STATUS: success, atomically seal the
#                      EXACT in-memory bytes that passed verification into
#                      latest-exec.jsonl (0600) and update/verify review-tally
#                      and run-id (`initial` resets tally/run-id; `retry`
#                      requires valid review history in enrolled repos).
#   --issue            Numeric GitHub issue number for --seal-state.
#   --expected-run-id  32-char lowercase hex run ID bound to --seal-state retry;
#                      verified under the per-state seal lock against the active
#                      state directory's run-id so delayed retries cannot attach
#                      to a newer run's review history.
#
# Output ends with a machine-readable contract:
#   DELEGATED_RUN_LANE:   qwen | gemma | codex | unknown
#   DELEGATED_RUN_FILE:   <path as given>
#   DELEGATED_RUN_EXIT:   <the exit code as passed>
#   DELEGATED_RUN_SIGNAL: <one line per signal found; omitted when none>
#   DELEGATED_RUN_DETAIL: <the first error text found, truncated; omitted when none>
#   DELEGATED_RUN_EVENTS: <non-blank lines that parsed as JSON>
#   DELEGATED_RUN_RECOGNIZED: <of those, the ones with a recognizable event shape>
#   DELEGATED_RUN_UNPARSED: <non-blank lines that did NOT parse (issue #1265)>
#   DELEGATED_RUN_TOOL_ERRORS: <count of tool calls that reported an error, in
#                         any harness's shape; ALWAYS emitted, 0 too - see below>
#   DELEGATED_RUN_TOOL_ATTEMPTS: <count of tool calls attempted at all, any
#                         outcome; ALWAYS emitted, 0 too (issue #1379). Read
#                         beside TOOL_ERRORS: equal and non-zero is exactly the
#                         all-tools-failed condition below, so a STATUS:
#                         failure from that signal is never bare - the counts
#                         that produced it are right next to it>
#   DELEGATED_RUN_STATUS: success | failure
#
# Two conventions live in that block, and the difference is deliberate rather
# than stylistic. SIGNAL and DETAIL are omitted when there is nothing to say.
# LANE, FILE, EXIT, EVENTS, RECOGNIZED, UNPARSED, TOOL_ERRORS, TOOL_ATTEMPTS
# and STATUS are always emitted.
#
# TOOL_ERRORS is in the second family because it is a COUNT, and a count that
# appears only when non-zero cannot distinguish "I looked and found none" from
# "this version of the helper does not look". A caller that has to tell those
# apart - which is the whole reason the line exists - would be back to the gap
# it was added to close. An always-present `0` says the first thing plainly.
# (`SIGNAL` and `DETAIL` carry that same gap today; see #836's nit-store entry.)
#
# What TOOL_ERRORS is FOR (issue #836):
#   DELEGATED_RUN_STATUS answers "did the delegated PROCESS run cleanly?" Its
#   readers take it for "did the delegated WORK happen?" A denied tool call
#   satisfies every signal this helper has - tool_use occurred, the payload is
#   well formed, the exit code is 0 - so a run whose every command was refused
#   reports `success`. The worked example returned a fabricated empty docker
#   inventory that way, and nothing downstream could have told.
#
#   Widening `is_fatal` is NOT the remedy and must not be attempted: the
#   recursive version existed, made every fenced `git commit` a failed run, and
#   was reverted for a reason that still holds. The larger question gets its own
#   channel instead. A non-zero TOOL_ERRORS is not a failure - it is the one
#   fact a caller needs in order to go and look.
#
#   The name is the honest one. Telling a DENIED call from a tool that failed on
#   its own means matching each harness's deny-rule wording, which is a guess
#   about format; this script commits to verified format facts instead. So the
#   count says TOOL_ERRORS, and means exactly that.
#
# One counter, three harnesses, three shapes (issue #1054):
#   The count above was written against ONE of them. It matched a tool call's
#   nested `state.status == "error"`, which is the OpenCode/gemma shape, and no
#   other - so on the codex and qwen lanes it was structurally incapable of
#   returning non-zero, whatever happened. Measured on a real `/codex:auto` run:
#   four commands exited non-zero, two of them the delegated model's own
#   `make lint` and `make test-file`, which a blocked download meant never ran
#   at all - and the helper reported `TOOL_ERRORS: 0`, `STATUS: success`, and
#   the sentence "no tool call reported an error". That is the #836 false-clean
#   exactly, one lane over: `0` meant "cannot see" and read as "checked, none".
#
#   So the recognizer is per-harness, and the always-emitted `0` is only as
#   good as that list of shapes. Adding a lane means adding a shape here, and
#   a committed case on THAT lane asserting a non-zero count - the reason this
#   survived is that the counter had a negative control for the shape it could
#   see and none for either shape it could not.
#
# Signals:
#   exit-nonzero     the CLI's own status was not 0
#   timeout          that status was 124 - bash `timeout` killed the run
#   output-missing   no output file exists (the run never produced a stream)
#   output-empty     the file exists but holds nothing parseable
#   output-unrecognized  parsed, but no recognizable event in the whole stream
#   line-too-deep    a line nested past the interpreter's JSON recursion limit.
#                    It is UNREADABLE here, and an unread event could have been a
#                    failure, so it fails the run rather than being skipped as
#                    harmless (issue #1265). Ordinary non-JSON lines - banners,
#                    stderr - are only counted in UNPARSED
#   api-error        a TERMINAL payload whose text begins `[API Error` - the
#                    Qwen false-success signature, checked for all lanes. Scoped
#                    to terminal and error events on purpose: matching the
#                    banner anywhere made a model QUOTING it read as a failed
#                    run, and a guard against false success that manufactures
#                    false failure is not an improvement
#   error-payload    an event announces failure at its TOP level (is_error true,
#                    type/subtype "error", a top-level "error"). Deliberately
#                    not recursive: a DENIED tool call is the /gemma:auto fence
#                    working as designed, not a failed run
#   no-turns         a result reporting num_turns <= 1 (fails w/ --expect-tools)
#   no-tool-use      zero tool events in the whole stream (fails w/ --expect-tools).
#                    On the gemma lane this is also the ollama/ollama#14958
#                    `/v1` tool-call-drop signature - see /gemma:status Step 4.
#                    Tool-event names are format facts VERIFIED against real
#                    captures, never guessed - codex signals work as
#                    `command_execution` / `file_change`, which an earlier cut
#                    of this helper did not recognize, so every successful
#                    /codex:auto run would have failed as tool-free
#   no-terminal-event  the stream stops before its terminal event: a truncated
#                    or killed run (fails w/ --expect-tools)
#   all-tools-failed AT LEAST ONE tool call was attempted and every single one
#                    of them failed (issue #1365, extended to a single attempt
#                    by issue #1379). With zero successful calls the delegated
#                    model cannot have read, written or verified anything, so
#                    "the process ran cleanly" and "nothing happened" coincide
#                    exactly - at N=1 just as much as at N>1. This is a
#                    DIFFERENT question from #836's: #836's `is_fatal` (above)
#                    answers "did the process run cleanly", stays non-recursive,
#                    and is untouched by this signal - a single denied call is
#                    still the /gemma:auto fence working as designed, not a
#                    harness-level failure. This signal answers the other
#                    question #836 explicitly left open, "did the delegated
#                    work happen", the same way #1365 already answered it for
#                    N>1: "every tool it tried came back failed" is never a
#                    legitimate outcome, whatever N is. #1379's owner ruling
#                    settled the #836/#892/#1054 single-attempt pins
#                    (denied-docker, codex-command-failed, declined,
#                    qwen-denied) the other way: each now reports failure,
#                    with DELEGATED_RUN_SIGNAL: all-tools-failed plus
#                    DELEGATED_RUN_TOOL_ATTEMPTS/DELEGATED_RUN_TOOL_ERRORS
#                    naming why - never a bare STATUS: failure, so a caller can
#                    still tell "correctly declined its one forbidden action"
#                    from "the work broke" and decide retry vs accept. No
#                    deny-rule text is parsed to tell the two apart; this
#                    signal does not try. Always fails the run, with or
#                    without --expect-tools.
#
# Exit codes:
#   0  the run succeeded (DELEGATED_RUN_STATUS: success)
#   1  the run failed (DELEGATED_RUN_STATUS: failure)
#   2  usage error
#
# This helper is NOT fail-open, and that is deliberate. Every other advisory in
# the flow family shrugs off what it cannot assess, because a guard that cannot
# see must not stop a run. This one is the opposite: it exists because an
# unassessable run was being reported as a success. When it cannot read the
# stream it says `failure`, because "the delegated model produced no output"
# is not an inconclusive result - it is the failure.

set -uo pipefail

#: NEGATIVE-CONTROL: controls/delegated-run-check
#: ADR 0008 row 13, class G: whether a /codex, /qwen or /gemma run is treated as
#: success rests on this helper, and nothing re-derives it (issue #1265). The
#: control's BAD cases are failed tool calls nested 8 and 50 levels deep - the
#: walk stopped at 6 and reported 0 - and its anchor is this script at b935d64.

# Exit status on stderr, last thing written, so it survives `| tail` (issue #1031).
# NAMED FOR THE SCRIPT, NOT ITS MARKER NAMESPACE, and deliberately: this helper
# already prints `DELEGATED_RUN_EXIT: <exit code as passed>` on stdout - the
# DELEGATED run's status, which the caller hands in. That is a different fact
# from THIS script's own exit status, and one name for two facts separated only
# by `:` versus `=` is a finding that cannot tell our thing from a neighbour's.
trap 'printf "DELEGATED_RUN_CHECK_EXIT=%d\n" "$?" >&2' EXIT

OUTPUT_FILE=""
EXIT_CODE=""
LANE="unknown"
EXPECT_TOOLS=0
QUIET=0
STDERR_FILE=""
WORKTREE_DIR=""
SEAL_STATE=""
ISSUE_NUM=""
EXPECTED_RUN_ID=""
HAS_LANE=0
HAS_STDERR=0
HAS_WORKTREE=0
HAS_SEAL_STATE=0
HAS_ISSUE=0
HAS_EXPECTED_RUN_ID=0

usage() {
    # The WHOLE header, to the first non-comment line - never a fixed line range,
    # which silently truncated Signals and Exit codes once the header outgrew it
    # (issue #1265).
    awk 'NR >= 2 { if ($0 !~ /^#/) exit; print }' "$0" | sed 's/^# \{0,1\}//'
}

EXPECT_OPT=""
for arg in "$@"; do
    if [[ -n "$EXPECT_OPT" ]]; then
        case "$arg" in
            --lane|--lane=*|--expect-tools|--quiet|--stderr|--stderr=*|--worktree|--worktree=*|--seal-state|--seal-state=*|--issue|--issue=*|--expected-run-id|--expected-run-id=*|--help|-h)
                echo "delegated-run-check: missing value for --$EXPECT_OPT (got option '$arg'; use --$EXPECT_OPT=<value> for a literal path)" >&2
                exit 2
                ;;
        esac
        case "$EXPECT_OPT" in
            lane)            LANE="$arg"; HAS_LANE=1 ;;
            stderr)          STDERR_FILE="$arg"; HAS_STDERR=1 ;;
            worktree)        WORKTREE_DIR="$arg"; HAS_WORKTREE=1 ;;
            seal-state)      SEAL_STATE="$arg"; HAS_SEAL_STATE=1 ;;
            issue)           ISSUE_NUM="$arg"; HAS_ISSUE=1 ;;
            expected-run-id) EXPECTED_RUN_ID="$arg"; HAS_EXPECTED_RUN_ID=1 ;;
        esac
        EXPECT_OPT=""
        continue
    fi
    case "$arg" in
        --lane)              EXPECT_OPT="lane" ;;
        --lane=*)            LANE="${arg#--lane=}"; HAS_LANE=1 ;;
        --expect-tools)      EXPECT_TOOLS=1 ;;
        --quiet)             QUIET=1 ;;
        --stderr)            EXPECT_OPT="stderr" ;;
        --stderr=*)          STDERR_FILE="${arg#--stderr=}"; HAS_STDERR=1 ;;
        --worktree)          EXPECT_OPT="worktree" ;;
        --worktree=*)        WORKTREE_DIR="${arg#--worktree=}"; HAS_WORKTREE=1 ;;
        --seal-state)        EXPECT_OPT="seal-state" ;;
        --seal-state=*)      SEAL_STATE="${arg#--seal-state=}"; HAS_SEAL_STATE=1 ;;
        --issue)             EXPECT_OPT="issue" ;;
        --issue=*)           ISSUE_NUM="${arg#--issue=}"; HAS_ISSUE=1 ;;
        --expected-run-id)   EXPECT_OPT="expected-run-id" ;;
        --expected-run-id=*) EXPECTED_RUN_ID="${arg#--expected-run-id=}"; HAS_EXPECTED_RUN_ID=1 ;;
        --help|-h)           usage; exit 0 ;;
        -*)
            echo "delegated-run-check: unknown option: $arg" >&2
            exit 2
            ;;
        *)
            if [[ -z "$OUTPUT_FILE" ]]; then
                OUTPUT_FILE="$arg"
            elif [[ -z "$EXIT_CODE" ]]; then
                EXIT_CODE="$arg"
            else
                echo "delegated-run-check: unexpected argument: $arg" >&2
                exit 2
            fi
            ;;
    esac
done

if [[ -n "$EXPECT_OPT" ]]; then
    echo "delegated-run-check: missing value for --$EXPECT_OPT" >&2
    exit 2
fi

if [[ -z "$OUTPUT_FILE" || -z "$EXIT_CODE" ]]; then
    echo "delegated-run-check: usage: delegated-run-check.sh <output-file> <exit-code> [--lane L] [--expect-tools]" >&2
    exit 2
fi

if ! [[ "$EXIT_CODE" =~ ^[0-9]+$ ]]; then
    echo "delegated-run-check: exit code must be an integer, got: $EXIT_CODE" >&2
    exit 2
fi

if [[ "$HAS_LANE" -eq 1 && -z "$LANE" ]]; then
    echo "delegated-run-check: --lane value must not be empty" >&2
    exit 2
fi
if [[ "$HAS_STDERR" -eq 1 && -z "$STDERR_FILE" ]]; then
    echo "delegated-run-check: --stderr value must not be empty" >&2
    exit 2
fi
if [[ "$HAS_WORKTREE" -eq 1 && -z "$WORKTREE_DIR" ]]; then
    echo "delegated-run-check: --worktree value must not be empty" >&2
    exit 2
fi
if [[ "$HAS_SEAL_STATE" -eq 1 && -z "$SEAL_STATE" ]]; then
    echo "delegated-run-check: --seal-state value must not be empty" >&2
    exit 2
fi
if [[ "$HAS_ISSUE" -eq 1 && -z "$ISSUE_NUM" ]]; then
    echo "delegated-run-check: --issue value must not be empty" >&2
    exit 2
fi
if [[ "$HAS_EXPECTED_RUN_ID" -eq 1 ]]; then
    if ! [[ "$EXPECTED_RUN_ID" =~ ^[0-9a-f]{32}$ ]]; then
        echo "delegated-run-check: --expected-run-id must be a 32-char lowercase hex ID" >&2
        exit 2
    fi
    if [[ "$SEAL_STATE" != "retry" ]]; then
        echo "delegated-run-check: --expected-run-id is only valid with --seal-state retry" >&2
        exit 2
    fi
fi

case "$LANE" in
    qwen|gemma|codex|unknown) ;;
    *)
        echo "delegated-run-check: unknown lane '$LANE' (expected qwen|gemma|codex)" >&2
        exit 2
        ;;
esac

if [[ "$HAS_SEAL_STATE" -eq 1 ]]; then
    case "$SEAL_STATE" in
        initial|retry) ;;
        *)
            echo "delegated-run-check: --seal-state must be 'initial' or 'retry', got: $SEAL_STATE" >&2
            exit 2
            ;;
    esac
    case "$LANE" in
        qwen|gemma|codex) ;;
        *)
            echo "delegated-run-check: --seal-state requires --lane qwen|gemma|codex" >&2
            exit 2
            ;;
    esac
    if ! [[ "$ISSUE_NUM" =~ ^[0-9]+$ ]]; then
        echo "delegated-run-check: --seal-state requires numeric --issue" >&2
        exit 2
    fi
fi

SIGNALS=()
#: The denominator. A helper whose whole defect was "reports success when
#: nothing ran" must be able to say how much it actually looked at: EVENTS is
#: the non-blank lines that PARSED as JSON, RECOGNIZED the subset carrying a
#: recognizable event shape, and UNPARSED the non-blank lines that did not parse
#: at all (issue #1265). Before UNPARSED existed those lines vanished from every
#: count, so `RECOGNIZED == EVENTS` read as "saw all of it" over a payload with
#: twenty unreadable lines. 0 EVENTS means the verdict was computed over nothing,
#: which is UNKNOWN rather than clean - and `output-unrecognized` says so.
EVENTS=0
RECOGNIZED=0
UNPARSED=0
#: Initialized HERE, not inside the parse branch. It used to be set only on the
#: path that runs the JSONL parser, so an empty output file skipped it and the
#: script died on `TOOL_ERRORS: unbound variable` PART WAY THROUGH the contract
#: - after SIGNAL and DETAIL, before STATUS - so a caller reading the contract
#: got no verdict line at all. (This comment used to add "and on main that exits
#: 0 ... reported success"; measured, the pre-fix path exits 1 on an empty file -
#: `git show c7297c2~1:scripts/delegated-run-check.sh` - Nit Store #864 comment
#: 5679524656, corrected in #1265.) Found while adding the denominator.
TOOL_ERRORS=0
TOOL_ATTEMPTS=0
SEALED_SHA256=""
DETAIL=""

add_signal() { SIGNALS+=("$1"); }

# --- The CLI's own status ---------------------------------------------------
# Necessary, never sufficient. Case (3) is exactly an exit 0 over a failed run.
if [[ "$EXIT_CODE" -ne 0 ]]; then
    add_signal "exit-nonzero"
    if [[ "$EXIT_CODE" -eq 124 ]]; then
        add_signal "timeout"
        DETAIL="bash timeout killed the run (exit 124) - it stalled or the task is too big"
    else
        DETAIL="CLI exited $EXIT_CODE"
    fi
fi

# --- The payload ------------------------------------------------------------
STDOUT_UNAVAILABLE=0
if [[ ! -f "$OUTPUT_FILE" ]]; then
    STDOUT_UNAVAILABLE=1
    add_signal "output-missing"
    [[ -z "$DETAIL" ]] && DETAIL="no output file at $OUTPUT_FILE - the run produced no stream"
elif [[ ! -s "$OUTPUT_FILE" ]]; then
    STDOUT_UNAVAILABLE=1
    add_signal "output-empty"
    [[ -z "$DETAIL" ]] && DETAIL="output file is empty - the run produced no stream"
else
    # Parse per line as JSON rather than grepping the raw text. A raw grep for
    # `[API Error` matches the model's own prose and any diff that quotes this
    # very file, so the check is anchored to known payload FIELDS and to the
    # START of the string, which is where the harness puts its error banner.
    PY_OUT=$(python3 -I - "$OUTPUT_FILE" "$EXIT_CODE" "$EXPECT_TOOLS" "$SEAL_STATE" "$LANE" "$ISSUE_NUM" "$STDERR_FILE" "$WORKTREE_DIR" "$EXPECTED_RUN_ID" <<'PYEOF' 2>/dev/null
import codecs
import errno
import fcntl
import hashlib
import json
import os
import pathlib
import re
import secrets
import stat
import subprocess
import sys

if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8", errors="backslashreplace")
path = sys.argv[1]
exit_code = int(sys.argv[2])
expect_tools = sys.argv[3] == "1"
seal_mode = sys.argv[4]
lane_name = sys.argv[5]
issue_num = sys.argv[6]

# --- Format facts, verified against real streams on disk (issue #798 review) --
# Guessing these was not an option: the first cut of this helper recognized only
# `tool_use`-shaped events and would therefore have flagged every SUCCESSFUL
# `/codex:auto` run as `no-tool-use`, failing the lane outright under
# --expect-tools. Checked against five real `codex exec --json` captures, four
# OpenCode captures and the Qwen streams in /tmp:
#
#   qwen  (Qwen Code CLI):  system | assistant | result
#                           terminal `result` carries num_turns + the text
#   gemma (OpenCode):       step_start | tool_use | text | step_finish
#   codex (Codex CLI):      thread.started | turn.started | item.started |
#                           item.completed{item.type} | turn.completed
#                           item.type in {agent_message, command_execution,
#                                         file_change, mcp_tool_call, error}
#
# `error` was ABSENT from that list until #892, and the reason is worth keeping:
# these facts were "verified against real streams on disk" - five captures of
# runs that WORKED. An enumeration derived only from successful runs cannot
# contain the failure item, and nothing about the list looks incomplete. So
# `item.type: "error"` went unlooked-for, and a lane whose execution tool never
# started reported success. Treat this enumeration as a floor, not a census:
# a membership list is only as complete as the population it was drawn from.
#
# `agent_message` is deliberately NOT a tool marker - it is the model talking.
TOOL_TYPES = {
    "tool_use", "tool_call", "tool_result", "function_call", "tool",
    "command_execution", "file_change", "mcp_tool_call",
    "patch_apply", "apply_patch", "local_shell_call", "exec_command",
    # Codex multi-agent collaboration (issue #1265). The spelling is taken from
    # a REAL capture, not guessed: codex-cli 0.158.0 with `multi_agent` enabled
    # emits `item.type: "collab_tool_call"` - tests/fixtures/delegated_runs/
    # codex-collab-capture.jsonl. `collab_agent_tool_call`, the other candidate
    # the nit named, was NOT observed and is deliberately absent.
    "collab_tool_call",
}

# A stream that stops before its terminal event is a run that did not finish.
# `turn.completed` was absent from 2 of 5 codex captures - and one of those was
# a run still executing when it was sampled, which is exactly the truncation
# this detects. It is reported for every lane but only FAILS under
# --expect-tools, because a killed `exec` stream still leaves a usable answer
# while a killed `auto` stream leaves an incomplete implementation.
TERMINAL_TYPES = {"result", "turn.completed", "thread.completed", "step_finish"}

# Where a harness puts model- or harness-authored text.
TEXT_FIELDS = ("result", "text", "message", "error", "detail", "content")

signals = set()
detail = ""
rollback_warning = ""
cleanup_warnings = []
turns = None
tool_errors = 0
tool_attempts = 0
saw_tool = False
saw_terminal = False
recognized = 0
parsed = 0
unparsed = 0


def note(text):
    """Record the FIRST error text seen; later ones add nothing to triage."""
    global detail
    if text and not detail:
        detail = " ".join(str(text).split())[:300]


def type_of(node):
    return str(node.get("type", "")).lower() if isinstance(node, dict) else ""


def _walk(node):
    """Every dict and list in ``node``, depth-first, with NO depth limit.

    Iterative on purpose (issue #1265). The recursive walks this replaces
    stopped at depth 6 and reported what they had found so far - a failed
    tool call nested deeper counted as 0, the confident answer over part of
    the payload this helper exists to refuse. An explicit stack has no depth
    at which it gives up and cannot hit RecursionError; JSON from json.loads
    cannot be cyclic, so it always terminates. Children are pushed in reverse
    so the visit order matches the old recursion's.
    """
    stack = [node]
    while stack:
        current = stack.pop()
        if isinstance(current, dict):
            yield current
            stack.extend(reversed([v for v in current.values() if isinstance(v, (dict, list))]))
        elif isinstance(current, list):
            yield current
            stack.extend(reversed([v for v in current if isinstance(v, (dict, list))]))


def tool_types_in(node):
    """Every type/tool/name value in the object, so `item.type` is seen too."""
    for current in _walk(node):
        if isinstance(current, dict):
            for key, value in current.items():
                if key.lower() in ("type", "tool", "name") and isinstance(value, str):
                    yield value.lower()


def texts_of(node, depth=0):
    """Text leaves under the KNOWN payload fields, at most two levels deep.

    Deliberately shallow. The first cut walked the whole object and matched
    `[API Error` in any nested `content`, which meant a model quoting the
    banner - or this repo's own diff - read as a failed run. A guard against
    false success that manufactures false failure is not an improvement.
    """
    if depth > 2 or not isinstance(node, dict):
        return
    for key, value in node.items():
        if key.lower() not in TEXT_FIELDS:
            continue
        if isinstance(value, str):
            yield value
        elif isinstance(value, dict):
            yield from texts_of(value, depth + 1)
        elif isinstance(value, list):
            for item in value:
                if isinstance(item, str):
                    yield item
                elif isinstance(item, dict):
                    yield from texts_of(item, depth + 1)


def errored_tool_calls(node):
    """Count tool calls whose own `state.status` is "error" (issue #836).

    ONE of three recognizers, and the qualifier is load-bearing (issue
    #1054). This matches the OpenCode/gemma shape. The Codex CLI does not
    emit `state` at all and the Qwen CLI does not either, so for two of the
    three lanes this function alone could never return non-zero - see
    `errored_codex_item` and `errored_tool_results` below, and the header's
    "One counter, three harnesses, three shapes".

    This is a COUNT and nothing else. It never reaches `is_fatal`, never enters
    `signals`, and never changes the verdict - the scoping below was litigated
    once already and is correct: a denied call is the fence working, not a
    failed run. The defect #836 reports is not that these calls are missed, it
    is that NOTHING reports them, so a caller reading only the verdict cannot
    tell a run that did the work from one whose every tool call was refused.

    Named for what it counts. A denied call and a tool that failed for its own
    reasons are indistinguishable at this level, because separating them means
    matching each harness's deny-rule WORDING - a guess about format, and the
    header above commits this script to verified format facts instead. So the
    line says `TOOL_ERRORS`, not `DENIED`: the narrower name would claim more
    than the input supports.

    Scoped to tool-ish events on purpose. A `state.status` of "error" nested
    under something that is not a tool call would inflate the count, which is
    this counter's own ownership boundary; `test_a_non_tool_error_state_is_not_
    counted_as_a_tool_error` pins it.
    """
    # OWNED states only (counter-model review, #1265). A `state` counts when it
    # sits on a node that IS a tool call - one carrying its own string `tool`,
    # which is where every OpenCode/gemma capture on disk puts it
    # (`part: {"tool": ..., "type": "tool", "state": {...}}`). And the walk does
    # not descend INTO a tool call: its arguments and returned data are not
    # calls, so an error state inside a successful call's output is a neighbour
    # and must not be counted. Removing the depth cap made that distinction
    # matter; the cap had only been hiding it.
    found = 0
    stack = [node]
    while stack:
        current = stack.pop()
        if isinstance(current, list):
            stack.extend(v for v in current if isinstance(v, (dict, list)))
            continue
        if not isinstance(current, dict):
            continue
        if isinstance(current.get("tool"), str):
            state = current.get("state")
            if isinstance(state, dict) and str(state.get("status", "")).lower() == "error":
                found += 1
            continue
        stack.extend(v for v in current.values() if isinstance(v, (dict, list)))
    return found


def attempted_tool_calls(node):
    """Count every OpenCode/gemma tool call attempted, success or failure
    (issue #1365).

    The sibling of `errored_tool_calls` with the `state.status` filter
    removed: every node carrying its own string `tool` key is one attempted
    call, counted exactly once (the walk does not descend into it, same as
    the error counter). Used only to tell "some calls succeeded" from "every
    attempted call failed" - never to decide a verdict on its own, and never
    combined with `errored_tool_calls`' count without also comparing them.
    """
    found = 0
    stack = [node]
    while stack:
        current = stack.pop()
        if isinstance(current, list):
            stack.extend(v for v in current if isinstance(v, (dict, list)))
            continue
        if not isinstance(current, dict):
            continue
        if isinstance(current.get("tool"), str):
            found += 1
            continue
        stack.extend(v for v in current.values() if isinstance(v, (dict, list)))
    return found


#: Item ids already counted as a failed Codex tool call. The Codex CLI reports
#: ONE call across SEVERAL events carrying the same `item.id` - `item.started`
#: then `item.completed` in every capture on disk, and the binary also emits
#: `item.updated`. Counting per event would let a single failed command inflate
#: the number, which is this defect's mirror image: a count that cannot be
#: trusted in the other direction is no more usable than one stuck at zero.
counted_codex_items = set()


#: Item statuses that report a call did not succeed.
#:
#: `failed` is observed in the exec stream this helper reads
#: (`codex-command-failed.jsonl`). `declined` is NOT, and the difference is
#: recorded rather than smoothed over: a counter-model reviewer raised it from
#: upstream Rust source, and measuring the shipped binary (codex-cli 0.155.1)
#: put it in the OTHER protocol - `declined` sits beside the camelCase
#: `inProgress` status matchers (2 of 80 occurrences) and beside NONE of the 47
#: snake_case `in_progress` ones, and the exec JSONL is snake_case throughout.
#:
#: It is matched anyway, because the two risks are not symmetric. Missing it
#: would be a false zero, which is this issue's whole defect; matching it
#: spuriously is impossible, since only a payload literally carrying
#: `"status": "declined"` can match and that string has exactly one meaning.
#: This buys nothing today and costs nothing, which is the only shape of
#: speculative match that belongs in a file committed to verified format facts.
FAILED_ITEM_STATUSES = {"failed", "declined"}


def item_reports_failure(item):
    """Either of Codex's two failure signals on a tool item (issue #1054).

    A failing `status` is the harness's verdict on the call; a non-zero
    `exit_code` is the command's own. Both are checked rather than one assumed
    redundant, because this counter's entire defect was a recognizer that
    matched a single spelling of a fact and reported 0 for every other - and
    the two arms are pinned INDEPENDENTLY in the suite, since a payload
    carrying both proves only that their disjunction works.

    `isinstance(True, int)` is True in Python, so bools are excluded
    explicitly: `"exit_code": true` is not a non-zero exit status, and counting
    it would be fabricated specificity - a number that looks like evidence and
    was never measured.
    """
    if str(item.get("status", "")).lower() in FAILED_ITEM_STATUSES:
        return True
    exit_code = item.get("exit_code")
    if isinstance(exit_code, bool) or not isinstance(exit_code, int):
        return False
    return exit_code != 0


def errored_codex_item(node):
    """Count a Codex CLI tool item that reported failure (issue #1054).

    Verified against a real capture, not inferred from the docs:
    `tests/fixtures/delegated_runs/codex-command-failed.jsonl` is a genuine
    `codex exec --json` run whose command exited 3, and it lands as

        {"type": "item.completed",
         "item": {"id": "item_1", "type": "command_execution",
                  "command": "...", "exit_code": 3, "status": "failed"}}

    with no `state` key anywhere, which is why `errored_tool_calls` above
    returned 0 for it and the helper then said "no tool call reported an
    error" - an affirmative claim, not a silence.

    Structural, like `is_fatal_item`, and for its reason: it reads exactly
    `node["item"]` and no other depth, so a gemma tool call - whose error lives
    under `part.state` and which has no `item` key - cannot reach it, and a
    `status` belonging to some neighbouring object cannot either.

    Scoped to items whose OWN type is a tool type. `agent_message`, `reasoning`
    and `todo_list` items are the model talking, not tool calls. An item whose
    own type is `"error"` is the harness talking about ITSELF; that is
    `is_fatal_item`'s population, and it feeds a verdict this counter must
    never touch.
    """
    if not type_of(node).startswith("item."):
        return 0
    item = node.get("item")
    if not isinstance(item, dict):
        return 0
    if str(item.get("type", "")).lower() not in TOOL_TYPES:
        return 0
    if not item_reports_failure(item):
        return 0
    item_id = item.get("id")
    if isinstance(item_id, str) and item_id:
        if item_id in counted_codex_items:
            return 0
        counted_codex_items.add(item_id)
    return 1


#: Attempt-side dedupe set, kept SEPARATE from `counted_codex_items` (issue
#: #1365). The two counters answer different questions - "how many calls
#: failed" vs. "how many were attempted" - so a call already claimed by the
#: error counter's id set must still be countable here, and vice versa.
counted_codex_attempt_items = set()


def item_is_resolved(item):
    """Whether a Codex tool item reached a terminal outcome (issue #1365,
    counter-model review, SECOND PASS finding).

    `item.started` (and `item.updated` mid-command) carries `status:
    "in_progress"` and `exit_code: null` - a call still RUNNING, neither a
    success nor a failure yet. Counting it as an attempt before it resolves
    lets an unresolved call sit in the denominator: two commands fail, a
    third only ever reaches `item.started` before the stream ends on
    `turn.completed` (a malformed capture, but not an impossible one), and
    without this check `tool_attempts` (3) would not equal `tool_errors` (2)
    - masking a run where nothing that finished succeeded.

    POSITIVE evidence only, not an exclusion list - the first cut returned
    "anything that isn't the known in-flight spelling", and a counter-model
    second pass caught the hole that shape always has: `status: null` reads
    as the Python string `"none"` once lower-cased, which is not
    `"in_progress"`, so it was being counted as RESOLVED. An unrecognized
    status - `null`, a future harness spelling, anything not verified here -
    must read as unresolved, exactly like a value this script has never
    seen reads as `unknown` everywhere else in it. `status: "completed"` is
    the one success spelling observed in every real capture on disk; a
    non-bool integer `exit_code` is the command's own terminal signal,
    independent of how `status` is spelled.
    """
    if item_reports_failure(item):
        return True
    if str(item.get("status", "")).lower() == "completed":
        return True
    exit_code = item.get("exit_code")
    return isinstance(exit_code, int) and not isinstance(exit_code, bool)


def attempted_codex_item(node):
    """Count a Codex CLI tool item attempted and RESOLVED, success or
    failure (#1365).

    Sibling of `errored_codex_item` with the failure filter replaced by
    `item_is_resolved` (see its docstring for why "attempted" must mean
    "finished", not "started"). Counts every tool-type item the harness
    reports - `command_execution`, `file_change`, `mcp_tool_call`,
    `collab_tool_call`, and any other member of `TOOL_TYPES` the two
    counters already share. A lane's recognizer sees only what `TOOL_TYPES`
    names; an item type absent from that set (none are known today) is
    invisible to both this counter and `errored_codex_item` alike, which is
    the existing scope, not a new gap.

    Same `item.id` dedupe discipline as the error counter, on its OWN set:
    Codex reports one call across several events (`item.started`,
    `item.updated`, `item.completed`) sharing an id, and counting per event
    would inflate an attempt into several.
    """
    if not type_of(node).startswith("item."):
        return 0
    item = node.get("item")
    if not isinstance(item, dict):
        return 0
    if str(item.get("type", "")).lower() not in TOOL_TYPES:
        return 0
    if not item_is_resolved(item):
        return 0
    item_id = item.get("id")
    if isinstance(item_id, str) and item_id:
        if item_id in counted_codex_attempt_items:
            return 0
        counted_codex_attempt_items.add(item_id)
    return 1


def errored_tool_results(node):
    """Count Claude-shaped `tool_result` blocks whose `is_error` is true (#1054).

    The Qwen lane. Read out of the installed CLI's own source rather than
    guessed - `@qwen-code/qwen-code`'s `emitToolResult` builds

        {"type": "user",
         "message": {"role": "user", "content": [
             {"type": "tool_result", "tool_use_id": "...", "is_error": true}]}}

    from `is_error = Boolean(response.error) || Boolean(responsePartsError)`,
    which is exactly a denied or independently failed call: this counter's
    population, in the same breadth the name claims. The same source pushes a
    `permissionDenials` entry when `errorType` is `EXECUTION_DENIED`, so denial
    is in there too, indistinguishable at this level as everywhere else.

    `is_fatal` reads `is_error` only at an event's TOP level - deliberately, so
    a denied call is not a failed run - and this one is two levels down, so
    nothing in the helper saw it at all.

    Structural for the third time, for the third instance of one reason:
    reading exactly `node["message"]["content"][]` keeps an `is_error`
    belonging to something else out of the count.
    """
    message = node.get("message")
    if not isinstance(message, dict):
        return 0
    content = message.get("content")
    if not isinstance(content, list):
        return 0
    return sum(
        1
        for block in content
        if isinstance(block, dict)
        and str(block.get("type", "")).lower() == "tool_result"
        and block.get("is_error") is True
    )


def attempted_tool_results(node):
    """Count every Qwen `tool_result` block attempted, success or failure
    (issue #1365).

    Sibling of `errored_tool_results` with the `is_error` filter removed.
    Same structural scope: exactly `node["message"]["content"][]`, so a
    `tool_result` belonging to something else cannot inflate the count.
    """
    message = node.get("message")
    if not isinstance(message, dict):
        return 0
    content = message.get("content")
    if not isinstance(content, list):
        return 0
    return sum(
        1
        for block in content
        if isinstance(block, dict) and str(block.get("type", "")).lower() == "tool_result"
    )


def is_fatal(node):
    """Harness-level failure, judged at the TOP level of an event only.

    Scoped deliberately. Scanning every nesting level for `is_error` or a
    non-empty `error` key made a DENIED TOOL CALL fatal - and a denied command
    is the /gemma:auto fence working exactly as designed ("A model that tries
    `git commit` once and moves on is behaving exactly as designed"). The
    helper would have contradicted the document it serves.
    """
    if node.get("is_error") is True:
        return True
    if type_of(node) == "error" or type_of(node).endswith(".error"):
        return True
    if str(node.get("subtype", "")).lower() == "error":
        return True
    error = node.get("error")
    return error not in (None, "", [], {}, False)


def is_fatal_item(node):
    """An ITEM whose OWN type is "error".

    NOT sufficient for failure on its own, and that is the whole subtlety.

    Deliberately NOT recursive, and deliberately not part of `is_fatal`. The
    distinction that makes this safe is structural rather than a matter of
    degree:

      - a `state.status == "error"` NESTED INSIDE a tool call is a denied or
        failed call. That is the /gemma:auto fence working as designed, it is
        `TOOL_ERRORS` business, and making `is_fatal` recursive to catch the
        case below would re-break it (see `is_fatal`'s note).
      - an ITEM whose own `type` is "error" is not a tool call at all. It is
        the harness talking about itself.

    BUT the harness uses that same item for benign things. Read from codex's
    own `event_processor_with_jsonl_output.rs`, `ThreadItemDetails::Error` is
    emitted for `ConfigWarning`, `DeprecationNotice` and `ModelRerouted` - all
    of which then return `CodexStatus::Running` and the run continues normally.
    A genuinely critical error takes a DIFFERENT shape, `ThreadEvent::Error`, a
    TOP-LEVEL `{"type":"error"}` event, which `is_fatal` already catches and
    which this function does not touch.

    So an error item alone means "the harness said something about itself",
    which is worth SURFACING and is not worth failing a run over. What makes
    the #892 case a failure is the CONJUNCTION: the harness announced an error
    AND nothing ever ran. That is the difference between "the run did nothing"
    and "the run could not do anything", which is the difference the issue is
    actually about.

    This reads exactly `node["item"]["type"]` and no other depth, so a denied
    tool call - which carries its error under `part.state` and has no `item`
    key - cannot reach it.
    """
    item = node.get("item")
    if not isinstance(item, dict):
        return False
    return str(item.get("type", "")).lower() == "error"


def item_error_message(node):
    """The item's own message, so the operator sees WHY and not only THAT.

    Without this the only signal is `no-tool-use`, which this helper's own
    documentation gives a benign reading ("a question can legitimately be
    answered without touching a file"). That is the difference between "the run
    did nothing" and "the run could not do anything" - between re-running the
    prompt and installing a missing binary.
    """
    item = node.get("item")
    if not isinstance(item, dict):
        return ""
    message = item.get("message")
    return message if isinstance(message, str) else ""


saw_item_error = False
stderr_arg = sys.argv[7] if len(sys.argv) > 7 else ""
expected_run_id = sys.argv[9] if len(sys.argv) > 9 else ""
seal_ctx = None
seal_binding_error = ""
_GIT_ROUTING_VARS = frozenset({
    "GIT_DIR",
    "GIT_WORK_TREE",
    "GIT_COMMON_DIR",
    "GIT_INDEX_FILE",
    "GIT_OBJECT_DIRECTORY",
    "GIT_ALTERNATE_OBJECT_DIRECTORIES",
    "GIT_SUPER_PREFIX",
})
_CODEX_SNAP_PREFIXES = ("delegated-step4-exec", "delegated-retry-exec", ".delegated-step4-exec", ".delegated-retry-exec")
_CODEX_SNAP_RE = re.compile(r"^delegated-(step4|retry)-exec-([0-9a-f]{16,32})\.jsonl$")
_CODEX_SNAP_ERR_RE = re.compile(r"^delegated-(step4|retry)-exec-([0-9a-f]{16,32})\.jsonl\.stderr$")
_MANAGED_STATE_DIR_RE = re.compile(r"^(?:codex|qwen|gemma)-issue-[0-9]+-[0-9a-f]{16}$")


def _is_managed_state_path(p):
    """True when p sits inside a cpp-delegated-auto/<lane>-issue-<N>-<key> directory (any HOME)."""
    parent = p.parent
    return (
        parent.parent.name.casefold() == "cpp-delegated-auto"
        and bool(_MANAGED_STATE_DIR_RE.fullmatch(parent.name.casefold()))
    )


def _classify_codex_snap(name, *, expect_stderr):
    """Classify reserved Codex snapshot names (including internal .claimed- files and
    Unicode case-folded spellings on case-insensitive filesystems) before validating exact
    canonical grammar and stream role. Returns None if outside the reserved namespace."""
    folded = name.casefold()
    if not folded.startswith(_CODEX_SNAP_PREFIXES):
        return None
    if folded.startswith(".") or ".claimed-" in folded:
        raise OSError(f"internal claimed codex snapshot {name} cannot be sealed")
    if expect_stderr:
        m = _CODEX_SNAP_ERR_RE.match(name)
        if not m:
            if _CODEX_SNAP_RE.match(name):
                raise OSError(f"codex stdout snapshot {name} cannot be supplied as --stderr")
            raise OSError(f"codex stderr snapshot {name} has an invalid execution generation suffix")
        return m.group(1), m.group(2)
    m = _CODEX_SNAP_RE.match(name)
    if not m:
        if _CODEX_SNAP_ERR_RE.match(name):
            raise OSError(f"codex stderr snapshot {name} cannot be supplied as stdout")
        raise OSError(f"codex capture snapshot {name} lacks a valid execution generation suffix")
    return m.group(1), m.group(2)


# Resolve sealing context and verify capture/stderr pair identity BEFORE reading
# or parsing either stream (#2138). A rejected cross-worktree, wrong-lane,
# invalid-generation, reversed-role, or mismatched initial/retry capture fails
# closed as seal-failed without attributing another execution's signals or counters.
if seal_mode:
    try:
        home = os.environ.get("HOME", "")
        if not home:
            raise OSError("HOME is unset")
        wt_arg = sys.argv[8] if len(sys.argv) > 8 else ""
        git_base = ["git", "-C", wt_arg] if wt_arg else ["git"]
        git_env = {k: v for k, v in os.environ.items() if k not in _GIT_ROUTING_VARS}
        wt = os.path.realpath(
            os.fsdecode(subprocess.check_output([*git_base, "rev-parse", "--show-toplevel"], env=git_env).removesuffix(b"\n"))
        )
        if wt_arg and os.path.realpath(wt_arg) != wt:
            raise OSError(f"--worktree {wt_arg!r} is not the root of checkout {wt!r}")
        git_dir = os.path.realpath(
            os.fsdecode(subprocess.check_output([*git_base, "rev-parse", "--absolute-git-dir"], env=git_env).removesuffix(b"\n"))
        )
        key = hashlib.sha256(
            os.fsencode(git_dir) + b"\0" + os.fsencode(os.environ.get("CLAUDE_CODE_SESSION_ID", ""))
        ).hexdigest()[:16]
        cache_parent = pathlib.Path(home) / ".cache"
        root = cache_parent / "cpp-delegated-auto"
        state = root / f"{lane_name}-issue-{issue_num}-{key}"
        src_resolved = pathlib.Path(path).resolve()
        git_dir_path = pathlib.Path(git_dir)
        root_resolved = root.resolve()
        state_resolved = state.resolve()
        expected_phase = "step4" if seal_mode == "initial" else "retry"
        driver_managed_src = False
        codex_snap_gen = ""
        src_codex = _classify_codex_snap(src_resolved.name, expect_stderr=False)
        if src_codex is not None:
            driver_managed_src = True
            snap_phase, codex_snap_gen = src_codex
            if lane_name != "codex":
                raise OSError(f"codex capture snapshot {src_resolved.name} cannot be sealed under lane {lane_name}")
            if src_resolved.parent != git_dir_path:
                raise OSError("capture snapshot belongs to a different worktree")
            if snap_phase != expected_phase:
                raise OSError(f"capture snapshot {src_resolved.name} does not match --seal-state {seal_mode}")
        if src_resolved.parent.parent == root_resolved or _is_managed_state_path(src_resolved):
            driver_managed_src = True
            if src_resolved.parent != state_resolved:
                raise OSError("capture stream belongs to a different worktree or issue state directory")
        expected_stderr = src_resolved.with_name(src_resolved.name + ".stderr")
        if driver_managed_src and not stderr_arg:
            raise OSError("driver-managed capture sealing requires its paired --stderr sibling")
        if stderr_arg:
            stderr_resolved = pathlib.Path(stderr_arg).resolve()
            err_codex = _classify_codex_snap(stderr_resolved.name, expect_stderr=True)
            if driver_managed_src:
                if stderr_resolved != expected_stderr:
                    raise OSError("declared stderr capture does not match the selected execution capture")
            else:
                if err_codex is not None:
                    err_phase, _err_gen = err_codex
                    if lane_name != "codex":
                        raise OSError(f"codex stderr snapshot {stderr_resolved.name} cannot be sealed under lane {lane_name}")
                    if stderr_resolved.parent != git_dir_path:
                        raise OSError("declared stderr snapshot belongs to a different worktree")
                    if err_phase != expected_phase:
                        raise OSError(f"declared stderr snapshot {stderr_resolved.name} does not match --seal-state {seal_mode}")
                    if stderr_resolved != expected_stderr:
                        raise OSError("declared stderr snapshot does not match the selected stdout capture")
                if stderr_resolved.parent.parent == root_resolved or _is_managed_state_path(stderr_resolved):
                    if stderr_resolved.parent != state_resolved:
                        raise OSError("declared stderr capture belongs to a different worktree or issue state directory")
                    if stderr_resolved != expected_stderr:
                        raise OSError("declared stderr capture does not match the selected stdout capture")
        seal_ctx = (wt, git_dir, cache_parent, root, state, codex_snap_gen)
    except (OSError, subprocess.SubprocessError) as exc:
        seal_binding_error = str(exc)
        signals.add("seal-failed")
        note(f"could not seal verified stream: {exc}")


def _scan_stderr_api_errors(handle, *, replace_detail=False):
    """Bounded O(1)-memory incremental recognizer for `[API Error` banners on CR/LF lines.
    Retains at most 320 characters per line so multi-megabyte single-line diagnostics never
    inflate memory or repeatedly re-scan earlier bytes."""
    decoder = codecs.getincrementaldecoder("utf-8")(errors="replace")
    prefix = ""
    at_start = True
    discarding = False
    banner = "[API Error"
    max_keep = 320
    replaced_detail = False

    def _finish_line():
        nonlocal prefix, at_start, discarding, replaced_detail
        global detail
        if not discarding and prefix.startswith(banner):
            signals.add("api-error")
            if replace_detail and not replaced_detail:
                detail = " ".join(prefix.strip().split())[:300]
                replaced_detail = True
            else:
                note(prefix.strip())
        prefix = ""
        at_start = True
        discarding = False

    def _feed_segment(seg):
        nonlocal prefix, at_start, discarding
        if discarding or not seg:
            return
        if at_start:
            seg = seg.lstrip()
            if not seg:
                return
            at_start = False
        if len(prefix) < max_keep:
            prefix += seg[: max_keep - len(prefix)]
        if len(prefix) >= len(banner) and not prefix.startswith(banner):
            discarding = True
            prefix = ""
        elif len(prefix) < len(banner) and not banner.startswith(prefix):
            discarding = True
            prefix = ""

    def _feed_text(text):
        pos = 0
        n = len(text)
        while pos < n:
            idx_n = text.find("\n", pos)
            idx_r = text.find("\r", pos)
            if idx_n == -1 and idx_r == -1:
                _feed_segment(text[pos:])
                break
            if idx_n == -1:
                cut = idx_r
            elif idx_r == -1:
                cut = idx_n
            else:
                cut = idx_n if idx_n < idx_r else idx_r
            _feed_segment(text[pos:cut])
            _finish_line()
            pos = cut + 1

    while True:
        chunk = handle.read(65536)
        if not chunk:
            break
        _feed_text(decoder.decode(chunk, False))
    _feed_text(decoder.decode(b"", True))
    _finish_line()


def _iter_stream_lines(handle, chunk_sink=None, hasher=None):
    """Yield lines split on CR/LF/CRLF in O(N) time without splitting U+2028/U+2029."""
    decoder = codecs.getincrementaldecoder("utf-8")(errors="replace")
    parts_buf = []
    pending_cr = False
    while True:
        chunk = handle.read(65536)
        if not chunk:
            break
        if chunk_sink is not None:
            chunk_sink.append(chunk)
        if hasher is not None:
            hasher.update(chunk)
        text = decoder.decode(chunk, False)
        if pending_cr:
            if text.startswith("\n"):
                text = text[1:]
            pending_cr = False
        if text.endswith("\r"):
            pending_cr = True
            text = text[:-1]
        if "\r" in text:
            text = text.replace("\r\n", "\n").replace("\r", "\n")
        if "\n" in text:
            seg = text.split("\n")
            if parts_buf:
                parts_buf.append(seg[0])
                yield "".join(parts_buf)
                parts_buf.clear()
            else:
                yield seg[0]
            for mid in seg[1:-1]:
                yield mid
            if seg[-1]:
                parts_buf.append(seg[-1])
        elif text:
            parts_buf.append(text)
        if pending_cr:
            yield "".join(parts_buf)
            parts_buf.clear()
    tail = decoder.decode(b"", True)
    if pending_cr and tail.startswith("\n"):
        tail = tail[1:]
    if "\r" in tail:
        tail = tail.replace("\r\n", "\n").replace("\r", "\n")
    if "\n" in tail:
        seg = tail.split("\n")
        if parts_buf:
            parts_buf.append(seg[0])
            yield "".join(parts_buf)
            parts_buf.clear()
        else:
            yield seg[0]
        for mid in seg[1:-1]:
            yield mid
        if seg[-1]:
            yield seg[-1]
    elif tail or parts_buf:
        if tail:
            parts_buf.append(tail)
        yield "".join(parts_buf)


seal_chunks = [] if seal_mode else None
seal_hasher = hashlib.sha256() if seal_mode else None
src_identity = None
stderr_identity = None


def _process_stdout_lines(handle):
    global parsed, unparsed, recognized, saw_tool, saw_terminal, turns
    global tool_errors, tool_attempts, saw_item_error
    for raw_line in _iter_stream_lines(handle, chunk_sink=seal_chunks, hasher=seal_hasher):
        line = raw_line.strip()
        if not line:
            continue
        try:
            obj = json.loads(line)
        except RecursionError:
            # A line nested past json.loads' own recursion limit. It may well BE
            # JSON - an event this helper cannot read, which could have been a
            # failure - so unlike a banner it is not harmless: `line-too-deep`
            # fails the run, while the rest of the stream is still read and the
            # line is counted (counter-model review, #1265).
            unparsed += 1
            signals.add("line-too-deep")
            continue
        except (ValueError, TypeError):
            # Not JSON: a harness banner or a stderr line that landed in the
            # stream. That banner is sometimes exactly where the error surfaces.
            # Counted (issue #1265): a line this helper could not read is part
            # of the payload, and must not vanish from the denominator.
            unparsed += 1
            if line.lstrip().startswith("[API Error"):
                signals.add("api-error")
                note(line)
            continue
        parsed += 1
        if not isinstance(obj, dict):
            continue

        kind = type_of(obj)
        if kind:
            recognized += 1

        if any(value in TOOL_TYPES for value in tool_types_in(obj)):
            saw_tool = True
            # Only within a tool event: see errored_tool_calls' ownership note.
            # Three recognizers because there are three harnesses and each
            # writes a failed call down differently (issue #1054). They are
            # disjoint on every stream on disk - a codex item carries no
            # `state`, a gemma part no `item`, a qwen tool_result neither -
            # so one call cannot be counted twice by two of them.
            tool_errors += errored_tool_calls(obj)
            tool_errors += errored_codex_item(obj)
            tool_errors += errored_tool_results(obj)
            # Same three-recognizer split, counting every attempt rather than
            # only the failed ones (issue #1365) - needed to tell "some calls
            # succeeded" from "every attempted call failed".
            tool_attempts += attempted_tool_calls(obj)
            tool_attempts += attempted_codex_item(obj)
            tool_attempts += attempted_tool_results(obj)

        terminal = kind in TERMINAL_TYPES
        if terminal:
            saw_terminal = True
            if isinstance(obj.get("num_turns"), int):
                turns = obj["num_turns"] if turns is None else max(turns, obj["num_turns"])

        item_error = is_fatal_item(obj)
        if item_error:
            # Always surfaced, never fatal by itself: see is_fatal_item. The
            # message is the point - without it the only signal is
            # `no-tool-use`, which this helper documents as benign.
            signals.add("error-item")
            saw_item_error = True
            note(item_error_message(obj))

        fatal = is_fatal(obj)
        if fatal:
            signals.add("error-payload")
            if isinstance(obj.get("error"), str):
                note(obj["error"])

        # The Qwen false-success signature lives in the TERMINAL payload; an
        # explicit error event is the other place a harness announces it.
        if terminal or fatal:
            for text in texts_of(obj):
                if text.lstrip().startswith("[API Error"):
                    signals.add("api-error")
                    note(text)


stdout_io_error = False
if not seal_binding_error:
    if seal_mode:
        open_flags = os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0) | getattr(os, "O_NONBLOCK", 0)
        fd = None
        try:
            fd = os.open(path, open_flags)
            st = os.fstat(fd)
            if not stat.S_ISREG(st.st_mode) or st.st_uid != os.getuid():
                raise OSError("unsafe delegated capture file")
            src_identity = (st.st_dev, st.st_ino)
            handle = os.fdopen(fd, "rb")
            fd = None
            with handle:
                _process_stdout_lines(handle)
        except OSError as exc:
            if fd is not None:
                try:
                    os.close(fd)
                except OSError:
                    pass
            stdout_io_error = True
            signals.add("output-unreadable")
            note(f"could not read {path}: {exc}")
    else:
        try:
            with open(path, "rb") as handle:
                _process_stdout_lines(handle)
        except OSError as exc:
            stdout_io_error = True
            signals.add("output-unreadable")
            note(f"could not read {path}: {exc}")

# Inspect declared paired stderr capture ONLY when --stderr was explicitly
# provided (#2138). Legacy JSONL-only callers stay unaffected; missing,
# symlinked, non-regular (including FIFOs), wrong-owner (under --seal-state)
# or unreadable declared stderr files fail visibly without blocking.
if stderr_arg and not seal_binding_error:
    stderr_path = pathlib.Path(stderr_arg)
    try:
        s_fd = os.open(stderr_path, os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0) | getattr(os, "O_NONBLOCK", 0))
    except OSError as exc:
        signals.add("stderr-unreadable")
        note(f"declared stderr capture unreadable: {exc}")
    else:
        try:
            s_st = os.fstat(s_fd)
            if not stat.S_ISREG(s_st.st_mode) or (seal_mode and s_st.st_uid != os.getuid()):
                os.close(s_fd)
                signals.add("stderr-unreadable")
                note("declared stderr capture is not an owned regular file")
            else:
                stderr_identity = (s_st.st_dev, s_st.st_ino)
                with os.fdopen(s_fd, "rb") as sfh:
                    _scan_stderr_api_errors(sfh, replace_detail=stdout_io_error)
        except OSError as exc:
            try:
                os.close(s_fd)
            except OSError:
                pass
            signals.add("stderr-unreadable")
            note(f"declared stderr capture unreadable: {exc}")

if not seal_binding_error and not stdout_io_error:
    if parsed == 0 or recognized == 0:
        # Parsed nothing, or parsed only objects with no recognizable event shape
        # (`{}` repeated is the degenerate case). Neither is a run.
        signals.add("output-unrecognized")
    else:
        if not saw_tool:
            signals.add("no-tool-use")
            if saw_item_error:
                # The harness announced an error AND nothing ever ran. Neither half
                # is a failure alone: an error item can be a deprecation notice,
                # and a no-tool run can be a question legitimately answered without
                # touching a file. Together they are a run that COULD NOT act.
                signals.add("error-payload")
        if not saw_terminal:
            signals.add("no-terminal-event")
        if turns is not None and turns <= 1:
            signals.add("no-turns")
        # issue #1365, extended to N=1 by issue #1379: at least one tool call was
        # attempted and EVERY one of them failed. #1365 originally required > 1
        # attempts so this could not re-flag #836/#892/#1054's pinned
        # single-attempt cases (a denied `git commit`, tried once, the model
        # moves on - the fence working as designed). #1379's owner ruling settled
        # that the `> 1` floor was test-compatibility scoping, not a principled
        # claim that N=1 differs from N>1: none of the four pinned fixtures has
        # #836's "denied among successful others" shape, each is one attempt in
        # total, and #836's own `is_fatal` (process health) is untouched either
        # way - this signal answers the SEPARATE "did the work happen" question
        # #836 explicitly left open, and "every tool it tried came back failed"
        # is never a legitimate outcome whatever N is. Always fails the run - not
        # gated behind --expect-tools, unlike the three signals above, because
        # unlike "the model asked no tools", "every tool it tried came back
        # failed" is never a legitimate outcome. DELEGATED_RUN_TOOL_ATTEMPTS is
        # emitted alongside DELEGATED_RUN_TOOL_ERRORS so a caller never sees a
        # bare STATUS: failure - it can always tell a 1-of-1 denial from a
        # multi-attempt wipeout from the counts, without this helper ever parsing
        # deny-rule text to do it for them.
        if tool_errors > 0 and tool_errors == tool_attempts:
            signals.add("all-tools-failed")

sealed_sha256 = ""
if seal_mode:
    will_fail = exit_code != 0
    for sig in signals:
        if sig in ("no-turns", "no-tool-use", "no-terminal-event"):
            if expect_tools:
                will_fail = True
        elif sig != "error-item":
            will_fail = True
    if not will_fail and seal_ctx is not None:
        try:
            wt, git_dir, cache_parent, root, state, codex_snap_gen = seal_ctx

            def _lstat_or_none(target):
                """Return lstat result, or None ONLY on genuine absence (ENOENT/ENOTDIR).
                Filesystem errors like EIO or EACCES propagate so unavailable state
                is never misclassified as absent."""
                try:
                    return os.lstat(target)
                except OSError as exc:
                    if exc.errno in (errno.ENOENT, errno.ENOTDIR):
                        return None
                    raise

            old_umask = os.umask(0o077)
            try:
                try:
                    cache_parent.mkdir(mode=0o700, exist_ok=True)
                except FileExistsError:
                    pass
                c_st = os.lstat(cache_parent)
                if not stat.S_ISDIR(c_st.st_mode) or c_st.st_uid != os.getuid() or (c_st.st_mode & 0o022) != 0:
                    raise OSError(f"unsafe cache parent directory {cache_parent}")
                for directory in (root, state):
                    try:
                        directory.mkdir(mode=0o700, exist_ok=True)
                    except FileExistsError:
                        pass
                    st = os.lstat(directory)
                    if not stat.S_ISDIR(st.st_mode) or st.st_uid != os.getuid():
                        raise OSError(f"unsafe state directory {directory}")
                    os.chmod(directory, 0o700)
            finally:
                os.umask(old_umask)
            dst = state / "latest-exec.jsonl"
            tf = state / "review-tally"
            rf = state / "run-id"
            journal = state / ".seal-in-progress"
            lock_path = state / ".seal.lock"

            # When consuming a worktree-scoped Codex snapshot generation, acquire an
            # outer lock INSIDE git_dir (shared across all $HOME directories for the
            # same physical worktree) BEFORE the per-state `.seal.lock`, and atomically
            # claim the snapshot pair via rename before publishing state so concurrent
            # checkers (even with distinct private $HOME dirs) or failed post-commit
            # unlinks can never consume or replay the same generation twice.
            snap_lock_fd = None
            if lane_name == "codex" and codex_snap_gen:
                snap_lock_path = pathlib.Path(git_dir) / ".delegated-codex-snap.lock"
                snap_lock_st = _lstat_or_none(snap_lock_path)
                if snap_lock_st is not None and not stat.S_ISREG(snap_lock_st.st_mode):
                    raise OSError(f"refusing unsafe snapshot lock {snap_lock_path}")
                snap_lock_fd = os.open(
                    snap_lock_path, os.O_RDWR | os.O_CREAT | getattr(os, "O_NOFOLLOW", 0), 0o600
                )
                try:
                    sl_st = os.fstat(snap_lock_fd)
                    if not stat.S_ISREG(sl_st.st_mode) or sl_st.st_uid != os.getuid():
                        raise OSError(f"refusing unsafe snapshot lock {snap_lock_path}")
                    os.fchmod(snap_lock_fd, 0o600)
                    fcntl.flock(snap_lock_fd, fcntl.LOCK_EX)
                except BaseException:
                    try:
                        os.close(snap_lock_fd)
                    except OSError:
                        pass
                    snap_lock_fd = None
                    raise

            try:
                lock_st = _lstat_or_none(lock_path)
                if lock_st is not None and not stat.S_ISREG(lock_st.st_mode):
                    raise OSError(f"refusing unsafe state lock {lock_path}")

                lock_fd = os.open(lock_path, os.O_RDWR | os.O_CREAT | getattr(os, "O_NOFOLLOW", 0), 0o600)
                try:
                    l_st = os.fstat(lock_fd)
                    if not stat.S_ISREG(l_st.st_mode) or l_st.st_uid != os.getuid():
                        raise OSError(f"refusing unsafe state lock {lock_path}")
                    os.fchmod(lock_fd, 0o600)
                    fcntl.flock(lock_fd, fcntl.LOCK_EX)

                    # Validate mutable state files ONLY under the exclusive lock so cooperating
                    # writers never race on journal or state-file transitions.
                    for guard_path in (dst, tf, rf, journal):
                        g_st = _lstat_or_none(guard_path)
                        if g_st is not None and (not stat.S_ISREG(g_st.st_mode) or g_st.st_uid != os.getuid()):
                            raise OSError(f"refusing unsafe state file {guard_path}")

                    # Revalidate opened Codex generation snapshot identities under both locks before
                    # publishing so concurrent checkers (same or different sessions) parsing the
                    # same generation cannot both consume and seal it.
                    codex_snap_pair = None
                    if lane_name == "codex" and codex_snap_gen:
                        src_p = pathlib.Path(path)
                        err_p = pathlib.Path(stderr_arg)
                        cur_src_st = _lstat_or_none(src_p)
                        cur_err_st = _lstat_or_none(err_p)
                        if (
                            cur_src_st is None
                            or cur_err_st is None
                            or not stat.S_ISREG(cur_src_st.st_mode)
                            or not stat.S_ISREG(cur_err_st.st_mode)
                            or cur_src_st.st_uid != os.getuid()
                            or cur_err_st.st_uid != os.getuid()
                            or (cur_src_st.st_dev, cur_src_st.st_ino) != src_identity
                            or (cur_err_st.st_dev, cur_err_st.st_ino) != stderr_identity
                        ):
                            raise OSError(
                                f"codex capture generation {codex_snap_gen} was already consumed or replaced"
                            )
                        codex_snap_pair = (src_p, err_p)

                    had_prior_journal = _lstat_or_none(journal) is not None
                    if seal_mode == "retry" and had_prior_journal:
                        raise OSError("previous seal was interrupted mid-commit; rerun from Step 4")
                    planned_writes = [(dst, seal_chunks)]
                    if seal_mode == "retry":
                        enrolled_st = _lstat_or_none(pathlib.Path(wt) / "docs" / "measurements" / "counter-model")
                        enrolled = enrolled_st is not None and stat.S_ISDIR(enrolled_st.st_mode)
                        tf_st = _lstat_or_none(tf)
                        rf_st = _lstat_or_none(rf)
                        ps = tf.read_text(encoding="utf-8").split() if tf_st is not None else []
                        rid = rf.read_text(encoding="utf-8").strip() if rf_st is not None else ""
                        ok = (
                            len(ps) == 5
                            and all(x.isdigit() for x in ps)
                            and int(ps[0]) >= 1
                            and int(ps[1]) == int(ps[0])
                            and len(rid) == 32
                        )
                        if enrolled and not ok:
                            raise OSError(
                                "missing review history for enrolled retry; rerun from Step 4 or restore review-tally"
                            )
                        if enrolled:
                            if not expected_run_id or expected_run_id != rid:
                                raise OSError(
                                    "retry run-id does not match current run history; rerun from Step 4"
                                )
                        else:
                            if rf_st is not None:
                                if not rid or not expected_run_id or expected_run_id != rid:
                                    raise OSError(
                                        "retry run-id does not match current run history; rerun from Step 4"
                                    )
                            else:
                                if expected_run_id:
                                    raise OSError(
                                        "retry expected run-id does not exist in state directory"
                                    )
                                if tf_st is None:
                                    planned_writes.append((tf, [b"0 0 0 0 0\n"]))
                                planned_writes.append((rf, [(secrets.token_hex(16) + "\n").encode("utf-8")]))
                    else:
                        planned_writes.append((tf, [b"0 0 0 0 0\n"]))
                        planned_writes.append((rf, [(secrets.token_hex(16) + "\n").encode("utf-8")]))

                    def _fsync_dir(dir_path):
                        d_fd = os.open(dir_path, os.O_RDONLY)
                        try:
                            os.fsync(d_fd)
                        finally:
                            os.close(d_fd)

                    # Stage every new file, fsync it, snapshot every existing target,
                    # and record an in-progress journal marker before replacing so an
                    # exception rolls back cleanly and a hard termination mid-commit
                    # refuses subsequent retries until a fresh initial seal commits.
                    staged = []
                    backups = []
                    published = []
                    claimed_snaps = []
                    journal_written = False
                    try:
                        # Atomically claim the Codex snapshot generation with ONE single same-dir
                        # rename of the primary stdout snapshot BEFORE publishing state: eliminates
                        # any two-rename split window, proves git_dir is writable before commit,
                        # and removes the original generation name so failed post-commit unlink
                        # cannot allow replay. On rollback, the single rename is reversed cleanly.
                        if codex_snap_pair is not None:
                            orig_src, orig_err = codex_snap_pair
                            claim_tok = secrets.token_hex(8)
                            claimed_src = orig_src.with_name(f".{orig_src.name}.claimed-{claim_tok}")
                            orig_st = os.lstat(orig_src)
                            orig_ident = (orig_st.st_dev, orig_st.st_ino)
                            claimed_snaps.append((orig_src, claimed_src, orig_ident))
                            os.rename(orig_src, claimed_src)
                            _fsync_dir(pathlib.Path(git_dir))

                        for target_path, content_chunks in planned_writes:
                            tmp_path = state / (f".{target_path.name}.tmp-" + secrets.token_hex(8))
                            t_fd = os.open(tmp_path, os.O_WRONLY | os.O_CREAT | os.O_EXCL | getattr(os, "O_NOFOLLOW", 0), 0o600)
                            try:
                                os.fchmod(t_fd, 0o600)
                                with os.fdopen(t_fd, "wb") as tfh:
                                    for c in content_chunks:
                                        tfh.write(c)
                                    tfh.flush()
                                    os.fsync(tfh.fileno())
                            except BaseException:
                                tmp_path.unlink(missing_ok=True)
                                raise
                            staged.append((target_path, tmp_path))
                            if _lstat_or_none(target_path) is not None:
                                b_fd = os.open(target_path, os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0))
                                bak_path = state / (f".{target_path.name}.bak-" + secrets.token_hex(8))
                                bak_fd = os.open(bak_path, os.O_WRONLY | os.O_CREAT | os.O_EXCL | getattr(os, "O_NOFOLLOW", 0), 0o600)
                                try:
                                    os.fchmod(bak_fd, 0o600)
                                    with os.fdopen(b_fd, "rb") as bfh, os.fdopen(bak_fd, "wb") as bakfh:
                                        while True:
                                            b_chunk = bfh.read(65536)
                                            if not b_chunk:
                                                break
                                            bakfh.write(b_chunk)
                                        bakfh.flush()
                                        os.fsync(bakfh.fileno())
                                except BaseException:
                                    bak_path.unlink(missing_ok=True)
                                    raise
                                backups.append((target_path, bak_path))
                            else:
                                backups.append((target_path, None))

                        j_tmp = state / (".seal-in-progress.tmp-" + secrets.token_hex(8))
                        j_fd = os.open(j_tmp, os.O_WRONLY | os.O_CREAT | os.O_EXCL | getattr(os, "O_NOFOLLOW", 0), 0o600)
                        try:
                            os.fchmod(j_fd, 0o600)
                            with os.fdopen(j_fd, "wb") as jfh:
                                jfh.write(f"seal_mode={seal_mode}\n".encode("utf-8"))
                                jfh.flush()
                                os.fsync(jfh.fileno())
                        except BaseException:
                            j_tmp.unlink(missing_ok=True)
                            raise
                        os.replace(j_tmp, journal)
                        _fsync_dir(state)
                        journal_written = True

                        backup_map = dict(backups)
                        for target_path, tmp_path in staged:
                            published.append((target_path, backup_map[target_path]))
                            os.replace(tmp_path, target_path)
                        _fsync_dir(state)
                    except BaseException as seal_exc:
                        retained_backups = set()
                        restore_errors = []
                        for target_path, bak_path in reversed(published):
                            try:
                                if bak_path is not None and _lstat_or_none(bak_path) is not None:
                                    os.replace(bak_path, target_path)
                                else:
                                    target_path.unlink(missing_ok=True)
                            except OSError as restore_exc:
                                try:
                                    bak_present = bak_path is not None and _lstat_or_none(bak_path) is not None
                                except OSError:
                                    bak_present = True
                                if bak_path is not None and bak_present:
                                    retained_backups.add(bak_path)
                                    restore_errors.append(f"{target_path.name} (backup retained at {bak_path}): {restore_exc}")
                                else:
                                    restore_errors.append(f"{target_path.name}: {restore_exc}")
                        for _, tmp_path in staged:
                            try:
                                tmp_path.unlink(missing_ok=True)
                            except OSError as tmp_exc:
                                restore_errors.append(f"{tmp_path.name}: {tmp_exc}")
                        for _, bak_path in backups:
                            if bak_path is not None and bak_path not in retained_backups:
                                try:
                                    bak_path.unlink(missing_ok=True)
                                except OSError as bak_exc:
                                    restore_errors.append(f"{bak_path.name}: {bak_exc}")
                        for orig_p, claimed_p, expected_ident in reversed(claimed_snaps):
                            try:
                                claimed_st = _lstat_or_none(claimed_p)
                                if claimed_st is not None and (claimed_st.st_dev, claimed_st.st_ino) == expected_ident:
                                    os.rename(claimed_p, orig_p)
                            except OSError as snap_restore_exc:
                                restore_errors.append(f"{orig_p.name}: {snap_restore_exc}")
                        if claimed_snaps:
                            try:
                                _fsync_dir(pathlib.Path(git_dir))
                            except OSError as snap_sync_exc:
                                restore_errors.append(f"git_dir fsync: {snap_sync_exc}")
                        rollback_synced = False
                        try:
                            _fsync_dir(state)
                            rollback_synced = True
                        except OSError as sync_exc:
                            restore_errors.append(f"state-dir fsync: {sync_exc}")
                        if restore_errors:
                            rollback_warning = "rollback incomplete for " + ", ".join(restore_errors)
                            raise OSError(f"{seal_exc}; {rollback_warning}") from seal_exc
                        # Preserve any pre-existing interrupted marker, any non-OSError
                        # interruption (e.g. KeyboardInterrupt), or any unsynced rollback so
                        # protection around a possibly mixed generation is never cleared.
                        if (
                            journal_written
                            and not had_prior_journal
                            and rollback_synced
                            and isinstance(seal_exc, OSError)
                        ):
                            try:
                                journal.unlink(missing_ok=True)
                                _fsync_dir(state)
                            except OSError:
                                pass
                        raise

                    # Commit boundary: all mandatory state files (latest-exec.jsonl, review-tally, run-id)
                    # are now published and synced. Clear the journal marker, consume the Codex snapshot
                    # pair BEFORE releasing locks, and emit any post-commit cleanup warnings on a
                    # dedicated warning channel that payload notices cannot mask.
                    sealed_sha256 = seal_hasher.hexdigest()
                    try:
                        journal.unlink(missing_ok=True)
                        _fsync_dir(state)
                    except OSError as exc:
                        cleanup_warnings.append(f"post-commit cleanup warning (.seal-in-progress): {exc}")
                    for _, bak_path in backups:
                        if bak_path is not None:
                            try:
                                bak_path.unlink(missing_ok=True)
                            except OSError as exc:
                                cleanup_warnings.append(f"post-commit cleanup warning ({bak_path.name}): {exc}")

                    if seal_mode == "initial":
                        for stale in ("review-before.json", "review-tree.json", "write-receipt.out"):
                            try:
                                (state / stale).unlink(missing_ok=True)
                            except OSError as exc:
                                cleanup_warnings.append(f"post-commit cleanup warning ({stale}): {exc}")

                    if claimed_snaps:
                        for _orig_p, claimed_p, _expected_ident in claimed_snaps:
                            try:
                                claimed_p.unlink(missing_ok=True)
                            except OSError as exc:
                                cleanup_warnings.append(f"post-commit cleanup warning ({claimed_p.name}): {exc}")
                        if codex_snap_pair is not None:
                            _orig_src, orig_err = codex_snap_pair
                            try:
                                orig_err.unlink(missing_ok=True)
                            except OSError as exc:
                                cleanup_warnings.append(f"post-commit cleanup warning ({orig_err.name}): {exc}")
                        try:
                            _fsync_dir(pathlib.Path(git_dir))
                        except OSError as exc:
                            cleanup_warnings.append(f"post-commit cleanup warning (git_dir fsync): {exc}")
                finally:
                    try:
                        fcntl.flock(lock_fd, fcntl.LOCK_UN)
                    except OSError:
                        pass
                    try:
                        os.close(lock_fd)
                    except OSError:
                        pass
            finally:
                if snap_lock_fd is not None:
                    try:
                        fcntl.flock(snap_lock_fd, fcntl.LOCK_UN)
                    except OSError:
                        pass
                    try:
                        os.close(snap_lock_fd)
                    except OSError:
                        pass
        except (OSError, subprocess.SubprocessError) as exc:
            signals.add("seal-failed")
            note(f"could not seal verified stream: {exc}")

print("SIGNALS=" + ",".join(sorted(signals)))
print("DETAIL=" + detail)
print("ROLLBACK_WARNING=" + rollback_warning)
print("CLEANUP_WARNING=" + "; ".join(" ".join(str(w).split()) for w in cleanup_warnings))
print("TOOL_ERRORS=%d" % tool_errors)
print("TOOL_ATTEMPTS=%d" % tool_attempts)
print("EVENTS=%d" % parsed)
print("RECOGNIZED=%d" % recognized)
print("UNPARSED=%d" % unparsed)
print("SEALED_SHA256=" + sealed_sha256)
PYEOF
)
    PY_STATUS=$?

    TOOL_ERRORS=0   # reset per parse; the global default above covers the
                    # paths that never reach the parser at all.
    TOOL_ATTEMPTS=0 # same reasoning, same reset
    SEALED_SHA256=""
    if [[ "$PY_STATUS" -ne 0 || -z "$PY_OUT" ]]; then
        # python3 is a hard dependency of the repo (3.11+), so this is a real
        # anomaly rather than a portability case. Report it as a signal instead
        # of silently passing: an unreadable stream is not a clean run.
        add_signal "output-unreadable"
        [[ -z "$DETAIL" ]] && DETAIL="could not parse $OUTPUT_FILE as a JSONL stream"
    else
        # Parsed BY NAME, not by position. The previous form read line 1, 2
        # and 3, so adding a field below would have silently left TOOL_ERRORS
        # at its 0 default while looking exactly the same - the same class of
        # confident-wrong zero this issue is about.
        py_field() { printf '%s\n' "$PY_OUT" | sed -n "s/^$1=//p" | head -n 1; }
        PY_SIGNALS="$(py_field SIGNALS)"
        PY_DETAIL="$(py_field DETAIL)"
        PY_ROLLBACK_WARNING="$(py_field ROLLBACK_WARNING)"
        PY_CLEANUP_WARNING="$(py_field CLEANUP_WARNING)"
        PY_TOOL_ERRORS="$(py_field TOOL_ERRORS)"
        PY_TOOL_ATTEMPTS="$(py_field TOOL_ATTEMPTS)"
        PY_EVENTS="$(py_field EVENTS)"
        PY_RECOGNIZED="$(py_field RECOGNIZED)"
        [[ "$PY_TOOL_ERRORS" =~ ^[0-9]+$ ]] && TOOL_ERRORS="$PY_TOOL_ERRORS"
        [[ "$PY_TOOL_ATTEMPTS" =~ ^[0-9]+$ ]] && TOOL_ATTEMPTS="$PY_TOOL_ATTEMPTS"
        [[ "$PY_EVENTS" =~ ^[0-9]+$ ]] && EVENTS="$PY_EVENTS"
        [[ "$PY_RECOGNIZED" =~ ^[0-9]+$ ]] && RECOGNIZED="$PY_RECOGNIZED"
        PY_UNPARSED="$(py_field UNPARSED)"
        [[ "$PY_UNPARSED" =~ ^[0-9]+$ ]] && UNPARSED="$PY_UNPARSED"
        SEALED_SHA256="$(py_field SEALED_SHA256)"
        if [[ -n "$PY_SIGNALS" ]]; then
            IFS=',' read -r -a found <<< "$PY_SIGNALS"
            for signal in "${found[@]}"; do
                [[ -n "$signal" ]] && add_signal "$signal"
            done
        fi
        [[ -z "$DETAIL" && -n "$PY_DETAIL" ]] && DETAIL="$PY_DETAIL"
        if [[ -n "$PY_ROLLBACK_WARNING" ]]; then
            echo "delegated-run-check: WARNING - $PY_ROLLBACK_WARNING" >&2
        fi
        if [[ -n "$PY_CLEANUP_WARNING" ]]; then
            echo "delegated-run-check: WARNING - $PY_CLEANUP_WARNING" >&2
        fi
    fi
fi

# Inspect declared --stderr independently when stdout was missing or empty (#2138 Pass 7)
# so stderr-only endpoint failures and missing declared stderr paths remain visible.
if [[ "$HAS_STDERR" -eq 1 && "$STDOUT_UNAVAILABLE" -eq 1 ]]; then
    STDERR_OUT=$(python3 -I - "$STDERR_FILE" "$SEAL_STATE" "$OUTPUT_FILE" "$LANE" "$ISSUE_NUM" "$WORKTREE_DIR" <<'PYERR' 2>/dev/null
import codecs
import hashlib
import os
import pathlib
import re
import stat
import subprocess
import sys

if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8", errors="backslashreplace")
stderr_path = pathlib.Path(sys.argv[1])
seal_mode = sys.argv[2]
stdout_arg = sys.argv[3]
lane_name = sys.argv[4]
issue_num = sys.argv[5]
wt_arg = sys.argv[6]
signals = set()
detail = ""

def note(msg):
    global detail
    if not detail and msg:
        clean = " ".join(str(msg).split())
        detail = clean[:200] + ("..." if len(clean) > 200 else "")

_GIT_ROUTING_VARS = frozenset({
    "GIT_DIR",
    "GIT_WORK_TREE",
    "GIT_COMMON_DIR",
    "GIT_INDEX_FILE",
    "GIT_OBJECT_DIRECTORY",
    "GIT_ALTERNATE_OBJECT_DIRECTORIES",
    "GIT_SUPER_PREFIX",
})
_CODEX_SNAP_PREFIXES = ("delegated-step4-exec", "delegated-retry-exec", ".delegated-step4-exec", ".delegated-retry-exec")
_CODEX_SNAP_RE = re.compile(r"^delegated-(step4|retry)-exec-([0-9a-f]{16,32})\.jsonl$")
_CODEX_SNAP_ERR_RE = re.compile(r"^delegated-(step4|retry)-exec-([0-9a-f]{16,32})\.jsonl\.stderr$")
_MANAGED_STATE_DIR_RE = re.compile(r"^(?:codex|qwen|gemma)-issue-[0-9]+-[0-9a-f]{16}$")


def _is_managed_state_path(p):
    parent = p.parent
    return (
        parent.parent.name.casefold() == "cpp-delegated-auto"
        and bool(_MANAGED_STATE_DIR_RE.fullmatch(parent.name.casefold()))
    )


def _classify_codex_snap(name, *, expect_stderr):
    folded = name.casefold()
    if not folded.startswith(_CODEX_SNAP_PREFIXES):
        return None
    if folded.startswith(".") or ".claimed-" in folded:
        raise OSError(f"internal claimed codex snapshot {name} cannot be sealed")
    if expect_stderr:
        m = _CODEX_SNAP_ERR_RE.match(name)
        if not m:
            if _CODEX_SNAP_RE.match(name):
                raise OSError(f"codex stdout snapshot {name} cannot be supplied as --stderr")
            raise OSError(f"codex stderr snapshot {name} has an invalid execution generation suffix")
        return m.group(1), m.group(2)
    m = _CODEX_SNAP_RE.match(name)
    if not m:
        if _CODEX_SNAP_ERR_RE.match(name):
            raise OSError(f"codex stderr snapshot {name} cannot be supplied as stdout")
        raise OSError(f"codex capture snapshot {name} lacks a valid execution generation suffix")
    return m.group(1), m.group(2)


pair_refused = False
if seal_mode:
    try:
        home = os.environ.get("HOME", "")
        if not home:
            raise OSError("HOME is unset")
        git_base = ["git", "-C", wt_arg] if wt_arg else ["git"]
        git_env = {k: v for k, v in os.environ.items() if k not in _GIT_ROUTING_VARS}
        wt = os.path.realpath(
            os.fsdecode(subprocess.check_output([*git_base, "rev-parse", "--show-toplevel"], env=git_env).removesuffix(b"\n"))
        )
        if wt_arg and os.path.realpath(wt_arg) != wt:
            raise OSError(f"--worktree {wt_arg!r} is not the root of checkout {wt!r}")
        git_dir = os.path.realpath(
            os.fsdecode(subprocess.check_output([*git_base, "rev-parse", "--absolute-git-dir"], env=git_env).removesuffix(b"\n"))
        )
        key = hashlib.sha256(
            os.fsencode(git_dir) + b"\0" + os.fsencode(os.environ.get("CLAUDE_CODE_SESSION_ID", ""))
        ).hexdigest()[:16]
        root = pathlib.Path(home) / ".cache" / "cpp-delegated-auto"
        state = root / f"{lane_name}-issue-{issue_num}-{key}"
        src_resolved = pathlib.Path(stdout_arg).resolve()
        stderr_resolved = stderr_path.resolve()
        git_dir_path = pathlib.Path(git_dir)
        root_resolved = root.resolve()
        state_resolved = state.resolve()
        expected_phase = "step4" if seal_mode == "initial" else "retry"
        expected_stderr = src_resolved.with_name(src_resolved.name + ".stderr")
        driver_managed_src = False
        src_codex = _classify_codex_snap(src_resolved.name, expect_stderr=False)
        if src_codex is not None:
            driver_managed_src = True
            snap_phase, _snap_gen = src_codex
            if lane_name != "codex":
                raise OSError(f"codex capture snapshot {src_resolved.name} cannot be sealed under lane {lane_name}")
            if src_resolved.parent != git_dir_path:
                raise OSError("capture snapshot belongs to a different worktree")
            if snap_phase != expected_phase:
                raise OSError(f"capture snapshot {src_resolved.name} does not match --seal-state {seal_mode}")
        if src_resolved.parent.parent == root_resolved or _is_managed_state_path(src_resolved):
            driver_managed_src = True
            if src_resolved.parent != state_resolved:
                raise OSError("capture stream belongs to a different worktree or issue state directory")
        err_codex = _classify_codex_snap(stderr_resolved.name, expect_stderr=True)
        if driver_managed_src:
            if stderr_resolved != expected_stderr:
                raise OSError("declared stderr capture does not match the selected execution capture")
        else:
            if err_codex is not None:
                err_phase, _err_gen = err_codex
                if lane_name != "codex":
                    raise OSError(f"codex stderr snapshot {stderr_resolved.name} cannot be sealed under lane {lane_name}")
                if stderr_resolved.parent != git_dir_path:
                    raise OSError("declared stderr snapshot belongs to a different worktree")
                if err_phase != expected_phase:
                    raise OSError(f"declared stderr snapshot {stderr_resolved.name} does not match --seal-state {seal_mode}")
                if stderr_resolved != expected_stderr:
                    raise OSError("declared stderr snapshot does not match the selected stdout capture")
            if stderr_resolved.parent.parent == root_resolved or _is_managed_state_path(stderr_resolved):
                if stderr_resolved.parent != state_resolved:
                    raise OSError("declared stderr capture belongs to a different worktree or issue state directory")
                if stderr_resolved != expected_stderr:
                    raise OSError("declared stderr capture does not match the selected stdout capture")
    except (OSError, subprocess.SubprocessError) as exc:
        pair_refused = True
        signals.add("seal-failed")
        note(f"could not seal verified stream: {exc}")

if not pair_refused:
    try:
        s_fd = os.open(stderr_path, os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0) | getattr(os, "O_NONBLOCK", 0))
    except OSError as exc:
        signals.add("stderr-unreadable")
        note(f"declared stderr capture unreadable: {exc}")
    else:
        try:
            s_st = os.fstat(s_fd)
            if not stat.S_ISREG(s_st.st_mode) or (seal_mode and s_st.st_uid != os.getuid()):
                os.close(s_fd)
                signals.add("stderr-unreadable")
                note("declared stderr capture is not an owned regular file")
            else:
                def _scan_stderr_api_errors(handle):
                    decoder = codecs.getincrementaldecoder("utf-8")(errors="replace")
                    prefix = ""
                    at_start = True
                    discarding = False
                    banner = "[API Error"
                    max_keep = 320

                    def _finish_line():
                        nonlocal prefix, at_start, discarding
                        if not discarding and prefix.startswith(banner):
                            signals.add("api-error")
                            note(prefix.strip())
                        prefix = ""
                        at_start = True
                        discarding = False

                    def _feed_segment(seg):
                        nonlocal prefix, at_start, discarding
                        if discarding or not seg:
                            return
                        if at_start:
                            seg = seg.lstrip()
                            if not seg:
                                return
                            at_start = False
                        if len(prefix) < max_keep:
                            prefix += seg[: max_keep - len(prefix)]
                        if len(prefix) >= len(banner) and not prefix.startswith(banner):
                            discarding = True
                            prefix = ""
                        elif len(prefix) < len(banner) and not banner.startswith(prefix):
                            discarding = True
                            prefix = ""

                    def _feed_text(text):
                        pos = 0
                        n = len(text)
                        while pos < n:
                            idx_n = text.find("\n", pos)
                            idx_r = text.find("\r", pos)
                            if idx_n == -1 and idx_r == -1:
                                _feed_segment(text[pos:])
                                break
                            if idx_n == -1:
                                cut = idx_r
                            elif idx_r == -1:
                                cut = idx_n
                            else:
                                cut = idx_n if idx_n < idx_r else idx_r
                            _feed_segment(text[pos:cut])
                            _finish_line()
                            pos = cut + 1

                    while True:
                        chunk = handle.read(65536)
                        if not chunk:
                            break
                        _feed_text(decoder.decode(chunk, False))
                    _feed_text(decoder.decode(b"", True))
                    _finish_line()

                with os.fdopen(s_fd, "rb") as sfh:
                    _scan_stderr_api_errors(sfh)
        except OSError as exc:
            try:
                os.close(s_fd)
            except OSError:
                pass
            signals.add("stderr-unreadable")
            note(f"declared stderr capture unreadable: {exc}")

print("SIGNALS=" + ",".join(sorted(signals)))
print("DETAIL=" + detail)
PYERR
)
    STDERR_PY_RC=$?
    if [[ "$STDERR_PY_RC" -ne 0 || -z "$STDERR_OUT" ]]; then
        add_signal "stderr-unreadable"
    else
        stderr_field() { printf '%s\n' "$STDERR_OUT" | sed -n "s/^$1=//p" | head -n 1; }
        STDERR_SIGNALS="$(stderr_field SIGNALS)"
        STDERR_DETAIL="$(stderr_field DETAIL)"
        if [[ -n "$STDERR_SIGNALS" ]]; then
            IFS=',' read -r -a s_found <<< "$STDERR_SIGNALS"
            for signal in "${s_found[@]}"; do
                [[ -n "$signal" ]] && add_signal "$signal"
            done
        fi
        if [[ -n "$STDERR_DETAIL" ]]; then
            DETAIL="$STDERR_DETAIL"
        fi
    fi
fi

# --- Verdict ----------------------------------------------------------------
# `no-turns`, `no-tool-use` and `no-terminal-event` describe a run that did
# nothing, or did not finish. On an `auto` lane either IS the failure; on an
# `exec` lane a tool-free answer can be the whole point and a killed stream
# still leaves a usable partial answer, so all three are reported and not
# counted unless --expect-tools. Everything else fails on any lane.
STATUS="success"
for signal in ${SIGNALS+"${SIGNALS[@]}"}; do
    case "$signal" in
        no-turns|no-tool-use|no-terminal-event)
            [[ "$EXPECT_TOOLS" -eq 1 ]] && STATUS="failure"
            ;;
        error-item)
            # INFORMATIONAL, never fatal on its own, and not counted by
            # --expect-tools either. codex emits an error ITEM for
            # ConfigWarning, DeprecationNotice and ModelRerouted, all of which
            # continue the run (CodexStatus::Running). A deprecation notice in
            # a run that did its work is not a failed run.
            #
            # The #892 failure is the CONJUNCTION - an error item AND nothing
            # ever ran - and that raises `error-payload` separately, which
            # falls through to the catch-all below. Keeping the two signals
            # apart is what lets the operator see the harness's own message on
            # a run that succeeded.
            ;;
        *)
            STATUS="failure"
            ;;
    esac
done

if [[ "$HAS_SEAL_STATE" -eq 1 && "$STATUS" == "success" ]] && ! [[ "${SEALED_SHA256:-}" =~ ^[0-9a-f]{64}$ ]]; then
    add_signal "seal-failed"
    [[ -z "$DETAIL" ]] && DETAIL="sealing requested (--seal-state $SEAL_STATE) without sealed digest"
    STATUS="failure"
fi

if [[ "$QUIET" -eq 0 ]]; then
    if [[ "$STATUS" == "failure" ]]; then
        echo "delegated-run-check: the $LANE run FAILED - do not proceed as though it produced work."
        [[ -n "$DETAIL" ]] && echo "  detail: $DETAIL"
        echo "  output: $OUTPUT_FILE"
    else
        # This sentence is the fix for #836. "looks clean" was read as "the
        # work happened"; it only ever meant "no harness-level failure".
        echo "delegated-run-check: the $LANE run had no harness-level failure (exit $EXIT_CODE, payload checked)."
        if [[ "$TOOL_ERRORS" -gt 0 ]]; then
            echo "  NOTE: $TOOL_ERRORS tool call(s) reported an error state - denied by a fence, or failed on their own."
            echo "  That is not a failed run, and this check cannot tell you whether the requested work happened."
        else
            echo "  This does not establish that the requested work happened - no tool call reported an error, which is a different claim."
        fi
        if [[ "$UNPARSED" -gt 0 ]]; then
            # Qualified, never silent (counter-model review, #1265): the verdict
            # above was computed over the lines that parsed, not all of them.
            echo "  NOTE: $UNPARSED line(s) were not JSON and were not examined - this verdict covers the $EVENTS that were."
        fi
    fi
fi

echo "DELEGATED_RUN_LANE: $LANE"
echo "DELEGATED_RUN_FILE: $OUTPUT_FILE"
echo "DELEGATED_RUN_EXIT: $EXIT_CODE"
for signal in ${SIGNALS+"${SIGNALS[@]}"}; do
    echo "DELEGATED_RUN_SIGNAL: $signal"
done
[[ -n "$DETAIL" ]] && echo "DELEGATED_RUN_DETAIL: $DETAIL"
echo "DELEGATED_RUN_EVENTS: $EVENTS"
echo "DELEGATED_RUN_RECOGNIZED: $RECOGNIZED"
echo "DELEGATED_RUN_UNPARSED: $UNPARSED"
echo "DELEGATED_RUN_TOOL_ERRORS: $TOOL_ERRORS"
echo "DELEGATED_RUN_TOOL_ATTEMPTS: $TOOL_ATTEMPTS"
[[ -n "${SEALED_SHA256:-}" ]] && echo "DELEGATED_RUN_SEALED_SHA256: $SEALED_SHA256"
echo "DELEGATED_RUN_STATUS: $STATUS"

[[ "$STATUS" == "success" ]] && exit 0
exit 1
