#!/usr/bin/env bash
# flow-helpers-install.sh - Install the flow helper family into ~/.claude/scripts/
# (issue #590).
#
# Problem:
#   Flow commands call ~14 helpers at the stable ~/.claude/scripts/ paths the
#   #581 allowlist matches. This installer puts them there from the CPP checkout.
#   During the #662/#663 migration it also accepts a legacy plugin-cache source,
#   so hosts can keep working until they uninstall the retired flow cache.
#
# Source selection (first match wins):
#   1. A CPP checkout (this script's own dir is <checkout>/scripts) -> SYMLINK,
#      so the helpers follow `git pull` exactly as /cpp:init Tier 2 does today.
#   2. A legacy plugin cache (this script's own dir is <cache>/scripts, no
#      CLAUDE.md one level up) -> COPY. A symlink into a retired cache would
#      dangle when the family is uninstalled; --check detects stale copies.
#
# Usage:
#   flow-helpers-install.sh            # install/refresh, idempotent
#   flow-helpers-install.sh --check    # read-only: report ok/missing/stale, exit 1 if any
#   flow-helpers-install.sh --force    # overwrite even when content already matches
#
# Output ends with a machine-readable verdict line:
#   FLOW_HELPERS: ok | installed | unverifiable | unverifiable-source
#                 | tampered | missing | stale | error
#
#   `unverifiable` (issue #927) is NOT a lesser `ok`. It means the helpers are
#   installed and NO SOURCE OF TRUTH was reachable, so this run could not tell
#   "current" from "a version behind". `ok` asserts a comparison happened;
#   `unverifiable` asserts one did not. They were the same word until #927, and
#   the honest sentence ("cannot compare") was printed to a human while the
#   machine-readable verdict said success.
#
#   EXIT STAYS 0 for `unverifiable`, deliberately. This verdict is consumed by a
#   READER deciding whether to repair, not by a gate letting work through - the
#   opposite of shellcheck-gate, whose exit 2 on an absent tool is correct
#   because `make verify` consumes it. A container that genuinely cannot reach a
#   checkout is not a failure, and making it one would fail every container
#   repair.
#
#   REVERSAL TRIGGER (issue #936, pre-committed rather than left to judgement):
#   exit 0 holds only while `unverifiable` is a CONTAINER condition. If it is
#   ever observed on a HOST - where a checkout IS reachable and something else
#   went wrong - exit 0 is hiding a real failure and this becomes non-zero.
#
# Env (test hooks - unset in normal use):
#   FLOW_HELPERS_HOME      override $HOME (install target root)
#   FLOW_HELPERS_SOURCE    override the source dir (skips detection)

set -uo pipefail

# The exit status, on stderr, as the last thing written (issue #1031).
# `helper | tail -3; echo $?` reports TAIL's status, not this script's, and
# `pipefail` is not set in the calling lane. Printing it makes it survive the
# pipe. STDERR and not stdout: stdout is this helper's machine-readable
# contract and is captured with $(...) by sibling helpers, so metadata there
# corrupts them - and stderr bypasses the pipe entirely rather than merely
# landing at the end of it. See docs/agents/evidence-deleting-idioms.md.
trap 'printf "FLOW_HELPERS_EXIT=%d\n" "$?" >&2' EXIT

# PROVENANCE, on EVERY verdict (issue #927). An `ok` from a 22-entry allowlist
# and an `ok` from a 24-entry one were the same line, so a verdict could not be
# read against what produced it - the denominator convention (#952) applied to
# this script's own output.
#
# Defined HERE, above every exit, because the first cut defined it below the
# missing-source error path: that verdict fired before the function existed, so
# "provenance on every verdict" was true of the paths I was looking at and false
# of the ones I was not. Codex found it.
#
# EXAMINED is the denominator that matters. FLOW_HELPERS_ALLOWLIST says how many
# names this installer KNOWS; it does not say how many it actually compared. A
# source directory containing none of them skipped all 24 and still reported
# `ok` - scanned nothing, reported clean, inside the change that documents `ok`
# as meaning a comparison happened.
EXAMINED=0
REASON="-"
emit_provenance() {
    echo "FLOW_HELPERS_INSTALLER: ${BASH_SOURCE[0]}"
    echo "FLOW_HELPERS_ALLOWLIST: ${#HELPERS[@]}"
    echo "FLOW_HELPERS_EXAMINED: $EXAMINED"
    echo "FLOW_HELPERS_SOURCE_KIND: ${SOURCE_KIND:-unknown}"
    echo "FLOW_HELPERS_SOURCE_DIR: ${SOURCE_DIR:-unknown}"
    echo "FLOW_HELPERS_MANIFEST: ${MANIFEST_STATE:-unchecked}"
    echo "FLOW_HELPERS_REASON: $REASON"
}

SELF_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
HOME_DIR="${FLOW_HELPERS_HOME:-$HOME}"
TARGET_DIR="$HOME_DIR/.claude/scripts"

# The load-bearing family. flow-start-resolve.sh resolves its live-driver
# sibling via $SELF_DIR, so the guard must travel with it. The advisory guards
# fail open when absent, but a legacy-cache user should keep the zero-prompt lane
# whole, not degraded.
#
# Despite the script's name this is NOT a flow-only list - it already carries
# gh-pr-merge.sh, worktree-remove.sh, friction-log.sh, check-ignored-additions.sh
# and this installer itself. The membership rule is simpler than the name
# suggests: THIS IS THE STABLE-PATH INSTALL SET. Anything that
# templates/claude-settings-permissions.json pre-approves at
# `Bash(~/.claude/scripts/<name>:*)` belongs here, whatever family it comes from,
# because that rule matches a command PREFIX - so a helper the rule blesses but
# nothing installs leaves the rule matching a path that does not exist (issue
# #677: cpp-commands-link.sh and install-drift.sh were both missing, so on any
# host provisioned WITHOUT interactive /cpp:init the rule was inert and
# /cpp:update Step 5c fell back to the checkout copy - which the rule does not
# match - and prompted, the exact friction the stable path removes). Do not
# re-litigate a non-flow addition on naming grounds; the template is the
# membership test, and tests/test_permissions_template_link_parity.py enforces it.
HELPERS=(
    flow-preflight.sh
    flow-preflight.py
    project-next.py
    flow-start-resolve.sh
    flow-live-driver-guard.sh
    flow-stale-check.sh
    flow-plan-record.py
    flow-worktree-guard.sh
    flow-worktree-claim.sh
    flow-wave-registry.sh
    flow-wave-mailbox.sh
    flow-wave-lexicon.sh
    flow-wave-plan.py
    flow-wave-completion.py
    speckit-context.py
    # The only supported route from a plan to issues (#1618). It resolves
    # speckit-context.py beside itself, so the pair must install together, and
    # /project:init and /spec:adopt print this stable path. Installed but
    # deliberately NOT in the permissions template: it creates GitHub issues.
    speckit-tasks-to-issues.sh
    flow-driver-capability.sh
    flow-vantage.sh
    flow-finish-gate.sh
    # flow-finish-gate.sh SOURCES this and refuses to run without it (#1061).
    # Installing the gate alone would put a script at the stable path that exits 2
    # on every invocation - which is what it did before this line existed.
    gate-lib.sh
    # flow-finish-gate.sh SOURCES this too and refuses to run without it (#2048):
    # the gate's private scratch root, free-space floor and stale sweep.
    gate-tmp.sh
    # flow-finish-gate.sh and gh-pr-merge.sh source this rollout signal (kyle#2130);
    # without it both stay on the pre-coordination path.
    coordination-admission.sh
    flow-ci-status.sh
    flow-pr-watch.sh
    gh-pr-merge.sh
    # gh-pr-merge.sh execs this from its own directory under coordination
    # admission; without it every admitted merge exits 75 (#2021).
    gh-pr-merge-coordination.py
    worktree-remove.sh
    flow-worktree-sweep.sh
    friction-log.sh
    check-ignored-additions.sh
    delegated-run-check.sh
    codex-auto-run.sh
    codex-child-env.sh
    lane-serveability-check.sh
    nit-store-resolve.sh
    # /codex:code_review and /flow:auto Step 5 run the review through it (#1847).
    codex-review-run.sh
    # Read-only /claude:ask and /claude:code_review runner for non-Claude harnesses (#2061).
    claude-run.py
    # Required for prompt kinds and receipt-bound review; ship the pair (#1864).
    counter-model-receipt.py
    # The receipt writer loads its sealed data from the same directory (#2028).
    counter-model-codex-projection.json
    # Antigravity runner for /agy:{ask,code_review,exec,status} (#2023, #2064).
    agy-run.py
    # Local Qwen runner for /qwen:{ask,code_review,exec,status} (#2062, #2079).
    qwen-run.py
    cpp-commands-link.sh
    install-drift.sh
    stash-worktree-guard.sh
    flow-helpers-install.sh
)

# Complete paired lib/counter_model/ module set required whenever
# counter-model-receipt.py is installed from a non-checkout bundle (#1929).
COUNTER_MODEL_LIB_FILES=(
    __init__.py
    adapter.py
    agy.py
    claude.py
    codex.py
)

# Shared source fingerprint (#2227) both read-only runners import: the module and
# its one-row digest manifest are required whenever claude-run.py or agy-run.py
# is installed, and are verified like the runner's own paired module.
SOURCE_FINGERPRINT_LIB="source_fingerprint.py"
SOURCE_FINGERPRINT_MANIFEST="source_fingerprint.MANIFEST.sha256"
SOURCE_FINGERPRINT_FILES=("$SOURCE_FINGERPRINT_LIB" "$SOURCE_FINGERPRINT_MANIFEST")

_needs_source_fingerprint() {
    [[ -f "$SOURCE_DIR/claude-run.py" || -f "$SOURCE_DIR/agy-run.py" ]]
}

# The loaders' exact manifest grammar (scripts/claude-run.py, scripts/agy-run.py):
# lines split at LF only, an EMPTY line or one starting '#' is skipped, and exactly
# one row remains, the digest, TWO spaces, the file name; any other byte (a CR
# included) makes the row malformed. The installer applies the same rule, so a bundle it
# accepts is one the loaders load (Codex #2227 single-PR pass 1).
SOURCE_FINGERPRINT_ROW_RE='^([0-9a-f]{64})  source_fingerprint\.py$'

# Print the recorded digest of lib/source_fingerprint.py from MANIFEST, or a
# reason on stderr and return 1 when the manifest breaks the loaders' grammar.
# Status 0 when FILE holds a NUL byte (which bash `read` drops and the loaders
# keep), 1 when it holds none, 2 when the check itself could not run: a missing
# `tr` or `cmp` is "could not ask", never "holds a NUL" (native #2227 review).
_has_nul() {
    local rc=0
    command -v tr >/dev/null 2>&1 && command -v cmp >/dev/null 2>&1 || return 2
    tr -d '\000' < "$1" | cmp -s - "$1" || rc=$?
    case "$rc" in
        0) return 1 ;;
        1) return 0 ;;
        *) return 2 ;;
    esac
}

_source_fingerprint_recorded() {
    local manifest="$1" line rows=0 recorded="" nul=0
    _has_nul "$manifest" || nul=$?
    if [[ "$nul" -eq 2 ]]; then
        echo "could not check lib/$SOURCE_FINGERPRINT_MANIFEST for NUL bytes (tr or cmp failed)" >&2
        return 6
    fi
    if [[ "$nul" -eq 0 ]]; then
        echo "lib/$SOURCE_FINGERPRINT_MANIFEST holds a NUL byte" >&2
        return 1
    fi
    while IFS= read -r line || [[ -n "$line" ]]; do
        [[ -z "$line" || "$line" == '#'* ]] && continue
        rows=$((rows + 1))
        if [[ "$line" =~ $SOURCE_FINGERPRINT_ROW_RE ]]; then
            recorded="${BASH_REMATCH[1]}"
        else
            recorded=""
            echo "row is not '<sha256>  source_fingerprint.py': $line" >&2
        fi
    done < "$manifest"
    if [[ "$rows" -ne 1 || -z "$recorded" ]]; then
        echo "lib/$SOURCE_FINGERPRINT_MANIFEST must hold exactly one source_fingerprint.py row (found $rows)" >&2
        return 1
    fi
    printf '%s\n' "$recorded"
}

# Verify the pair under LIB_DIR as the loaders will: both regular files (not
# symlinks), the manifest in the loaders' grammar, and the module's digest equal
# to its one row. Prints the reason and returns 1 on a failure, or 6 when the
# check itself could not run (no digest, no tr/cmp): "could not ask" is
# unverifiable, never tampered (the contract above).
_source_fingerprint_pair_error() {
    local lib_dir="$1" recorded actual rc=0
    local module="$lib_dir/$SOURCE_FINGERPRINT_LIB" manifest="$lib_dir/$SOURCE_FINGERPRINT_MANIFEST"
    if [[ -L "$lib_dir" || -L "$module" || ! -f "$module" ]]; then
        echo "lib/$SOURCE_FINGERPRINT_LIB missing or symlinked"
        return 1
    fi
    if [[ -L "$manifest" || ! -f "$manifest" ]]; then
        echo "lib/$SOURCE_FINGERPRINT_MANIFEST missing or symlinked"
        return 1
    fi
    recorded="$(_source_fingerprint_recorded "$manifest" 2>&1)" || rc=$?
    if [[ "$rc" -ne 0 ]]; then
        echo "${recorded##*$'\n'}"
        [[ "$rc" -eq 6 ]] && return 6
        return 1
    fi
    if ! actual="$(_digest_of "$module")"; then
        echo "could not compute a digest for lib/$SOURCE_FINGERPRINT_LIB"
        return 6
    fi
    if [[ "$actual" != "$recorded" ]]; then
        echo "lib/$SOURCE_FINGERPRINT_LIB digest mismatch (recorded ${recorded:0:12}, found ${actual:0:12})"
        return 1
    fi
}

MODE="install"
FORCE=0
for arg in "$@"; do
    case "$arg" in
        --check) MODE="check" ;;
        --force) FORCE=1 ;;
        --help|-h)
            # 2,28p: the doc block ends at line 28 (the last `# Env:` entry).
            # It was 2,37p, which spilled `set -uo pipefail`, three variable
            # assignments and two stray comment lines into --help output (#686).
            # tests/test_flow_helpers_install.py pins the boundary so the range
            # cannot silently re-drift when the header grows.
            # DERIVED, not hardcoded (issue #927). The range was `2,28p` and
            # my own header growth pushed the Env block past line 28, so
            # --help stopped printing it - the exact re-drift the comment
            # above predicted and the test below pins. A literal number here
            # is a coverage list of one, and it goes stale on the next edit
            # of the thing it measures. Print from line 2 until the first
            # line that is not a comment instead: the header IS the block.
            awk 'NR>1 { if ($0 !~ /^#/) exit; sub(/^# ?/, ""); print }' "$0"
            exit 0
            ;;
        *)
            echo "flow-helpers-install: unknown argument: $arg" >&2
            exit 2
            ;;
    esac
done

# --- Source detection -------------------------------------------------------
# Self-source is the degenerate case: the copy at ~/.claude/scripts/ is itself
# one of the installed helpers, so running IT would diff every file against
# itself and always report "ok" - stale legacy-cache copies would be
# invisible, which is the one failure mode a copy-based install can hit. When
# self and target coincide, look for a real upstream first.
SOURCE_DIR="${FLOW_HELPERS_SOURCE:-$SELF_DIR}"
NO_UPSTREAM=0
if [[ -z "${FLOW_HELPERS_SOURCE:-}" && "$SOURCE_DIR" == "$TARGET_DIR" ]]; then
    upstream=""
    # A legacy plugin cache, while the #662/#663 migration is in progress.
    if [[ -n "${CLAUDE_PLUGIN_ROOT:-}" && -f "$CLAUDE_PLUGIN_ROOT/scripts/flow-start-resolve.sh" ]]; then
        upstream="$CLAUDE_PLUGIN_ROOT/scripts"
    else
        for dir in "$HOME_DIR/Projects/claude-power-pack" /opt/claude-power-pack "$HOME_DIR/.claude-power-pack"; do
            if [[ -f "$dir/CLAUDE.md" && -f "$dir/scripts/flow-start-resolve.sh" ]]; then
                upstream="$dir/scripts"
                break
            fi
        done
    fi
    if [[ -n "$upstream" ]]; then
        SOURCE_DIR="$upstream"
    else
        # Nothing to compare against: the helpers are installed and working,
        # there is just no source of truth reachable from here.
        NO_UPSTREAM=1
    fi
fi

SOURCE_KIND="plugin"
if [[ -f "$SOURCE_DIR/../CLAUDE.md" && -d "$SOURCE_DIR/../.claude/commands" ]]; then
    SOURCE_KIND="checkout"
fi

if [[ ! -d "$SOURCE_DIR" ]]; then
    echo "flow-helpers-install: source dir not found: $SOURCE_DIR" >&2
    REASON="source-dir-missing"
    emit_provenance
    echo "FLOW_HELPERS: error"
    exit 2
fi

if [[ "$NO_UPSTREAM" -eq 1 ]]; then
    echo "flow-helpers-install: helpers are installed at $TARGET_DIR, but no upstream"
    echo "source (plugin bundle or CPP checkout) is reachable from here - cannot compare."
    echo "flow-helpers-install: this run cannot tell a CURRENT install from a STALE"
    echo "one. Bring a CPP checkout within reach and re-run to get a real verdict."
    REASON="no-upstream"
    emit_provenance
    echo "FLOW_HELPERS: unverifiable"
    exit 0
fi

echo "flow-helpers-install: source $SOURCE_DIR ($SOURCE_KIND), target $TARGET_DIR"

# --- Source integrity (issue #1185) -----------------------------------------
#: NEGATIVE-CONTROL: controls/flow-helpers-install
# Everything above compares an INSTALLED COPY against its SOURCE. That is drift,
# and it is what those checks are for. It is silent about whether the SOURCE is
# the file we shipped - and on a Codex host, installed from a bundle with no
# checkout attached, there is nothing to look around at. Measured before this
# existed: a tampered worktree-remove.sh (canonical d57ee08d00f1) installed with
# `FLOW_HELPERS: installed`, the injected line reached ~/.claude/scripts, and a
# subsequent `--check` reported `FLOW_HELPERS: ok` - the existing check did not
# merely miss the tampering, it CERTIFIED the tampered install as healthy.
#
# WHAT THIS DOES NOT COVER, stated here and not only in the docs. The manifest
# TRAVELS INSIDE THE BUNDLE IT CERTIFIES. Anyone able to rewrite a bundled
# script can rewrite the manifest, so a match establishes only that these bytes
# are the bytes recorded WHEN THE BUNDLE WAS GENERATED. It detects accidental
# corruption, a partial edit that missed the manifest, and modification after
# generation. It does NOT detect a coherently regenerated bundle and says
# NOTHING ABOUT ARRIVAL: a bundle already tampered with before it reached this
# host carries a manifest that agrees with it perfectly. Covering arrival needs
# a signature checked against a key that is NOT in the bundle. That is a
# different problem and deliberately not this one.
#
# TWO VERDICTS, NEVER COLLAPSED INTO ONE WORD, distinct through to the exit
# code, because they are different facts and a reader acts differently on each:
#   tampered            (exit 5) the source DISAGREES with its manifest
#   unverifiable-source (exit 6) this run COULD NOT ASK the question
# Folding "cannot verify" into "verified" is the failure this whole issue is
# about, one level up; folding it into "tampered" would cry wolf on a host with
# no digest tool. Both refuse: nothing is installed either way.
MANIFEST_NAME="SHA256SUMS"
MANIFEST_PATH="$SOURCE_DIR/$MANIFEST_NAME"
MANIFEST_STATE="absent"

# A BUNDLE is identified by a sibling SKILL.md, not by SOURCE_KIND=plugin. The
# broader test would also catch the CLAUDE_PLUGIN_ROOT legacy cache from the
# #662/#663 migration, which carries no manifest and would then be refused for a
# reason that has nothing to do with it. The narrow test names exactly the
# surface #1185 is about.
IS_BUNDLE=0
if [[ -f "$SOURCE_DIR/../SKILL.md" ]]; then
    IS_BUNDLE=1
fi

DIGEST_CMD=()
if command -v sha256sum >/dev/null 2>&1; then
    DIGEST_CMD=(sha256sum)
elif command -v shasum >/dev/null 2>&1; then
    DIGEST_CMD=(shasum -a 256)
fi

# RETURNS NON-ZERO WHEN IT COULD NOT HASH, and the caller must act on that
# (counter-model review, codex, MEDIUM). Swallowing the status made an empty
# result compare unequal to every recorded digest, so an unreadable file or a
# failing digest executable reported `tampered` with exit 5 over an INTACT
# bundle - a false accusation, and precisely the collapse between "the bytes
# disagree" and "I could not ask" that this whole change exists to prevent.
# Reproduced with an `exit 1` stub on PATH before the fix.
_digest_of() {
    local out
    [[ "${#DIGEST_CMD[@]}" -gt 0 ]] || return 1
    out="$("${DIGEST_CMD[@]}" "$1" 2>/dev/null)" || return 1
    out="${out%% *}"
    # A 64-hex-character answer or nothing. A truncated or empty result must not
    # be compared: it would differ from the recorded digest and read as tamper.
    [[ "$out" =~ ^[0-9a-f]{64}$ ]] || return 1
    printf '%s' "$out"
}

if [[ -f "$MANIFEST_PATH" ]]; then
    if [[ "${#DIGEST_CMD[@]}" -eq 0 ]]; then
        # A manifest's PRESENCE is a declaration that verification is expected.
        # Falling open here would make an absent guard indistinguishable from a
        # guard that passed, which is the #823 shape this repository refuses.
        MANIFEST_STATE="no-digest-tool"
        echo "flow-helpers-install: $MANIFEST_NAME is present but neither sha256sum nor" >&2
        echo "  shasum is installed, so this run CANNOT verify the source. Nothing installed." >&2
        REASON="no-digest-tool"
        emit_provenance
        echo "FLOW_HELPERS: unverifiable-source"
        exit 6
    fi
    listed=0
    bad=0
    declare -A MANIFEST_ROWS=()
    while read -r m_digest m_name; do
        case "$m_digest" in '#'*|'') continue ;; esac
        [[ -n "$m_name" ]] || continue
        MANIFEST_ROWS["$m_name"]=1
        listed=$((listed + 1))
        m_file="$SOURCE_DIR/$m_name"
        if [[ ! -f "$m_file" ]]; then
            echo "TAMPERED $m_name (listed in $MANIFEST_NAME, absent from the source)" >&2
            bad=$((bad + 1))
            continue
        fi
        if ! actual="$(_digest_of "$m_file")"; then
            # COULD NOT ASK, not "the answer is no". Refuse on the unverifiable
            # path rather than accusing an intact file of being tampered.
            echo "flow-helpers-install: could not compute a digest for $m_name, so this" >&2
            echo "  run cannot verify the source. Nothing installed." >&2
            MANIFEST_STATE="digest-failed"
            REASON="digest-failed"
            emit_provenance
            echo "FLOW_HELPERS: unverifiable-source"
            exit 6
        fi
        if [[ "$actual" != "$m_digest" ]]; then
            echo "TAMPERED $m_name (recorded ${m_digest:0:12}, found ${actual:0:12})" >&2
            bad=$((bad + 1))
        fi
    done < "$MANIFEST_PATH"

    # THE OTHER DIRECTION, and it is the one a digest check usually forgets.
    # Verifying only the rows the manifest lists is trivially bypassed by ADDING
    # a file rather than modifying one: an unlisted script named in HELPERS would
    # be installed without ever being compared to anything. A bundle's manifest
    # is complete by construction - the generator writes a row for every script
    # it bundles - so an unlisted file in a bundle is an addition, and refusing
    # it is what makes the listed-row check mean anything. Scoped to bundles:
    # a hand-placed manifest elsewhere may legitimately be partial.
    if [[ "$IS_BUNDLE" -eq 1 ]]; then
        for f in "$SOURCE_DIR"/*; do
            [[ -f "$f" ]] || continue
            b="${f##*/}"
            [[ "$b" == "$MANIFEST_NAME" ]] && continue
            if [[ -z "${MANIFEST_ROWS[$b]:-}" ]]; then
                echo "TAMPERED $b (present in the bundle, listed in no $MANIFEST_NAME row)" >&2
                bad=$((bad + 1))
            fi
        done
        if [[ -f "$SOURCE_DIR/counter-model-receipt.py" || -f "$SOURCE_DIR/claude-run.py" ]]; then
            lib_src_dir="$SOURCE_DIR/../lib/counter_model"
            lib_manifest_name="MANIFEST.sha256"
            lib_manifest="$lib_src_dir/$lib_manifest_name"
            prov_file="$SOURCE_DIR/../PROVENANCE.md"
            declare -A CM_ALLOWED=()
            declare -A CM_MANIFEST_DIGESTS=()
            for mod in "${COUNTER_MODEL_LIB_FILES[@]}"; do
                CM_ALLOWED["$mod"]=1
            done
            if [[ ! -f "$lib_manifest" ]]; then
                echo "TAMPERED lib/counter_model/$lib_manifest_name (required paired digest manifest absent from bundle)" >&2
                bad=$((bad + 1))
            else
                while read -r lm_digest lm_name; do
                    case "$lm_digest" in '#'*|'') continue ;; esac
                    [[ -n "$lm_name" ]] || continue
                    if [[ -z "${CM_ALLOWED[$lm_name]:-}" ]]; then
                        echo "TAMPERED lib/counter_model/$lm_name (unlisted module in lib/counter_model/$lib_manifest_name)" >&2
                        bad=$((bad + 1))
                        continue
                    fi
                    CM_MANIFEST_DIGESTS["$lm_name"]="$lm_digest"
                done < "$lib_manifest"
            fi
            for mod in "${COUNTER_MODEL_LIB_FILES[@]}"; do
                if [[ ! -f "$lib_src_dir/$mod" ]]; then
                    echo "TAMPERED lib/counter_model/$mod (required paired module absent from bundle)" >&2
                    bad=$((bad + 1))
                else
                    if ! lib_actual="$(_digest_of "$lib_src_dir/$mod")"; then
                        echo "flow-helpers-install: could not compute a digest for lib/counter_model/$mod, so this" >&2
                        echo "  run cannot verify the source. Nothing installed." >&2
                        MANIFEST_STATE="digest-failed"
                        REASON="digest-failed"
                        emit_provenance
                        echo "FLOW_HELPERS: unverifiable-source"
                        exit 6
                    fi
                    expected_digest="${CM_MANIFEST_DIGESTS[$mod]:-}"
                    if [[ -z "$expected_digest" ]]; then
                        echo "TAMPERED lib/counter_model/$mod (absent from lib/counter_model/$lib_manifest_name)" >&2
                        bad=$((bad + 1))
                    elif [[ "$lib_actual" != "$expected_digest" ]]; then
                        echo "TAMPERED lib/counter_model/$mod (recorded ${expected_digest:0:12}, found ${lib_actual:0:12})" >&2
                        bad=$((bad + 1))
                    fi
                fi
                if [[ ! -f "$prov_file" ]] || ! grep -Fq "\`lib/counter_model/$mod\`" "$prov_file"; then
                    echo "TAMPERED lib/counter_model/$mod (absent from bundle PROVENANCE.md)" >&2
                    bad=$((bad + 1))
                fi
            done
            if [[ ! -f "$prov_file" ]] || ! grep -Fq "\`lib/counter_model/$lib_manifest_name\`" "$prov_file"; then
                echo "TAMPERED lib/counter_model/$lib_manifest_name (absent from bundle PROVENANCE.md)" >&2
                bad=$((bad + 1))
            fi
            if [[ -d "$lib_src_dir" ]]; then
                for f in "$lib_src_dir"/*.py; do
                    [[ -f "$f" ]] || continue
                    b="${f##*/}"
                    if [[ -z "${CM_ALLOWED[$b]:-}" ]]; then
                        echo "TAMPERED lib/counter_model/$b (unlisted module in bundle)" >&2
                        bad=$((bad + 1))
                    fi
                done
            fi
        fi
        if [[ -f "$SOURCE_DIR/claude-run.py" ]]; then
            prov_file="$SOURCE_DIR/../PROVENANCE.md"
            cr_lib="$SOURCE_DIR/../lib/claude_run.py"
            cr_manifest_name="claude_run.MANIFEST.sha256"
            cr_manifest="$SOURCE_DIR/../lib/$cr_manifest_name"
            if [[ ! -f "$SOURCE_DIR/counter-model-receipt.py" ]]; then
                echo "TAMPERED counter-model-receipt.py (required paired runtime helper for claude-run.py absent from bundle)" >&2
                bad=$((bad + 1))
            fi
            cr_expected=""
            cr_rows=0
            if [[ ! -f "$cr_manifest" ]]; then
                echo "TAMPERED lib/$cr_manifest_name (required paired digest manifest absent from bundle)" >&2
                bad=$((bad + 1))
            else
                while read -r cr_digest cr_name; do
                    case "$cr_digest" in '#'*|'') continue ;; esac
                    [[ -n "$cr_name" ]] || continue
                    cr_rows=$((cr_rows + 1))
                    if [[ "$cr_name" != "claude_run.py" ]]; then
                        echo "TAMPERED lib/$cr_name (unlisted module in lib/$cr_manifest_name)" >&2
                        bad=$((bad + 1))
                        continue
                    fi
                    cr_expected="$cr_digest"
                done < "$cr_manifest"
            fi
            if [[ ! -f "$cr_lib" ]]; then
                echo "TAMPERED lib/claude_run.py (required paired module absent from bundle)" >&2
                bad=$((bad + 1))
            else
                if ! cr_actual="$(_digest_of "$cr_lib")"; then
                    echo "flow-helpers-install: could not compute a digest for lib/claude_run.py, so this" >&2
                    echo "  run cannot verify the source. Nothing installed." >&2
                    MANIFEST_STATE="digest-failed"
                    REASON="digest-failed"
                    emit_provenance
                    echo "FLOW_HELPERS: unverifiable-source"
                    exit 6
                fi
                if [[ -z "$cr_expected" || "$cr_rows" -ne 1 ]]; then
                    echo "TAMPERED lib/claude_run.py (absent or malformed entry in lib/$cr_manifest_name)" >&2
                    bad=$((bad + 1))
                elif [[ "$cr_actual" != "$cr_expected" ]]; then
                    echo "TAMPERED lib/claude_run.py (recorded ${cr_expected:0:12}, found ${cr_actual:0:12})" >&2
                    bad=$((bad + 1))
                fi
            fi
            if [[ ! -f "$prov_file" ]] || ! grep -Fq "\`lib/claude_run.py\`" "$prov_file"; then
                echo "TAMPERED lib/claude_run.py (absent from bundle PROVENANCE.md)" >&2
                bad=$((bad + 1))
            fi
            if [[ ! -f "$prov_file" ]] || ! grep -Fq "\`lib/$cr_manifest_name\`" "$prov_file"; then
                echo "TAMPERED lib/$cr_manifest_name (absent from bundle PROVENANCE.md)" >&2
                bad=$((bad + 1))
            fi
        fi
        # Shared lib/source_fingerprint.py for bundles carrying either runner (#2227).
        if _needs_source_fingerprint; then
            prov_file="$SOURCE_DIR/../PROVENANCE.md"
            sf_lib="$SOURCE_DIR/../lib/$SOURCE_FINGERPRINT_LIB"
            sf_manifest="$SOURCE_DIR/../lib/$SOURCE_FINGERPRINT_MANIFEST"
            sf_expected=""
            sf_rows=0
            if [[ ! -f "$sf_manifest" ]]; then
                echo "TAMPERED lib/$SOURCE_FINGERPRINT_MANIFEST (required paired digest manifest absent from bundle)" >&2
                bad=$((bad + 1))
            else
                if _has_nul "$sf_manifest"; then
                    sf_rows=2  # never the one valid row: a NUL is dropped by read, kept by the loaders
                fi
                while IFS= read -r sf_line || [[ -n "$sf_line" ]]; do
                    [[ -z "$sf_line" || "$sf_line" == '#'* ]] && continue
                    sf_rows=$((sf_rows + 1))
                    if [[ "$sf_line" =~ $SOURCE_FINGERPRINT_ROW_RE ]]; then
                        sf_expected="${BASH_REMATCH[1]}"
                    elif [[ "$sf_line" =~ ^[0-9a-f]{64}\ \ ([^[:space:]]+)$ ]]; then
                        echo "TAMPERED lib/${BASH_REMATCH[1]} (unlisted module in lib/$SOURCE_FINGERPRINT_MANIFEST)" >&2
                        bad=$((bad + 1))
                    else
                        sf_expected=""
                        sf_rows=$((sf_rows + 1))  # a malformed row can never be the one valid row
                    fi
                done < "$sf_manifest"
            fi
            if [[ ! -f "$sf_lib" ]]; then
                echo "TAMPERED lib/$SOURCE_FINGERPRINT_LIB (required paired module absent from bundle)" >&2
                bad=$((bad + 1))
            else
                if ! sf_actual="$(_digest_of "$sf_lib")"; then
                    echo "flow-helpers-install: could not compute a digest for lib/$SOURCE_FINGERPRINT_LIB, so this" >&2
                    echo "  run cannot verify the source. Nothing installed." >&2
                    MANIFEST_STATE="digest-failed"
                    REASON="digest-failed"
                    emit_provenance
                    echo "FLOW_HELPERS: unverifiable-source"
                    exit 6
                fi
                if [[ -z "$sf_expected" || "$sf_rows" -ne 1 ]]; then
                    echo "TAMPERED lib/$SOURCE_FINGERPRINT_LIB (absent or malformed entry in lib/$SOURCE_FINGERPRINT_MANIFEST)" >&2
                    bad=$((bad + 1))
                elif [[ "$sf_actual" != "$sf_expected" ]]; then
                    echo "TAMPERED lib/$SOURCE_FINGERPRINT_LIB (recorded ${sf_expected:0:12}, found ${sf_actual:0:12})" >&2
                    bad=$((bad + 1))
                fi
            fi
            for sf_file in "${SOURCE_FINGERPRINT_FILES[@]}"; do
                if [[ ! -f "$prov_file" ]] || ! grep -Fq "\`lib/$sf_file\`" "$prov_file"; then
                    echo "TAMPERED lib/$sf_file (absent from bundle PROVENANCE.md)" >&2
                    bad=$((bad + 1))
                fi
            done
        fi
        # Paired lib/agy_run.py integrity check for bundles carrying agy-run.py (#2064).
        if [[ -f "$SOURCE_DIR/agy-run.py" ]]; then
            alib_file="$SOURCE_DIR/../lib/agy_run.py"
            alib_manifest_name="agy_run.MANIFEST.sha256"
            alib_manifest="$SOURCE_DIR/../lib/$alib_manifest_name"
            prov_file="$SOURCE_DIR/../PROVENANCE.md"
            alib_expected=""
            if [[ ! -f "$alib_manifest" ]]; then
                echo "TAMPERED lib/$alib_manifest_name (required paired manifest absent from bundle)" >&2
                bad=$((bad + 1))
            else
                while IFS= read -r lm_line; do
                    [[ -z "$lm_line" || "$lm_line" == \#* ]] && continue
                    lm_digest="${lm_line%%  *}"
                    lm_name="${lm_line#*  }"
                    [[ -n "$lm_name" ]] || continue
                    if [[ "$lm_name" != "agy_run.py" ]]; then
                        echo "TAMPERED lib/$lm_name (unlisted module in lib/$alib_manifest_name)" >&2
                        bad=$((bad + 1))
                        continue
                    fi
                    alib_expected="$lm_digest"
                done < "$alib_manifest"
            fi
            if [[ ! -f "$alib_file" ]]; then
                echo "TAMPERED lib/agy_run.py (required paired module absent from bundle)" >&2
                bad=$((bad + 1))
            else
                if ! alib_actual="$(_digest_of "$alib_file")"; then
                    echo "flow-helpers-install: could not compute a digest for lib/agy_run.py, so this" >&2
                    echo "  run cannot verify the source. Nothing installed." >&2
                    MANIFEST_STATE="digest-failed"
                    REASON="digest-failed"
                    emit_provenance
                    echo "FLOW_HELPERS: unverifiable-source"
                    exit 6
                fi
                if [[ -z "$alib_expected" ]]; then
                    echo "TAMPERED lib/agy_run.py (absent from lib/$alib_manifest_name)" >&2
                    bad=$((bad + 1))
                elif [[ "$alib_actual" != "$alib_expected" ]]; then
                    echo "TAMPERED lib/agy_run.py (recorded ${alib_expected:0:12}, found ${alib_actual:0:12})" >&2
                    bad=$((bad + 1))
                fi
            fi
            if [[ ! -f "$prov_file" ]] || ! grep -Fq "\`lib/agy_run.py\`" "$prov_file"; then
                echo "TAMPERED lib/agy_run.py (absent from bundle PROVENANCE.md)" >&2
                bad=$((bad + 1))
            fi
            if [[ ! -f "$prov_file" ]] || ! grep -Fq "\`lib/$alib_manifest_name\`" "$prov_file"; then
                echo "TAMPERED lib/$alib_manifest_name (absent from bundle PROVENANCE.md)" >&2
                bad=$((bad + 1))
            fi
        fi
        # Paired lib/qwen_run.py integrity check for bundles carrying qwen-run.py (#2079).
        if [[ -f "$SOURCE_DIR/qwen-run.py" ]]; then
            qlib_dir="$SOURCE_DIR/../lib"
            qlib_manifest_name="qwen_run.MANIFEST.sha256"
            qlib_manifest="$qlib_dir/$qlib_manifest_name"
            qlib_file="$qlib_dir/qwen_run.py"
            prov_file="$SOURCE_DIR/../PROVENANCE.md"
            qlib_expected=""
            if [[ ! -f "$qlib_manifest" ]]; then
                echo "TAMPERED lib/$qlib_manifest_name (required paired digest manifest absent from bundle)" >&2
                bad=$((bad + 1))
            else
                while read -r lm_digest lm_name; do
                    case "$lm_digest" in '#'*|'') continue ;; esac
                    [[ -n "$lm_name" ]] || continue
                    if [[ "$lm_name" != "qwen_run.py" ]]; then
                        echo "TAMPERED lib/$lm_name (unlisted module in lib/$qlib_manifest_name)" >&2
                        bad=$((bad + 1))
                        continue
                    fi
                    qlib_expected="$lm_digest"
                done < "$qlib_manifest"
            fi
            if [[ ! -f "$qlib_file" ]]; then
                echo "TAMPERED lib/qwen_run.py (required paired module absent from bundle)" >&2
                bad=$((bad + 1))
            else
                if ! qlib_actual="$(_digest_of "$qlib_file")"; then
                    echo "flow-helpers-install: could not compute a digest for lib/qwen_run.py, so this" >&2
                    echo "  run cannot verify the source. Nothing installed." >&2
                    MANIFEST_STATE="digest-failed"
                    REASON="digest-failed"
                    emit_provenance
                    echo "FLOW_HELPERS: unverifiable-source"
                    exit 6
                fi
                if [[ -z "$qlib_expected" ]]; then
                    echo "TAMPERED lib/qwen_run.py (absent from lib/$qlib_manifest_name)" >&2
                    bad=$((bad + 1))
                elif [[ "$qlib_actual" != "$qlib_expected" ]]; then
                    echo "TAMPERED lib/qwen_run.py (recorded ${qlib_expected:0:12}, found ${qlib_actual:0:12})" >&2
                    bad=$((bad + 1))
                fi
            fi
            if [[ ! -f "$prov_file" ]] || ! grep -Fq "\`lib/qwen_run.py\`" "$prov_file"; then
                echo "TAMPERED lib/qwen_run.py (absent from bundle PROVENANCE.md)" >&2
                bad=$((bad + 1))
            fi
            if [[ ! -f "$prov_file" ]] || ! grep -Fq "\`lib/$qlib_manifest_name\`" "$prov_file"; then
                echo "TAMPERED lib/$qlib_manifest_name (absent from bundle PROVENANCE.md)" >&2
                bad=$((bad + 1))
            fi
        fi
    fi

    if [[ "$listed" -eq 0 ]]; then
        MANIFEST_STATE="empty"
        echo "flow-helpers-install: $MANIFEST_NAME carries no digest rows, so it verifies" >&2
        echo "  nothing. An empty manifest is not a clean one. Nothing installed." >&2
        REASON="manifest-empty"
        emit_provenance
        echo "FLOW_HELPERS: unverifiable-source"
        exit 6
    fi
    if [[ "$bad" -gt 0 ]]; then
        MANIFEST_STATE="mismatch"
        echo "flow-helpers-install: $bad of $listed source file(s) disagree with $MANIFEST_NAME." >&2
        echo "  REFUSING to install. This detects a bundle that changed after it was built;" >&2
        echo "  it does NOT prove the bundle was authentic when it arrived - the manifest" >&2
        echo "  ships inside the bundle it certifies." >&2
        REASON="manifest-mismatch"
        emit_provenance
        echo "FLOW_HELPERS: tampered"
        exit 5
    fi
    MANIFEST_STATE="verified"
    echo "flow-helpers-install: $listed source file(s) match $MANIFEST_NAME"
elif [[ "$IS_BUNDLE" -eq 1 ]]; then
    # A bundle always carries a manifest once generated by codex-skill-sync.py,
    # so its ABSENCE on a bundle is either a pre-#1185 bundle or a manifest that
    # was removed - and deleting the manifest must not be the way past the check.
    MANIFEST_STATE="absent-on-bundle"
    echo "flow-helpers-install: this source is a skill bundle but carries no" >&2
    echo "  $MANIFEST_NAME, so its scripts cannot be verified. Nothing installed." >&2
    echo "  A bundle generated before #1185 predates the manifest: re-generate it." >&2
    REASON="manifest-absent-on-bundle"
    emit_provenance
    echo "FLOW_HELPERS: unverifiable-source"
    exit 6
fi

_resolve_installed_root() {
    local p="$1"
    local hops=0
    local t d resolved root
    while [[ -L "$p" && "$hops" -lt 40 ]]; do
        hops=$((hops + 1))
        t="$(readlink "$p")" || return 1
        if [[ "$t" == /* ]]; then
            p="$t"
        else
            p="$(dirname "$p")/$t"
        fi
    done
    [[ ! -L "$p" ]] || return 1
    d="$(cd -P "$(dirname "$p")" 2>/dev/null && pwd -P)" || return 1
    resolved="$d/$(basename "$p")"
    root="$(cd -P "$(dirname "$resolved")/.." 2>/dev/null && pwd -P)" || return 1
    printf '%s\n' "$root"
}

_verify_counter_model_dir() {
    local cm_dir="$1"
    local lib_parent cm_manifest lib_phys cm_phys
    local lm_digest lm_name mod expected_digest actual_digest
    local -A allowed=()
    local -A recorded=()
    lib_parent="$(dirname "$cm_dir")"
    cm_manifest="$cm_dir/MANIFEST.sha256"
    for mod in "${COUNTER_MODEL_LIB_FILES[@]}"; do
        allowed["$mod"]=1
    done
    if [[ -L "$lib_parent" ]]; then
        printf 'lib directory is a symlink (%s)\n' "$lib_parent"
        return 2
    fi
    if [[ -L "$cm_dir" ]]; then
        printf 'lib/counter_model is a symlink (%s)\n' "$cm_dir"
        return 2
    fi
    if [[ ! -d "$cm_dir" ]]; then
        printf 'directory missing (%s)\n' "$cm_dir"
        return 1
    fi
    lib_phys="$(cd -P "$lib_parent" 2>/dev/null && pwd -P)" || {
        printf 'could not resolve lib parent (%s)\n' "$lib_parent"
        return 2
    }
    cm_phys="$(cd -P "$cm_dir" 2>/dev/null && pwd -P)" || {
        printf 'could not resolve lib/counter_model (%s)\n' "$cm_dir"
        return 2
    }
    if [[ "$cm_phys" != "$lib_phys/counter_model" ]]; then
        printf 'lib/counter_model escapes paired lib root (%s)\n' "$cm_phys"
        return 2
    fi
    if [[ -L "$cm_manifest" ]]; then
        printf 'MANIFEST.sha256 is a symlink in %s\n' "$cm_dir"
        return 2
    fi
    if [[ ! -f "$cm_manifest" ]]; then
        printf 'MANIFEST.sha256 missing in %s\n' "$cm_dir"
        return 1
    fi
    if [[ "${#DIGEST_CMD[@]}" -eq 0 ]]; then
        printf 'no-digest-tool\n'
        return 6
    fi
    while read -r lm_digest lm_name; do
        case "$lm_digest" in '#'*|'') continue ;; esac
        [[ -n "$lm_name" ]] || continue
        if [[ -z "${allowed[$lm_name]:-}" ]]; then
            printf 'unlisted module %s in %s\n' "$lm_name" "$cm_manifest"
            return 2
        fi
        recorded["$lm_name"]="$lm_digest"
    done < "$cm_manifest"
    for mod in "${COUNTER_MODEL_LIB_FILES[@]}"; do
        if [[ -L "$cm_dir/$mod" ]]; then
            printf '%s is a symlink in %s\n' "$mod" "$cm_dir"
            return 2
        fi
        if [[ ! -f "$cm_dir/$mod" ]]; then
            printf '%s missing in %s\n' "$mod" "$cm_dir"
            return 1
        fi
        expected_digest="${recorded[$mod]:-}"
        if [[ -z "$expected_digest" ]]; then
            printf '%s absent from %s\n' "$mod" "$cm_manifest"
            return 2
        fi
        if ! actual_digest="$(_digest_of "$cm_dir/$mod")"; then
            printf 'digest-failed:%s\n' "$mod"
            return 6
        fi
        if [[ "$actual_digest" != "$expected_digest" ]]; then
            printf '%s digest mismatch (recorded %s, found %s)\n' "$mod" "${expected_digest:0:12}" "${actual_digest:0:12}"
            return 2
        fi
    done
    return 0
}

_fail_counter_model_unverifiable() {
    local cm_err="$1"
    if [[ "$cm_err" == "no-digest-tool" ]]; then
        MANIFEST_STATE="no-digest-tool"
        REASON="no-digest-tool"
        echo "flow-helpers-install: lib/counter_model/MANIFEST.sha256 is present but neither sha256sum nor" >&2
        echo "  shasum is installed, so this run CANNOT verify lib/counter_model/. Nothing installed." >&2
    else
        MANIFEST_STATE="digest-failed"
        REASON="digest-failed"
        echo "flow-helpers-install: could not compute a digest for lib/counter_model/ ($cm_err), so this" >&2
        echo "  run cannot verify the source. Nothing installed." >&2
    fi
    emit_provenance
    echo "FLOW_HELPERS: unverifiable-source"
    exit 6
}

_verify_copied_dest_tree() {
    local claude_dir="$HOME_DIR/.claude"
    local lib_root="$claude_dir/lib"
    local cm_dest="$lib_root/counter_model"
    local home_phys claude_phys scripts_phys lib_phys cm_phys
    local d b crfile dest
    for d in "$claude_dir" "$TARGET_DIR" "$lib_root" "$cm_dest"; do
        if [[ -L "$d" ]]; then
            printf 'destination directory is a symlink (%s)\n' "$d"
            return 1
        fi
        if [[ -e "$d" && ! -d "$d" ]]; then
            printf 'destination path is not a directory (%s)\n' "$d"
            return 1
        fi
    done
    if [[ -d "$HOME_DIR" ]]; then
        home_phys="$(cd -P "$HOME_DIR" 2>/dev/null && pwd -P)" || {
            printf 'could not resolve home directory (%s)\n' "$HOME_DIR"
            return 1
        }
        if [[ -d "$claude_dir" ]]; then
            claude_phys="$(cd -P "$claude_dir" 2>/dev/null && pwd -P)" || {
                printf 'could not resolve %s\n' "$claude_dir"
                return 1
            }
            if [[ "$claude_phys" != "$home_phys/.claude" ]]; then
                printf 'destination .claude escapes home root (%s)\n' "$claude_phys"
                return 1
            fi
            if [[ -d "$TARGET_DIR" ]]; then
                scripts_phys="$(cd -P "$TARGET_DIR" 2>/dev/null && pwd -P)" || {
                    printf 'could not resolve %s\n' "$TARGET_DIR"
                    return 1
                }
                if [[ "$scripts_phys" != "$claude_phys/scripts" ]]; then
                    printf 'destination scripts dir escapes .claude root (%s)\n' "$scripts_phys"
                    return 1
                fi
            fi
            if [[ -d "$lib_root" ]]; then
                lib_phys="$(cd -P "$lib_root" 2>/dev/null && pwd -P)" || {
                    printf 'could not resolve %s\n' "$lib_root"
                    return 1
                }
                if [[ "$lib_phys" != "$claude_phys/lib" ]]; then
                    printf 'destination lib dir escapes .claude root (%s)\n' "$lib_phys"
                    return 1
                fi
                if [[ -d "$cm_dest" ]]; then
                    cm_phys="$(cd -P "$cm_dest" 2>/dev/null && pwd -P)" || {
                        printf 'could not resolve %s\n' "$cm_dest"
                        return 1
                    }
                    if [[ "$cm_phys" != "$lib_phys/counter_model" ]]; then
                        printf 'destination lib/counter_model escapes lib root (%s)\n' "$cm_phys"
                        return 1
                    fi
                fi
            fi
        fi
    fi
    for b in "${COUNTER_MODEL_LIB_FILES[@]}" MANIFEST.sha256; do
        dest="$cm_dest/$b"
        if [[ -L "$dest" || -d "$dest" ]]; then
            printf 'destination file is a symlink or directory (%s)\n' "$dest"
            return 1
        fi
    done
    if _needs_source_fingerprint; then
        for sf_file in "${SOURCE_FINGERPRINT_FILES[@]}"; do
            dest="$lib_root/$sf_file"
            if [[ -L "$dest" || -d "$dest" ]]; then
                printf 'destination file is a symlink or directory (%s)\n' "$dest"
                return 1
            fi
        done
    fi
    if [[ -f "$SOURCE_DIR/claude-run.py" ]]; then
        for crfile in claude_run.py claude_run.MANIFEST.sha256; do
            dest="$lib_root/$crfile"
            if [[ -L "$dest" || -d "$dest" ]]; then
                printf 'destination file is a symlink or directory (%s)\n' "$dest"
                return 1
            fi
        done
    fi
    return 0
}

_safe_copy_lib_file() {
    local src="$1"
    local dest="$2"
    local dest_dir tmp_dest
    if [[ -L "$dest" || -d "$dest" ]]; then
        return 1
    fi
    dest_dir="$(dirname "$dest")"
    tmp_dest="$(mktemp "$dest_dir/.cpp-install.XXXXXX")" || return 1
    if ! cp "$src" "$tmp_dest" || ! chmod 0644 "$tmp_dest"; then
        rm -f "$tmp_dest"
        return 1
    fi
    if [[ -L "$dest" || -d "$dest" ]] || ! mv -f "$tmp_dest" "$dest"; then
        rm -f "$tmp_dest"
        return 1
    fi
    return 0
}

# --- Check mode (read-only) -------------------------------------------------
if [[ "$MODE" == "check" ]]; then
    missing=0
    stale=0
    unverified=0
    for name in "${HELPERS[@]}"; do
        src="$SOURCE_DIR/$name"
        dest="$TARGET_DIR/$name"
        if [[ ! -f "$src" ]]; then
            echo "SKIP $name (not present in source)"
            continue
        fi
        EXAMINED=$((EXAMINED + 1))
        if [[ ! -e "$dest" ]]; then
            # A dangling symlink is -L but not -e: report it as missing, which is
            # what it behaves like (exit 127 on invocation).
            if [[ -L "$dest" ]]; then
                echo "MISSING $name (dangling symlink -> $(readlink "$dest"))"
            else
                echo "MISSING $name"
            fi
            missing=$((missing + 1))
        elif ! diff -q "$src" "$dest" >/dev/null 2>&1; then
            echo "STALE $name (installed copy differs from source)"
            stale=$((stale + 1))
        elif [[ "$name" != *.json && ! -x "$dest" ]]; then
            echo "STALE $name (not executable)"
            stale=$((stale + 1))
        else
            echo "OK $name"
        fi
    done
    # Paired lib/counter_model/ package completeness for checkout and copied installs (#1929, #2061).
    if [[ -f "$SOURCE_DIR/counter-model-receipt.py" || -f "$SOURCE_DIR/claude-run.py" ]]; then
        lib_src_dir="$SOURCE_DIR/../lib/counter_model"
        cm_rc=0
        cm_err="$(_verify_counter_model_dir "$lib_src_dir")" || cm_rc=$?
        if [[ "$cm_rc" -eq 6 ]]; then
            _fail_counter_model_unverifiable "$cm_err"
        elif [[ "$cm_rc" -ne 0 ]]; then
            echo "flow-helpers-install: paired helper requires complete lib/counter_model/ ($cm_err)" >&2
            REASON="missing-counter-model-lib"
            emit_provenance
            echo "FLOW_HELPERS: error"
            exit 2
        fi
        declare -a cm_roots=()
        declare -A cm_seen_roots=()
        cm_unresolved=0
        for cm_helper in counter-model-receipt.py claude-run.py; do
            [[ -f "$SOURCE_DIR/$cm_helper" ]] || continue
            if [[ -e "$TARGET_DIR/$cm_helper" ]]; then
                if cm_root="$(_resolve_installed_root "$TARGET_DIR/$cm_helper")"; then
                    if [[ -z "${cm_seen_roots[$cm_root]:-}" ]]; then
                        cm_seen_roots["$cm_root"]=1
                        cm_roots+=("$cm_root")
                    fi
                else
                    cm_unresolved=1
                fi
            elif [[ "$SOURCE_KIND" != "checkout" ]]; then
                cm_root="$HOME_DIR/.claude"
                if [[ -z "${cm_seen_roots[$cm_root]:-}" ]]; then
                    cm_seen_roots["$cm_root"]=1
                    cm_roots+=("$cm_root")
                fi
            fi
        done
        if [[ "$cm_unresolved" -eq 1 ]]; then
            EXAMINED=$((EXAMINED + 1))
            echo "MISSING lib/counter_model/ (could not resolve installed helper root)"
            missing=$((missing + 1))
        fi
        for cm_root in "${cm_roots[@]}"; do
            lib_dest_dir="$cm_root/lib/counter_model"
            if [[ "$SOURCE_KIND" != "checkout" && ( -L "$HOME_DIR/.claude" || -L "$TARGET_DIR" ) ]]; then
                EXAMINED=$((EXAMINED + 1))
                echo "STALE lib/counter_model/ (symlinked destination ancestor)"
                stale=$((stale + 1))
                continue
            fi
            if [[ -L "$cm_root/lib" || -L "$lib_dest_dir" ]]; then
                EXAMINED=$((EXAMINED + 1))
                echo "STALE lib/counter_model/ (symlinked directory outside paired lib root)"
                stale=$((stale + 1))
                continue
            fi
            for b in "${COUNTER_MODEL_LIB_FILES[@]}" MANIFEST.sha256; do
                src="$lib_src_dir/$b"
                dest="$lib_dest_dir/$b"
                EXAMINED=$((EXAMINED + 1))
                if [[ -L "$dest" || -d "$dest" ]]; then
                    echo "STALE lib/counter_model/$b (symlinked or non-regular file)"
                    stale=$((stale + 1))
                elif [[ ! -e "$dest" ]]; then
                    echo "MISSING lib/counter_model/$b"
                    missing=$((missing + 1))
                elif ! diff -q "$src" "$dest" >/dev/null 2>&1; then
                    echo "STALE lib/counter_model/$b (installed copy differs from source)"
                    stale=$((stale + 1))
                else
                    echo "OK lib/counter_model/$b"
                fi
            done
            if [[ "$missing" -eq 0 && "$stale" -eq 0 ]]; then
                cm_dest_rc=0
                cm_dest_err="$(_verify_counter_model_dir "$lib_dest_dir")" || cm_dest_rc=$?
                if [[ "$cm_dest_rc" -eq 6 ]]; then
                    _fail_counter_model_unverifiable "$cm_dest_err"
                elif [[ "$cm_dest_rc" -ne 0 ]]; then
                    echo "STALE lib/counter_model/ ($cm_dest_err)"
                    stale=$((stale + 1))
                fi
            fi
        done
    fi
    # Paired lib/claude_run.py + manifest completeness for checkout and copied installs (#2061).
    if [[ -f "$SOURCE_DIR/claude-run.py" ]]; then
        if [[ ! -f "$SOURCE_DIR/counter-model-receipt.py" ]]; then
            echo "flow-helpers-install: claude-run.py requires paired counter-model-receipt.py (missing in $SOURCE_DIR)" >&2
            REASON="missing-counter-model-receipt"
            emit_provenance
            echo "FLOW_HELPERS: error"
            exit 2
        fi
        crsrc="$SOURCE_DIR/../lib/claude_run.py"
        crman="$SOURCE_DIR/../lib/claude_run.MANIFEST.sha256"
        if [[ -L "$SOURCE_DIR/../lib" || -L "$crsrc" || ! -f "$crsrc" ]]; then
            echo "flow-helpers-install: claude-run.py requires paired lib/claude_run.py (missing or symlinked in $SOURCE_DIR/../lib)" >&2
            REASON="missing-claude-run-lib"
            emit_provenance
            echo "FLOW_HELPERS: error"
            exit 2
        fi
        if [[ -L "$crman" || ! -f "$crman" ]]; then
            echo "flow-helpers-install: claude-run.py requires paired lib/claude_run.MANIFEST.sha256 (missing or symlinked in $SOURCE_DIR/../lib)" >&2
            REASON="missing-claude-run-lib"
            emit_provenance
            echo "FLOW_HELPERS: error"
            exit 2
        fi
        # Resolve the actual runtime root of the installed claude-run.py so a symlink
        # into another checkout (whose lib/ was removed or drifted) or a copied
        # claude-run.py (whose ~/.claude/lib/ was removed or drifted) cannot hide
        # behind an intact SOURCE_DIR.
        crinst_root=""
        crinst_unresolved=0
        if [[ -e "$TARGET_DIR/claude-run.py" ]]; then
            if ! crinst_root="$(_resolve_installed_root "$TARGET_DIR/claude-run.py")"; then
                crinst_root=""
                crinst_unresolved=1
            fi
        elif [[ "$SOURCE_KIND" != "checkout" ]]; then
            crinst_root="$HOME_DIR/.claude"
        fi
        if [[ "$crinst_unresolved" -eq 1 ]]; then
            EXAMINED=$((EXAMINED + 1))
            echo "MISSING lib/claude_run.py (could not resolve installed claude-run.py root)"
            missing=$((missing + 1))
        elif [[ -n "$crinst_root" ]]; then
            if [[ -L "$crinst_root/lib" ]]; then
                EXAMINED=$((EXAMINED + 1))
                echo "STALE lib/claude_run.py (symlinked lib directory)"
                stale=$((stale + 1))
            else
                for crfile in claude_run.py claude_run.MANIFEST.sha256; do
                    critem_src="$SOURCE_DIR/../lib/$crfile"
                    critem_dest="$crinst_root/lib/$crfile"
                    EXAMINED=$((EXAMINED + 1))
                    if [[ -L "$critem_dest" ]]; then
                        echo "STALE lib/$crfile (symlinked file)"
                        stale=$((stale + 1))
                    elif [[ ! -e "$critem_dest" ]]; then
                        echo "MISSING lib/$crfile"
                        missing=$((missing + 1))
                    elif ! diff -q "$critem_src" "$critem_dest" >/dev/null 2>&1; then
                        echo "STALE lib/$crfile (installed copy differs from source)"
                        stale=$((stale + 1))
                    else
                        echo "OK lib/$crfile"
                    fi
                done
            fi
        fi
    fi
    # Shared lib/source_fingerprint.py + manifest for either runner (#2227).
    if _needs_source_fingerprint; then
        for sf_file in "${SOURCE_FINGERPRINT_FILES[@]}"; do
            if [[ -L "$SOURCE_DIR/../lib" || -L "$SOURCE_DIR/../lib/$sf_file" || ! -f "$SOURCE_DIR/../lib/$sf_file" ]]; then
                echo "flow-helpers-install: claude-run.py/agy-run.py require paired lib/$sf_file (missing or symlinked in $SOURCE_DIR/../lib)" >&2
                REASON="missing-source-fingerprint-lib"
                emit_provenance
                echo "FLOW_HELPERS: error"
                exit 2
            fi
        done
        # Every installed runner's root, deduplicated: two entry points may resolve
        # to different checkouts, and each loads the pair beside it (Codex #2227).
        sfinst_roots=()
        sfinst_unresolved=0
        for sf_helper in claude-run.py agy-run.py; do
            [[ -f "$SOURCE_DIR/$sf_helper" ]] || continue
            if [[ -e "$TARGET_DIR/$sf_helper" ]]; then
                if sf_one_root="$(_resolve_installed_root "$TARGET_DIR/$sf_helper")"; then
                    sf_seen=0
                    for sf_known in "${sfinst_roots[@]}"; do
                        [[ "$sf_known" == "$sf_one_root" ]] && sf_seen=1
                    done
                    [[ "$sf_seen" -eq 1 ]] || sfinst_roots+=("$sf_one_root")
                else
                    sfinst_unresolved=1
                fi
            fi
        done
        if [[ "${#sfinst_roots[@]}" -eq 0 && "$sfinst_unresolved" -eq 0 && "$SOURCE_KIND" != "checkout" ]]; then
            sfinst_roots=("$HOME_DIR/.claude")
        fi
        if [[ "$sfinst_unresolved" -eq 1 ]]; then
            EXAMINED=$((EXAMINED + 1))
            echo "MISSING lib/$SOURCE_FINGERPRINT_LIB (could not resolve installed runner root)"
            missing=$((missing + 1))
        fi
        for sfinst_root in "${sfinst_roots[@]}"; do
            if [[ -L "$sfinst_root/lib" ]]; then
                EXAMINED=$((EXAMINED + 1))
                echo "STALE lib/$SOURCE_FINGERPRINT_LIB (symlinked lib directory)"
                stale=$((stale + 1))
            else
                for sf_file in "${SOURCE_FINGERPRINT_FILES[@]}"; do
                    sfitem_dest="$sfinst_root/lib/$sf_file"
                    EXAMINED=$((EXAMINED + 1))
                    if [[ -L "$sfitem_dest" ]]; then
                        echo "STALE lib/$sf_file (symlinked file)"
                        stale=$((stale + 1))
                    elif [[ ! -e "$sfitem_dest" ]]; then
                        echo "MISSING lib/$sf_file"
                        missing=$((missing + 1))
                    elif ! diff -q "$SOURCE_DIR/../lib/$sf_file" "$sfitem_dest" >/dev/null 2>&1; then
                        echo "STALE lib/$sf_file (installed copy differs from source)"
                        stale=$((stale + 1))
                    else
                        echo "OK lib/$sf_file"
                    fi
                done
                # The installed pair as its loader will check it, under each root.
                sf_rc=0
                if [[ -f "$sfinst_root/lib/$SOURCE_FINGERPRINT_LIB" && -f "$sfinst_root/lib/$SOURCE_FINGERPRINT_MANIFEST" ]]; then
                    sf_err="$(_source_fingerprint_pair_error "$sfinst_root/lib")" || sf_rc=$?
                fi
                if [[ "$sf_rc" -eq 6 ]]; then
                    # Could not ask: neither stale nor ok (native #2227 review).
                    echo "UNVERIFIABLE lib/$SOURCE_FINGERPRINT_LIB ($sf_err under $sfinst_root)"
                    unverified=$((unverified + 1))
                elif [[ "$sf_rc" -ne 0 ]]; then
                    EXAMINED=$((EXAMINED + 1))
                    echo "STALE lib/$SOURCE_FINGERPRINT_LIB ($sf_err under $sfinst_root)"
                    stale=$((stale + 1))
                fi
            fi
        done
    fi
    # Paired lib/agy_run.py + manifest completeness for checkout and copied installs (#2064).
    if [[ -f "$SOURCE_DIR/agy-run.py" ]]; then
        asrc="$SOURCE_DIR/../lib/agy_run.py"
        aman="$SOURCE_DIR/../lib/agy_run.MANIFEST.sha256"
        if [[ ! -f "$asrc" ]]; then
            echo "flow-helpers-install: agy-run.py requires paired lib/agy_run.py (missing in $SOURCE_DIR/../lib)" >&2
            REASON="missing-agy-run-lib"
            emit_provenance
            echo "FLOW_HELPERS: error"
            exit 2
        fi
        if [[ ! -f "$aman" ]]; then
            echo "flow-helpers-install: agy-run.py requires paired lib/agy_run.MANIFEST.sha256 (missing in $SOURCE_DIR/../lib)" >&2
            REASON="missing-agy-run-lib"
            emit_provenance
            echo "FLOW_HELPERS: error"
            exit 2
        fi
        # Resolve the actual runtime root of the installed agy-run.py so a symlink
        # into another checkout (whose lib/ was removed or drifted) or a copied
        # agy-run.py (whose ~/.claude/lib/ was removed or drifted) cannot hide
        # behind an intact SOURCE_DIR.
        ainst_root=""
        ainst_unresolved=0
        if [[ -e "$TARGET_DIR/agy-run.py" ]]; then
            ainst_resolved="$(
                p="$TARGET_DIR/agy-run.py"
                hops=0
                while [[ -L "$p" && "$hops" -lt 40 ]]; do
                    hops=$((hops + 1))
                    t="$(readlink "$p")" || exit 1
                    if [[ "$t" == /* ]]; then
                        p="$t"
                    else
                        p="$(dirname "$p")/$t"
                    fi
                done
                [[ ! -L "$p" ]] || exit 1
                d="$(cd -P "$(dirname "$p")" 2>/dev/null && pwd -P)" || exit 1
                printf '%s/%s\n' "$d" "$(basename "$p")"
            )" || ainst_resolved=""
            if [[ -n "$ainst_resolved" ]]; then
                ainst_root="$(cd -P "$(dirname "$ainst_resolved")/.." 2>/dev/null && pwd -P)" || ainst_root=""
            fi
            if [[ -z "$ainst_root" ]]; then
                ainst_unresolved=1
            fi
        elif [[ "$SOURCE_KIND" != "checkout" ]]; then
            ainst_root="$HOME_DIR/.claude"
        fi
        if [[ "$ainst_unresolved" -eq 1 ]]; then
            EXAMINED=$((EXAMINED + 1))
            echo "MISSING lib/agy_run.py (could not resolve installed agy-run.py root)"
            missing=$((missing + 1))
        elif [[ -n "$ainst_root" ]]; then
            for afile in agy_run.py agy_run.MANIFEST.sha256; do
                aitem_src="$SOURCE_DIR/../lib/$afile"
                aitem_dest="$ainst_root/lib/$afile"
                EXAMINED=$((EXAMINED + 1))
                if [[ ! -e "$aitem_dest" ]]; then
                    echo "MISSING lib/$afile"
                    missing=$((missing + 1))
                elif ! diff -q "$aitem_src" "$aitem_dest" >/dev/null 2>&1; then
                    echo "STALE lib/$afile (installed copy differs from source)"
                    stale=$((stale + 1))
                else
                    echo "OK lib/$afile"
                fi
            done
        fi
    fi
    # Paired lib/qwen_run.py + manifest completeness for checkout and copied installs (#2079).
    if [[ -f "$SOURCE_DIR/qwen-run.py" ]]; then
        qsrc="$SOURCE_DIR/../lib/qwen_run.py"
        qman="$SOURCE_DIR/../lib/qwen_run.MANIFEST.sha256"
        if [[ ! -f "$qsrc" ]]; then
            echo "flow-helpers-install: qwen-run.py requires paired lib/qwen_run.py (missing in $SOURCE_DIR/../lib)" >&2
            REASON="missing-qwen-run-lib"
            emit_provenance
            echo "FLOW_HELPERS: error"
            exit 2
        fi
        if [[ ! -f "$qman" ]]; then
            echo "flow-helpers-install: qwen-run.py requires paired lib/qwen_run.MANIFEST.sha256 (missing in $SOURCE_DIR/../lib)" >&2
            REASON="missing-qwen-run-lib"
            emit_provenance
            echo "FLOW_HELPERS: error"
            exit 2
        fi
        # Resolve the actual runtime root of the installed qwen-run.py so a symlink
        # into another checkout (whose lib/ was removed or drifted) or a copied
        # qwen-run.py (whose ~/.claude/lib/ was removed or drifted) cannot hide
        # behind an intact SOURCE_DIR.
        qinst_root=""
        qinst_unresolved=0
        if [[ -e "$TARGET_DIR/qwen-run.py" ]]; then
            qinst_resolved="$(
                p="$TARGET_DIR/qwen-run.py"
                hops=0
                while [[ -L "$p" && "$hops" -lt 40 ]]; do
                    hops=$((hops + 1))
                    t="$(readlink "$p")" || exit 1
                    if [[ "$t" == /* ]]; then
                        p="$t"
                    else
                        p="$(dirname "$p")/$t"
                    fi
                done
                [[ ! -L "$p" ]] || exit 1
                d="$(cd -P "$(dirname "$p")" 2>/dev/null && pwd -P)" || exit 1
                printf '%s/%s\n' "$d" "$(basename "$p")"
            )" || qinst_resolved=""
            if [[ -n "$qinst_resolved" ]]; then
                qinst_root="$(cd -P "$(dirname "$qinst_resolved")/.." 2>/dev/null && pwd -P)" || qinst_root=""
            fi
            if [[ -z "$qinst_root" ]]; then
                qinst_unresolved=1
            fi
        elif [[ "$SOURCE_KIND" != "checkout" ]]; then
            qinst_root="$HOME_DIR/.claude"
        fi
        if [[ "$qinst_unresolved" -eq 1 ]]; then
            EXAMINED=$((EXAMINED + 1))
            echo "MISSING lib/qwen_run.py (could not resolve installed qwen-run.py root)"
            missing=$((missing + 1))
        elif [[ -n "$qinst_root" ]]; then
            for qfile in qwen_run.py qwen_run.MANIFEST.sha256; do
                qitem_src="$SOURCE_DIR/../lib/$qfile"
                qitem_dest="$qinst_root/lib/$qfile"
                EXAMINED=$((EXAMINED + 1))
                if [[ ! -e "$qitem_dest" ]]; then
                    echo "MISSING lib/$qfile"
                    missing=$((missing + 1))
                elif ! diff -q "$qitem_src" "$qitem_dest" >/dev/null 2>&1; then
                    echo "STALE lib/$qfile (installed copy differs from source)"
                    stale=$((stale + 1))
                else
                    echo "OK lib/$qfile"
                fi
            done
        fi
    fi
    # SCANNED NOTHING IS NOT CLEAN (#952, and this script's own new promise that
    # `ok` means a comparison happened). A source directory holding none of the
    # helper names skipped all of them and reported ok - the allowlist length
    # said 24 while the examined count was 0, and only one of those was printed.
    if [[ "$EXAMINED" -eq 0 ]]; then
        echo "flow-helpers-install: $SOURCE_DIR holds none of the ${#HELPERS[@]} known" >&2
        echo "helper names, so nothing was compared. This is UNVERIFIABLE, not ok." >&2
        REASON="empty-source"
        emit_provenance
        echo "FLOW_HELPERS: unverifiable"
        exit 0
    fi
    if [[ "$missing" -gt 0 ]]; then
        echo "flow-helpers-install: $missing helper(s) missing - run /flow:repair" >&2
        REASON="missing-helpers"
        emit_provenance
        echo "FLOW_HELPERS: missing"
        exit 1
    fi
    if [[ "$stale" -gt 0 ]]; then
        echo "flow-helpers-install: $stale helper(s) stale - run /flow:repair" >&2
        REASON="stale-helpers"
        emit_provenance
        echo "FLOW_HELPERS: stale"
        exit 1
    fi
    if [[ "$unverified" -gt 0 ]]; then
        echo "flow-helpers-install: $unverified installed pair(s) could not be checked, so this is" >&2
        echo "  UNVERIFIABLE, not ok." >&2
        REASON="digest-failed"
        emit_provenance
        echo "FLOW_HELPERS: unverifiable"
        exit 0
    fi
    emit_provenance
    echo "FLOW_HELPERS: ok"
    exit 0
fi

# --- Install mode -----------------------------------------------------------
# Verify paired lib/ completeness BEFORE mutating the target (#1929, #2061).
if [[ -f "$SOURCE_DIR/counter-model-receipt.py" || -f "$SOURCE_DIR/claude-run.py" ]]; then
    lib_src_dir="$SOURCE_DIR/../lib/counter_model"
    cm_rc=0
    cm_err="$(_verify_counter_model_dir "$lib_src_dir")" || cm_rc=$?
    if [[ "$cm_rc" -eq 6 ]]; then
        _fail_counter_model_unverifiable "$cm_err"
    elif [[ "$cm_rc" -ne 0 ]]; then
        echo "flow-helpers-install: paired helper requires complete lib/counter_model/ ($cm_err)" >&2
        REASON="missing-counter-model-lib"
        emit_provenance
        echo "FLOW_HELPERS: error"
        exit 2
    fi
fi
# Verify paired lib/claude_run.py + manifest completeness BEFORE mutating the target (#2061).
if [[ -f "$SOURCE_DIR/claude-run.py" ]]; then
    if [[ ! -f "$SOURCE_DIR/counter-model-receipt.py" ]]; then
        echo "flow-helpers-install: claude-run.py requires paired counter-model-receipt.py (missing in $SOURCE_DIR)" >&2
        REASON="missing-counter-model-receipt"
        emit_provenance
        echo "FLOW_HELPERS: error"
        exit 2
    fi
    if [[ -L "$SOURCE_DIR/../lib" || -L "$SOURCE_DIR/../lib/claude_run.py" || ! -f "$SOURCE_DIR/../lib/claude_run.py" ]]; then
        echo "flow-helpers-install: claude-run.py requires paired lib/claude_run.py (missing or symlinked in $SOURCE_DIR/../lib)" >&2
        REASON="missing-claude-run-lib"
        emit_provenance
        echo "FLOW_HELPERS: error"
        exit 2
    fi
    if [[ -L "$SOURCE_DIR/../lib/claude_run.MANIFEST.sha256" || ! -f "$SOURCE_DIR/../lib/claude_run.MANIFEST.sha256" ]]; then
        echo "flow-helpers-install: claude-run.py requires paired lib/claude_run.MANIFEST.sha256 (missing or symlinked in $SOURCE_DIR/../lib)" >&2
        REASON="missing-claude-run-lib"
        emit_provenance
        echo "FLOW_HELPERS: error"
        exit 2
    fi
fi

# Refuse symlinked or escaping destination directories/files BEFORE mutating ANY target (#2061).
if [[ "$SOURCE_KIND" != "checkout" && ( -f "$SOURCE_DIR/counter-model-receipt.py" || -f "$SOURCE_DIR/claude-run.py" ) ]]; then
    if ! dest_err="$(_verify_copied_dest_tree)"; then
        echo "flow-helpers-install: refusing unsafe destination ($dest_err). Nothing installed." >&2
        REASON="unsafe-destination"
        emit_provenance
        echo "FLOW_HELPERS: error"
        exit 2
    fi
fi
# Verify the shared lib/source_fingerprint.py + manifest BEFORE mutating the target (#2227).
if _needs_source_fingerprint; then
    for sf_file in "${SOURCE_FINGERPRINT_FILES[@]}"; do
        if [[ -L "$SOURCE_DIR/../lib" || -L "$SOURCE_DIR/../lib/$sf_file" || ! -f "$SOURCE_DIR/../lib/$sf_file" ]]; then
            echo "flow-helpers-install: claude-run.py/agy-run.py require paired lib/$sf_file (missing or symlinked in $SOURCE_DIR/../lib)" >&2
            REASON="missing-source-fingerprint-lib"
            emit_provenance
            echo "FLOW_HELPERS: error"
            exit 2
        fi
    done
    # The digest itself, for every source kind: with no bundle manifest (a
    # checkout, a plugin) nothing above compared it (Codex #2227 single-PR pass 1).
    sf_rc=0
    sf_err="$(_source_fingerprint_pair_error "$SOURCE_DIR/../lib")" || sf_rc=$?
    if [[ "$sf_rc" -eq 6 ]]; then
        echo "flow-helpers-install: $sf_err, so this run cannot verify the source. Nothing installed." >&2
        MANIFEST_STATE="digest-failed"
        REASON="digest-failed"
        emit_provenance
        echo "FLOW_HELPERS: unverifiable-source"
        exit 6
    fi
    if [[ "$sf_rc" -ne 0 ]]; then
        echo "TAMPERED lib/$SOURCE_FINGERPRINT_LIB ($sf_err)" >&2
        echo "flow-helpers-install: the shared source fingerprint fails the loaders' check, so the runners" >&2
        echo "  would refuse to start. REFUSING to install." >&2
        REASON="source-fingerprint-unverified"
        emit_provenance
        echo "FLOW_HELPERS: tampered"
        exit 5
    fi
fi
# Verify paired lib/agy_run.py + manifest completeness BEFORE mutating the target (#2064).
if [[ -f "$SOURCE_DIR/agy-run.py" ]]; then
    if [[ ! -f "$SOURCE_DIR/../lib/agy_run.py" ]]; then
        echo "flow-helpers-install: agy-run.py requires paired lib/agy_run.py (missing in $SOURCE_DIR/../lib)" >&2
        REASON="missing-agy-run-lib"
        emit_provenance
        echo "FLOW_HELPERS: error"
        exit 2
    fi
    if [[ ! -f "$SOURCE_DIR/../lib/agy_run.MANIFEST.sha256" ]]; then
        echo "flow-helpers-install: agy-run.py requires paired lib/agy_run.MANIFEST.sha256 (missing in $SOURCE_DIR/../lib)" >&2
        REASON="missing-agy-run-lib"
        emit_provenance
        echo "FLOW_HELPERS: error"
        exit 2
    fi
fi
# Verify paired lib/qwen_run.py + manifest completeness BEFORE mutating the target (#2079).
if [[ -f "$SOURCE_DIR/qwen-run.py" ]]; then
    if [[ ! -f "$SOURCE_DIR/../lib/qwen_run.py" ]]; then
        echo "flow-helpers-install: qwen-run.py requires paired lib/qwen_run.py (missing in $SOURCE_DIR/../lib)" >&2
        REASON="missing-qwen-run-lib"
        emit_provenance
        echo "FLOW_HELPERS: error"
        exit 2
    fi
    if [[ ! -f "$SOURCE_DIR/../lib/qwen_run.MANIFEST.sha256" ]]; then
        echo "flow-helpers-install: qwen-run.py requires paired lib/qwen_run.MANIFEST.sha256 (missing in $SOURCE_DIR/../lib)" >&2
        REASON="missing-qwen-run-lib"
        emit_provenance
        echo "FLOW_HELPERS: error"
        exit 2
    fi
fi

if ! mkdir -p "$TARGET_DIR"; then
    echo "flow-helpers-install: cannot create $TARGET_DIR" >&2
    REASON="target-dir-uncreatable"
    emit_provenance
    echo "FLOW_HELPERS: error"
    exit 2
fi

changed=0
for name in "${HELPERS[@]}"; do
    src="$SOURCE_DIR/$name"
    dest="$TARGET_DIR/$name"
    if [[ ! -f "$src" ]]; then
        echo "skip $name (not present in source)"
        continue
    fi
    EXAMINED=$((EXAMINED + 1))
    if [[ "$SOURCE_KIND" == "checkout" ]]; then
        # Symlink: follows `git pull`, same as /cpp:init Tier 2.
        if [[ "$FORCE" -eq 0 && "$(readlink "$dest" 2>/dev/null)" == "$src" ]]; then
            echo "ok   $name (already linked)"
            continue
        fi
        if ln -sfn "$src" "$dest"; then
            echo "link $name"
            changed=$((changed + 1))
        else
            echo "flow-helpers-install: failed to link $name" >&2
            REASON="link-failed"
            emit_provenance
            echo "FLOW_HELPERS: error"
            exit 2
        fi
    else
        # Copy: a version-stamped legacy cache must not become a dangling symlink.
        if [[ "$FORCE" -eq 0 && -f "$dest" && ! -L "$dest" ]] && diff -q "$src" "$dest" >/dev/null 2>&1; then
            if [[ "$name" != *.json ]]; then
                chmod +x "$dest" 2>/dev/null || true
            fi
            echo "ok   $name (already current)"
            continue
        fi
        # Replace rather than write through: $dest may be a symlink into an old
        # cached version, and `cp` would follow it and write into the cache.
        rm -f "$dest"
        if cp "$src" "$dest" && { [[ "$name" == *.json ]] || chmod +x "$dest"; }; then
            echo "copy $name"
            changed=$((changed + 1))
        else
            echo "flow-helpers-install: failed to copy $name" >&2
            REASON="copy-failed"
            emit_provenance
            echo "FLOW_HELPERS: error"
            exit 2
        fi
    fi
done

# Paired lib/counter_model/ package for copied bundle installs (#1929, #2061).
if [[ "$SOURCE_KIND" != "checkout" && ( -f "$SOURCE_DIR/counter-model-receipt.py" || -f "$SOURCE_DIR/claude-run.py" ) ]]; then
    lib_src_dir="$SOURCE_DIR/../lib/counter_model"
    lib_dest_dir="$HOME_DIR/.claude/lib/counter_model"
    if ! dest_err="$(_verify_copied_dest_tree)"; then
        echo "flow-helpers-install: refusing unsafe destination ($dest_err)" >&2
        REASON="unsafe-destination"
        emit_provenance
        echo "FLOW_HELPERS: error"
        exit 2
    fi
    if ! mkdir -p "$lib_dest_dir"; then
        echo "flow-helpers-install: cannot create $lib_dest_dir" >&2
        REASON="target-dir-uncreatable"
        emit_provenance
        echo "FLOW_HELPERS: error"
        exit 2
    fi
    if ! dest_err="$(_verify_copied_dest_tree)"; then
        echo "flow-helpers-install: refusing unsafe destination ($dest_err)" >&2
        REASON="unsafe-destination"
        emit_provenance
        echo "FLOW_HELPERS: error"
        exit 2
    fi
    for b in "${COUNTER_MODEL_LIB_FILES[@]}" MANIFEST.sha256; do
        src="$lib_src_dir/$b"
        dest="$lib_dest_dir/$b"
        EXAMINED=$((EXAMINED + 1))
        if [[ "$FORCE" -eq 0 && -f "$dest" && ! -L "$dest" ]] && diff -q "$src" "$dest" >/dev/null 2>&1; then
            echo "ok   lib/counter_model/$b (already current)"
            continue
        fi
        if _safe_copy_lib_file "$src" "$dest"; then
            echo "copy lib/counter_model/$b"
            changed=$((changed + 1))
        else
            echo "flow-helpers-install: failed to copy lib/counter_model/$b" >&2
            REASON="copy-failed"
            emit_provenance
            echo "FLOW_HELPERS: error"
            exit 2
        fi
    done
fi
# Paired lib/claude_run.py + manifest for copied bundle/plugin installs (#2061).
if [[ "$SOURCE_KIND" != "checkout" && -f "$SOURCE_DIR/claude-run.py" ]]; then
    lib_dest_root="$HOME_DIR/.claude/lib"
    if ! dest_err="$(_verify_copied_dest_tree)"; then
        echo "flow-helpers-install: refusing unsafe destination ($dest_err)" >&2
        REASON="unsafe-destination"
        emit_provenance
        echo "FLOW_HELPERS: error"
        exit 2
    fi
    if ! mkdir -p "$lib_dest_root"; then
        echo "flow-helpers-install: cannot create $lib_dest_root" >&2
        REASON="target-dir-uncreatable"
        emit_provenance
        echo "FLOW_HELPERS: error"
        exit 2
    fi
    if ! dest_err="$(_verify_copied_dest_tree)"; then
        echo "flow-helpers-install: refusing unsafe destination ($dest_err)" >&2
        REASON="unsafe-destination"
        emit_provenance
        echo "FLOW_HELPERS: error"
        exit 2
    fi
    for crfile in claude_run.py claude_run.MANIFEST.sha256; do
        crsrc="$SOURCE_DIR/../lib/$crfile"
        crdest="$lib_dest_root/$crfile"
        EXAMINED=$((EXAMINED + 1))
        if [[ "$FORCE" -eq 0 && -f "$crdest" && ! -L "$crdest" ]] && diff -q "$crsrc" "$crdest" >/dev/null 2>&1; then
            echo "ok   lib/$crfile (already current)"
        else
            if _safe_copy_lib_file "$crsrc" "$crdest"; then
                echo "copy lib/$crfile"
                changed=$((changed + 1))
            else
                echo "flow-helpers-install: failed to copy lib/$crfile" >&2
                REASON="copy-failed"
                emit_provenance
                echo "FLOW_HELPERS: error"
                exit 2
            fi
        fi
    done
fi
# Shared lib/source_fingerprint.py + manifest for copied bundle/plugin installs (#2227).
if [[ "$SOURCE_KIND" != "checkout" ]] && _needs_source_fingerprint; then
    sf_dest_dir="$HOME_DIR/.claude/lib"
    if ! mkdir -p "$sf_dest_dir"; then
        echo "flow-helpers-install: cannot create $sf_dest_dir" >&2
        REASON="target-dir-uncreatable"
        emit_provenance
        echo "FLOW_HELPERS: error"
        exit 2
    fi
    if ! dest_err="$(_verify_copied_dest_tree)"; then
        echo "flow-helpers-install: refusing unsafe destination ($dest_err)" >&2
        REASON="unsafe-destination"
        emit_provenance
        echo "FLOW_HELPERS: error"
        exit 2
    fi
    for sf_file in "${SOURCE_FINGERPRINT_FILES[@]}"; do
        sfsrc="$SOURCE_DIR/../lib/$sf_file"
        sfdest="$sf_dest_dir/$sf_file"
        EXAMINED=$((EXAMINED + 1))
        if [[ "$FORCE" -eq 0 && -f "$sfdest" && ! -L "$sfdest" ]] && diff -q "$sfsrc" "$sfdest" >/dev/null 2>&1; then
            echo "ok   lib/$sf_file (already current)"
        elif _safe_copy_lib_file "$sfsrc" "$sfdest"; then
            echo "copy lib/$sf_file"
            changed=$((changed + 1))
        else
            echo "flow-helpers-install: failed to copy lib/$sf_file" >&2
            REASON="copy-failed"
            emit_provenance
            echo "FLOW_HELPERS: error"
            exit 2
        fi
    done
fi
# Paired lib/agy_run.py + manifest for copied bundle/plugin installs (#2064).
if [[ "$SOURCE_KIND" != "checkout" && -f "$SOURCE_DIR/agy-run.py" ]]; then
    adest_dir="$HOME_DIR/.claude/lib"
    if ! mkdir -p "$adest_dir"; then
        echo "flow-helpers-install: cannot create $adest_dir" >&2
        REASON="target-dir-uncreatable"
        emit_provenance
        echo "FLOW_HELPERS: error"
        exit 2
    fi
    for afile in agy_run.py agy_run.MANIFEST.sha256; do
        asrc="$SOURCE_DIR/../lib/$afile"
        adest="$adest_dir/$afile"
        EXAMINED=$((EXAMINED + 1))
        if [[ "$FORCE" -eq 0 && -f "$adest" && ! -L "$adest" ]] && diff -q "$asrc" "$adest" >/dev/null 2>&1; then
            echo "ok   lib/$afile (already current)"
        else
            rm -f "$adest"
            if cp "$asrc" "$adest"; then
                echo "copy lib/$afile"
                changed=$((changed + 1))
            else
                echo "flow-helpers-install: failed to copy lib/$afile" >&2
                REASON="copy-failed"
                emit_provenance
                echo "FLOW_HELPERS: error"
                exit 2
            fi
        fi
    done
fi
# Paired lib/qwen_run.py + manifest for copied bundle/plugin installs (#2079).
if [[ "$SOURCE_KIND" != "checkout" && -f "$SOURCE_DIR/qwen-run.py" ]]; then
    qdest_dir="$HOME_DIR/.claude/lib"
    if ! mkdir -p "$qdest_dir"; then
        echo "flow-helpers-install: cannot create $qdest_dir" >&2
        REASON="target-dir-uncreatable"
        emit_provenance
        echo "FLOW_HELPERS: error"
        exit 2
    fi
    for qfile in qwen_run.py qwen_run.MANIFEST.sha256; do
        qsrc="$SOURCE_DIR/../lib/$qfile"
        qdest="$qdest_dir/$qfile"
        EXAMINED=$((EXAMINED + 1))
        if [[ "$FORCE" -eq 0 && -f "$qdest" && ! -L "$qdest" ]] && diff -q "$qsrc" "$qdest" >/dev/null 2>&1; then
            echo "ok   lib/$qfile (already current)"
        else
            rm -f "$qdest"
            if cp "$qsrc" "$qdest"; then
                echo "copy lib/$qfile"
                changed=$((changed + 1))
            else
                echo "flow-helpers-install: failed to copy lib/$qfile" >&2
                REASON="copy-failed"
                emit_provenance
                echo "FLOW_HELPERS: error"
                exit 2
            fi
        fi
    done
fi

if [[ "$EXAMINED" -eq 0 ]]; then
    echo "flow-helpers-install: $SOURCE_DIR holds none of the ${#HELPERS[@]} known" >&2
    echo "helper names, so nothing was installed or compared. UNVERIFIABLE, not ok." >&2
    REASON="empty-source"
    emit_provenance
    echo "FLOW_HELPERS: unverifiable"
    exit 0
fi
emit_provenance
if [[ "$changed" -eq 0 ]]; then
    echo "flow-helpers-install: all helpers already current ($TARGET_DIR)"
    echo "FLOW_HELPERS: ok"
else
    echo "flow-helpers-install: $changed helper(s) installed to $TARGET_DIR"
    echo "FLOW_HELPERS: installed"
fi
exit 0
