#!/usr/bin/env bash
#: HOST-SURFACE: none
#  read-only reporter. Compares ~/.claude/{plugins,scripts,skills}, ~/.codex/skills, ~/.gemini/config/skills and ~/.claude-power-pack
#  against the checkout and reports; no cp, ln, mkdir, tee or rm is executed.

# install-drift.sh - guard installed CPP helpers and report retired marketplace
# state left on a host (issues #622/#662/#823).
#
# Three independent, read-only jobs survive the marketplace retirement:
#   1. Compare installed ~/.claude/scripts/ files with the same basenames under
#      <checkout>/scripts (not .sh-restricted - see the #828 note below). Only
#      basenames the checkout ships are judged; a host's own scripts are none
#      of this check's business. This remains the symlink-era drift guard
#      through issue #663. Extended by issue #828: the
#      loop above only ever asks "of what IS installed, does it match" - a
#      checkout helper with NO installed counterpart at all never enters it,
#      so a fully-absent helper was structurally invisible (this session hit
#      exactly that: delegated-run-check.sh missing, exit 127, found by
#      tripping over it rather than by this detector). "What should be
#      installed" already has a canonical answer - flow-helpers-install.sh's
#      own HELPERS array, documented there as THE STABLE-PATH INSTALL SET -
#      so this reuses it via subprocess (`flow-helpers-install.sh --check`)
#      rather than duplicating it as a second list that must stay in sync
#      forever. `--check` is provably read-only: every path through its check
#      branch exits before its install branch's first write. Only its
#      MISSING lines are read; its STALE verdicts are discarded so this
#      script's own (broader - matches ANY installed name, not just the
#      curated set) stale judgment stays the single source of truth for
#      staleness. A `.sh` under <checkout>/scripts NOT in that array
#      (dev-only, opt-in, or installed by a different mechanism) is never
#      judged missing - the same ownership-boundary shape as job 3's
#      `.system/` exclusion, against a different noise source (36 scripts
#      shipped, 21 in the install set). HELPERS_MISSING_CHECKED distinguishes
#      "flow-helpers-install.sh absent or produced no recognisable output"
#      from "ran and found zero missing" - the same membership-floor shape
#      as job 3, because a subprocess whose output format silently changed
#      must never read as a clean scan either. One more asymmetry the same
#      review found and closed in the same PR: the stale/current loop was
#      still *.sh-globbed, so flow-wave-plan.py - the array's one non-.sh
#      entry, and the exact file a 20-vs-21 membership-count reconcile
#      surfaced - could be checked for absence but never for content. The
#      glob widened to `*` (filtered to regular files only, `-f`) so every
#      HELPERS-array entry gets both properties judged, not just one.
#   2. Name CPP cache families and the marketplace clone retired by issue #662 /
#      ADR 0005 so the operator can migrate them with
#      `/plugin uninstall <family>@cpp`.
#   3. Compare installed ~/.codex/skills/<pkg>/ packages against the same
#      packages as the checkout's generator produces them NOW (issue #823;
#      since #1670 the expectation is generated into a temp tree, because
#      <checkout>/codex/skills/ is ignored build output). Unlike jobs 1-2,
#      this tree is a COPY made by `codex-skill-sync.py --install`, not a
#      symlink - `git pull` cannot refresh it, and nothing else did either:
#      "the fix is live" is a claim about consumers, but a scan can only ever
#      be a claim about paths, and this is the channel that gap left blind for
#      three weeks. Two properties this comparison must hold:
#        - MEMBERSHIP FLOOR: an absent or empty install tree reports as
#          nothing-checked, never as clean - see CODEX_SKILLS_CHECKED below.
#        - OWNERSHIP BOUNDARY: only packages this checkout ships, or once
#          shipped, are judged. A package with no counterpart under
#          <checkout>/codex/skills/ is judged ONLY if its installed SKILL.md
#          still carries the GENERATED marker `is_managed_codex_skill()`
#          checks for - that is what separates an ORPHAN of ours (a package
#          we used to ship, deleted from the repo, never pruned from the
#          install tree - itself a drift issue #622 describes) from something
#          genuinely none of this check's business, chiefly Codex CLI's own
#          built-ins under ~/.codex/skills/.system/ (skill-installer,
#          plugin-creator, openai-docs, skill-creator, imagegen,
#          review-agent). The leading-dot skip on `.system/` below is
#          belt-and-braces only, not the real boundary: those names simply
#          have no repo counterpart and carry no GENERATED marker, so the
#          rule above already leaves them untouched even without it.
#   4. Compare installed ~/.claude/skills/<pkg>/ packages against their
#      canonical sources in <checkout>/.claude/skills/ (issue #1029, specimen
#      5). The asymmetry was the tell: job 3 already implemented exactly the
#      right comparison for one install root and was simply not pointed at the
#      other. That root is USER-SCOPE - its packages load in EVERY project, not
#      only this one - it holds real directories rather than symlinks into a
#      checkout, and `~/.claude` is not a git repository, so there was no diff,
#      no history and no manifest for them anywhere on the host.
#
#      OWNERSHIP IS BY MARKER, AND THE NAME IS NOT THE MARKER. `~/.claude/skills/boot`
#      on the reference host is a DIFFERENT project's skill that collides by
#      name with CPP's `.claude/skills/boot`; a name-keyed comparison would
#      report it stale forever and teach everyone to ignore the job. A package
#      is ours only when its frontmatter carries a `metadata.source` linking back
#      to `claude-power-pack/.claude/skills`, and the canonical package is
#      resolved FROM THAT MARKER rather than from the directory name - so a
#      package installed under a different name still compares against the
#      source it declares.
#
#      This job DELEGATES to `skills-check.py --root <checkout> --managed-root
#      <install root>`, which already owns that rule and the comparison it
#      implies (SKILL.md normalized to drop the install-only `metadata.source`
#      key, plus every supporting file). A second, weaker comparison written in
#      bash here would be a different instrument answering the same question,
#      and the two would drift. Only its MANAGED_* lines are read.
#
#      MEMBERSHIP FLOOR, as everywhere else: the subprocess must emit one of its
#      recognisable managed-install notes. Absent, unparseable, or a changed
#      output format reads as `unavailable` - never as "ran, found nothing".
#
#   5. Report the checkout's own PROVENANCE as a number (issue #1029, specimen
#      1) by calling `toolchain-provenance.sh`. Every job above compares an
#      installed copy against THE CHECKOUT, which silently assumes the checkout
#      is itself current - and on 2026-09-15 it was 21 commits behind
#      `origin/main` while every session ran its instruments from it. A helper
#      that byte-matches a stale checkout is `current` by this script's own
#      measure and stale by the only measure that matters. This is ADVISORY and
#      changes no verdict: being behind is not install drift, it is a different
#      fact that install drift cannot be read without.
#
# Combined verdicts give any judged drift priority: a stale or missing
# helper, or a stale Codex skill package, makes the whole result `drift`,
# even when retired
# marketplace state or orphaned-but-current Codex skills also exist. Orphaned
# Codex skills are reported but not content-judged (there is nothing installed
# to compare against) and, like retired marketplace state, read as
# informational `skipped` rather than `drift` - the remedy is a prune, not a
# re-install, and folding it into `drift` would point at the wrong fix.
# Comparable current helpers and Codex skills with no retired state and no
# orphans are `ok`. No checkout, or nothing installed/retired of any of the
# three kinds, is also `skipped`. A current helper half beside retired
# marketplace state is named as a SPLIT INSTALL, but the retired half is not
# content-judged. Successful checks always exit 0, including a `drift`
# verdict; only bad usage or an invalid explicit checkout override exits 2.
#
# Usage:
#   install-drift.sh                # human report; always exit 0
#   install-drift.sh --list         # accepted for backward compatibility
#   install-drift.sh --quiet        # one advisory line when action is needed
#   install-drift.sh --json         # machine-readable; always exit 0
#
# Output in report mode ends with:
#   INSTALL_DRIFT: ok | drift | skipped | error
#
# Env (test seams - unset in normal use):
#   CPP_INSTALL_DRIFT_HOME      override $HOME (plugin + helper + Codex-skill roots)
#   CPP_INSTALL_DRIFT_CHECKOUT  override checkout detection

set -uo pipefail

# Exit status on stderr, last thing written, so it survives `| tail` (issue #1031).
# ONE EXIT trap for the whole script. The Codex arm's temp tree (#1670) is
# removed here too: a second `trap ... EXIT` further down would REPLACE this
# one and silently drop the exit trailer.
CODEX_EXPECT_TMP=""
# shellcheck disable=SC2317  # invoked only from the EXIT trap below
on_exit() {
    local rc=$?
    [ -n "$CODEX_EXPECT_TMP" ] && rm -rf "$CODEX_EXPECT_TMP"
    printf "INSTALL_DRIFT_EXIT=%d\n" "$rc" >&2
}
trap on_exit EXIT

SELF="$(readlink -f "${BASH_SOURCE[0]}" 2>/dev/null || printf '%s' "${BASH_SOURCE[0]}")"
SELF_DIR="$(cd "$(dirname "$SELF")" && pwd)"
HOME_DIR="${CPP_INSTALL_DRIFT_HOME:-${HOME:-}}"

MODE="report"
AGY_SELECTED="${CPP_INSTALL_DRIFT_AGY_SELECTED:-auto}"
QWEN_SELECTED="${CPP_INSTALL_DRIFT_QWEN_SELECTED:-auto}"
while [ "$#" -gt 0 ]; do
    arg="$1"
    case "$arg" in
        --check|--report|--list) MODE="report" ;;
        --quiet) MODE="quiet" ;;
        --json) MODE="json" ;;
        --agy-selected)
            shift
            [ "$#" -gt 0 ] || { echo "install-drift: --agy-selected requires auto, yes, no, or unknown" >&2; exit 2; }
            AGY_SELECTED="$1" ;;
        --agy-selected=*)
            AGY_SELECTED="${arg#--agy-selected=}" ;;
        --qwen-selected)
            shift
            [ "$#" -gt 0 ] || { echo "install-drift: --qwen-selected requires auto, yes, or no" >&2; exit 2; }
            QWEN_SELECTED="$1" ;;
        --qwen-selected=*)
            QWEN_SELECTED="${arg#--qwen-selected=}" ;;
        -h|--help)
            sed -n '2,93p' "$SELF" | sed 's/^# \{0,1\}//'
            exit 0 ;;
        *)
            echo "install-drift: unknown argument '$arg' (use --quiet, --json, --list, --agy-selected, --qwen-selected)" >&2
            exit 2 ;;
    esac
    shift
done
case "$AGY_SELECTED" in
    auto|yes|no|unknown) ;;
    *)
        echo "install-drift: invalid --agy-selected value '$AGY_SELECTED' (use auto, yes, no, or unknown)" >&2
        exit 2 ;;
esac
case "$QWEN_SELECTED" in
    auto|yes|no) ;;
    *)
        echo "install-drift: invalid --qwen-selected value '$QWEN_SELECTED' (use auto, yes, or no)" >&2
        exit 2 ;;
esac

is_checkout() {
    [ -n "$1" ] && [ -f "$1/CLAUDE.md" ] && [ -d "$1/.claude/commands" ]
}

CHECKOUT=""
if [ -n "${CPP_INSTALL_DRIFT_CHECKOUT:-}" ]; then
    if is_checkout "$CPP_INSTALL_DRIFT_CHECKOUT"; then
        CHECKOUT="$CPP_INSTALL_DRIFT_CHECKOUT"
    else
        echo "install-drift: CPP_INSTALL_DRIFT_CHECKOUT is not a CPP checkout: $CPP_INSTALL_DRIFT_CHECKOUT" >&2
        echo "INSTALL_DRIFT: error"
        exit 2
    fi
else
    # Self-location first: a helper symlink resolves back to <checkout>/scripts.
    for dir in "$SELF_DIR/.." "${HOME_DIR:+$HOME_DIR/Projects/claude-power-pack}" \
               /opt/claude-power-pack "${HOME_DIR:+$HOME_DIR/.claude-power-pack}"; do
        [ -n "$dir" ] || continue
        if is_checkout "$dir"; then
            CHECKOUT="$(cd "$dir" && pwd)"
            break
        fi
    done
fi

emit_skip() {
    local reason="$1"
    case "$MODE" in
        quiet) : ;;
        json)
            if [ -n "${AGY_SKILLS_JSON:-}" ] && [ -n "${QWEN_SKILLS_JSON:-}" ]; then
                printf '{"verdict":"skipped","reason":"%s","antigravity_skills":%s,"qwen_skills":%s}\n' "$reason" "$AGY_SKILLS_JSON" "$QWEN_SKILLS_JSON"
            elif [ -n "${AGY_SKILLS_JSON:-}" ]; then
                printf '{"verdict":"skipped","reason":"%s","antigravity_skills":%s}\n' "$reason" "$AGY_SKILLS_JSON"
            else
                printf '{"verdict":"skipped","reason":"%s"}\n' "$reason"
            fi ;;
        *)
            echo "install-drift: $reason"
            echo "INSTALL_DRIFT: skipped" ;;
    esac
    exit 0
}

[ -n "$CHECKOUT" ] || emit_skip "no CPP checkout found - nothing to inspect"

# Keep scratch dirs (Codex mktemp -d, AGY parser tempdir, etc.) outside the
# inspected host roots and checkout (#1892). Check BOTH physical resolution of
# the raw path (os.path.realpath BEFORE normpath) AND lexical normalization.
SAFE_SCRATCH_AVAILABLE=1
if command -v python3 >/dev/null 2>&1; then
    SAFE_TMPDIR="$(python3 -c '
import os, sys
home, checkout = sys.argv[1], sys.argv[2]
roots = [r for r in (
    os.path.join(home, ".gemini") if home else "",
    os.path.join(home, ".qwen") if home else "",
    os.path.join(home, ".codex") if home else "",
    os.path.join(home, ".claude") if home else "",
    checkout,
) if r]
def inside(cand, root):
    pairs = (
        (os.path.realpath(cand), os.path.realpath(root)),
        (os.path.normpath(os.path.abspath(cand)), os.path.normpath(os.path.abspath(root))),
    )
    for c, r in pairs:
        try:
            if os.path.commonpath([c, r]) == r:
                return True
        except ValueError:
            pass
    return False
def unsafe(cand):
    return any(inside(cand, r) for r in roots)
for cand in (os.environ.get("TMPDIR"), os.environ.get("TEMP"), os.environ.get("TMP"), "/tmp", "/var/tmp"):
    if cand and not unsafe(cand) and os.path.isdir(cand) and os.access(cand, os.W_OK | os.X_OK):
        print(cand)
        sys.exit(0)
' "$HOME_DIR" "$CHECKOUT" 2>/dev/null || true)"
    if [ -n "$SAFE_TMPDIR" ]; then
        export TMPDIR="$SAFE_TMPDIR"
        unset TEMP TMP
    else
        SAFE_SCRATCH_AVAILABLE=0
        unset TMPDIR TEMP TMP
    fi
fi

# Pi A1 reports a file snapshot only. It never enrolls or refreshes pi and
# cannot infer runtime effectiveness or ownership from matching names/hashes.
# NEGATIVE-CONTROL: controls/pi-drift-reader
PI_SKILLS_APPLICABLE=0
PI_SKILLS_JSON='{"fidelity":"not-examined","effectiveness":"unknown","scope":"file-snapshot","reason":"pi A1 reader unavailable"}'
if [ -f "$CHECKOUT/scripts/pi-skill-sync.py" ] && command -v python3 >/dev/null 2>&1; then
    pi_output="$(python3 "$CHECKOUT/scripts/pi-skill-sync.py" --root "$CHECKOUT" \
        --home "$HOME_DIR" --agent-dir "${PI_CODING_AGENT_DIR:-$HOME_DIR/.pi/agent}" \
        --fidelity-root "${PI_CODING_AGENT_DIR:-$HOME_DIR/.pi/agent}/skills" --host-fidelity --json 2>/dev/null)"
    if pi_parsed="$(python3 -c 'import json,sys; x=json.loads(sys.argv[1]); assert isinstance(x,dict) and x.get("fidelity") in {"matches","differs","absent","unknown","refused"}; assert x.get("effectiveness")=="unknown"; assert x["fidelity"]!="matches" or (type(x.get("expected")) is int and x["expected"]>0 and x.get("checked")==x["expected"]); print(json.dumps(x))' "$pi_output" 2>/dev/null)"; then
        PI_SKILLS_JSON="$pi_parsed"
        case "$pi_parsed" in
            *'"fidelity": "absent"'*) : ;;
            *) PI_SKILLS_APPLICABLE=1 ;;
        esac
    fi
fi


# Antigravity Option B loose-skills host drift (#1892). Read-only comparison
# against a fresh build from the same source revision via AntigravityAdapter;
# foreign sibling skills stay untouched and unowned; zero validated packages is
# never current.
#: NEGATIVE-CONTROL: controls/antigravity-install-drift
AGY_SKILLS_DIR="${HOME_DIR:+$HOME_DIR/.gemini/config/skills}"
AGY_SKILLS_APPLICABLE=0
AGY_SKILLS_STATE="not-applicable"
AGY_SKILLS_EXPECTED=0
AGY_SKILLS_EXPECTED_MEMBERS=0
AGY_SKILLS_EXAMINED_MEMBERS=0
AGY_SKILLS_CONFLICTS_COUNT=0
AGY_SKILLS_REVISION=""
AGY_SKILLS_REASON="no managed installation selected"
AGY_SKILLS_CONFLICT_LINES=""
AGY_SKILLS_JSON='{"state":"not-applicable","selected":false,"root":null,"revision":"","expected_packages":0,"expected_members":0,"examined_members":0,"conflicts":[],"reason":"no managed installation selected","coverage":"antigravity-host-unexamined"}'
if [ -n "$HOME_DIR" ] && [ -f "$CHECKOUT/scripts/antigravity-skill-sync.py" ] && command -v python3 >/dev/null 2>&1; then
    agy_output="$(python3 -E -P -B "$CHECKOUT/scripts/antigravity-skill-sync.py" --host-check \
        --source-root "$CHECKOUT" --home "$HOME_DIR" --selected "$AGY_SELECTED" --json 2>/dev/null)"
    agy_rc=$?
    # Pipe via bash builtin printf to stdin (zero temp files under TMPDIR and no CLI ARG_MAX limit).
    agy_parsed="$(printf '%s' "$agy_output" | python3 -c '
import json, sys
rc = int(sys.argv[1])
root = sys.argv[2]
req_sel = sys.argv[3]
raw = sys.stdin.read()
valid_states = {"current", "stale", "hand-edited", "unmanaged", "absent", "not-applicable", "unknown"}
def require(cond):
    if not cond:
        raise ValueError("invalid antigravity drift payload")
def emit(obj):
    lines = []
    for c in obj["conflicts"][:20]:
        pkg = c.get("package", "")
        path = c.get("relative_path") or c.get("path") or ""
        loc = f"{pkg}/{path}" if (pkg and path) else (pkg or path)
        c_state = c.get("state", "")
        c_reason = c.get("reason", "")
        lines.append(f"{loc}: {c_state} - {c_reason}")
    print(json.dumps(obj, sort_keys=True))
    print(obj["state"])
    print(obj["expected_packages"])
    print(obj["expected_members"])
    print(obj["examined_members"])
    print(len(obj["conflicts"]))
    print(obj["revision"])
    print(obj["reason"].replace("\n", " "))
    for ln in lines:
        print("CONFLICT:" + ln)
try:
    doc = json.loads(raw)
    require(isinstance(doc, dict))
    rows = doc.get("results")
    require(isinstance(rows, list) and len(rows) == 1)
    row = rows[0]
    require(isinstance(row, dict) and row.get("harness") == "antigravity")
    require(type(doc.get("exit_code")) is int and doc["exit_code"] == rc)
    require(type(row.get("exit_code")) is int and row["exit_code"] == rc)
    selected = row.get("selected")
    require(type(selected) is bool)
    after = row.get("after")
    require(isinstance(after, dict))
    state = after.get("state")
    require(state in valid_states)
    ep = after.get("expected_packages")
    em = after.get("expected_members")
    xm = after.get("examined_members")
    conflicts = after.get("conflicts")
    require(type(ep) is int and ep >= 0)
    require(type(em) is int and em >= 0)
    require(type(xm) is int and xm >= 0)
    require(isinstance(conflicts, list))
    rev = row.get("revision") if isinstance(row.get("revision"), str) else ""
    reason = row.get("reason") if isinstance(row.get("reason"), str) else ""
    cov = doc.get("coverage") if isinstance(doc.get("coverage"), str) else "antigravity-host-unexamined"
    if state == "current":
        require(selected and rc == 0 and ep > 0 and em > 0 and xm == em and not conflicts and bool(rev.strip()))
    elif state == "not-applicable":
        require(not selected and rc == 5 and req_sel not in ("yes", "unknown"))
    elif state == "unknown":
        require(rc == 4)
    else:
        require(selected and rc == 1)
    emit({
        "state": state,
        "selected": selected,
        "root": root,
        "revision": rev,
        "expected_packages": ep,
        "expected_members": em,
        "examined_members": xm,
        "conflicts": conflicts,
        "reason": reason,
        "coverage": cov,
    })
except Exception:
    emit({
        "state": "unknown",
        "selected": True,
        "root": root,
        "revision": "",
        "expected_packages": 0,
        "expected_members": 0,
        "examined_members": 0,
        "conflicts": [],
        "reason": f"invalid or unparseable antigravity drift output (exit {rc})",
        "coverage": "antigravity-host-unexamined",
    })
' "$agy_rc" "$AGY_SKILLS_DIR" "$AGY_SELECTED" 2>/dev/null || true)"
    if [ -n "$agy_parsed" ]; then
        AGY_SKILLS_JSON="$(printf '%s\n' "$agy_parsed" | sed -n '1p')"
        AGY_SKILLS_STATE="$(printf '%s\n' "$agy_parsed" | sed -n '2p')"
        AGY_SKILLS_EXPECTED="$(printf '%s\n' "$agy_parsed" | sed -n '3p')"
        AGY_SKILLS_EXPECTED_MEMBERS="$(printf '%s\n' "$agy_parsed" | sed -n '4p')"
        AGY_SKILLS_EXAMINED_MEMBERS="$(printf '%s\n' "$agy_parsed" | sed -n '5p')"
        AGY_SKILLS_CONFLICTS_COUNT="$(printf '%s\n' "$agy_parsed" | sed -n '6p')"
        AGY_SKILLS_REVISION="$(printf '%s\n' "$agy_parsed" | sed -n '7p')"
        AGY_SKILLS_REASON="$(printf '%s\n' "$agy_parsed" | sed -n '8p')"
        AGY_SKILLS_CONFLICT_LINES="$(printf '%s\n' "$agy_parsed" | sed -n '9,$p' | sed 's/^CONFLICT://')"
        [ "$AGY_SKILLS_STATE" = "not-applicable" ] || AGY_SKILLS_APPLICABLE=1
    else
        AGY_SKILLS_STATE="unknown"
        AGY_SKILLS_REASON="antigravity drift output parser failed"
        AGY_SKILLS_APPLICABLE=1
        AGY_SKILLS_JSON="{\"state\":\"unknown\",\"selected\":true,\"root\":\"$(printf '%s' "$AGY_SKILLS_DIR" | sed 's/\\/\\\\/g;s/"/\\"/g')\",\"revision\":\"\",\"expected_packages\":0,\"expected_members\":0,\"examined_members\":0,\"conflicts\":[],\"reason\":\"antigravity drift output parser failed\",\"coverage\":\"antigravity-host-unexamined\"}"
    fi
elif [ "$AGY_SELECTED" = "yes" ] || [ "$AGY_SELECTED" = "unknown" ] || { [ -n "$AGY_SKILLS_DIR" ] && { [ -e "$AGY_SKILLS_DIR" ] || [ -L "$AGY_SKILLS_DIR" ]; }; }; then
    AGY_SKILLS_STATE="unknown"
    AGY_SKILLS_REASON="antigravity drift reader unavailable"
    AGY_SKILLS_APPLICABLE=1
    AGY_SKILLS_JSON="{\"state\":\"unknown\",\"selected\":true,\"root\":$([ -n "$AGY_SKILLS_DIR" ] && printf '"%s"' "$(printf '%s' "$AGY_SKILLS_DIR" | sed 's/\\/\\\\/g;s/"/\\"/g')" || printf 'null'),\"revision\":\"\",\"expected_packages\":0,\"expected_members\":0,\"examined_members\":0,\"conflicts\":[],\"reason\":\"antigravity drift reader unavailable\",\"coverage\":\"antigravity-host-unexamined\"}"
fi

# Qwen Code Option B loose-skills host drift (#2078). Read-only comparison
# against a fresh build from the same source revision via QwenAdapter; foreign
# sibling skills stay untouched and unowned; zero validated packages is never current.
QWEN_SKILLS_DIR="${HOME_DIR:+$HOME_DIR/.qwen/skills}"
QWEN_SKILLS_APPLICABLE=0
QWEN_SKILLS_STATE="not-applicable"
QWEN_SKILLS_EXPECTED=0
QWEN_SKILLS_EXPECTED_MEMBERS=0
QWEN_SKILLS_EXAMINED_MEMBERS=0
QWEN_SKILLS_CONFLICTS_COUNT=0
QWEN_SKILLS_REVISION=""
QWEN_SKILLS_REASON="no managed installation selected"
QWEN_SKILLS_CONFLICT_LINES=""
QWEN_SKILLS_JSON='{"state":"not-applicable","selected":false,"root":null,"revision":"","expected_packages":0,"expected_members":0,"examined_members":0,"conflicts":[],"reason":"no managed installation selected","coverage":"qwen-host-unexamined"}'
if [ -n "$HOME_DIR" ] && [ -f "$CHECKOUT/scripts/qwen-skill-sync.py" ] && command -v python3 >/dev/null 2>&1; then
    qwen_output="$(python3 -B "$CHECKOUT/scripts/qwen-skill-sync.py" --host-check \
        --source-root "$CHECKOUT" --home "$HOME_DIR" --selected "$QWEN_SELECTED" --json 2>/dev/null)"
    qwen_rc=$?
    qwen_parsed="$(printf '%s' "$qwen_output" | python3 -c '
import json, math, re, sys
rc = int(sys.argv[1])
root = sys.argv[2]
req_sel = sys.argv[3]
raw = sys.stdin.read()
valid_states = {"current", "stale", "hand-edited", "unmanaged", "absent", "not-applicable", "unknown"}
valid_verified_cov = {"qwen-topic-and-command-build", "qwen-topic-build-only"}
hex_rev_re = re.compile(r"^[0-9a-fA-F]{7,64}$")
def require(cond):
    if not cond:
        raise ValueError("invalid qwen drift payload")
def no_dups(pairs):
    out = {}
    for k, v in pairs:
        if k in out:
            raise ValueError("duplicate key")
        out[k] = v
    return out
def no_const(_tok):
    raise ValueError("non-standard JSON constant")
def check_finite(obj):
    stack = [obj]
    while stack:
        cur = stack.pop()
        if isinstance(cur, float):
            if not math.isfinite(cur):
                raise ValueError("non-finite float")
        elif isinstance(cur, dict):
            stack.extend(cur.values())
        elif isinstance(cur, list):
            stack.extend(cur)
def emit(obj):
    lines = []
    for c in obj["conflicts"][:20]:
        pkg = c.get("package", "")
        path = c.get("relative_path") or c.get("path") or ""
        loc = f"{pkg}/{path}" if (pkg and path) else (pkg or path)
        c_state = c.get("state", "")
        c_reason = c.get("reason", "")
        lines.append(f"{loc}: {c_state} - {c_reason}")
    print(json.dumps(obj, sort_keys=True))
    print(obj["state"])
    print(obj["expected_packages"])
    print(obj["expected_members"])
    print(obj["examined_members"])
    print(len(obj["conflicts"]))
    print(obj["revision"])
    print(obj["reason"].replace("\n", " "))
    for ln in lines:
        print("CONFLICT:" + ln)
try:
    doc = json.loads(raw, object_pairs_hook=no_dups, parse_constant=no_const)
    check_finite(doc)
    require(isinstance(doc, dict))
    rows = doc.get("results")
    require(isinstance(rows, list) and len(rows) == 1)
    row = rows[0]
    require(isinstance(row, dict) and row.get("harness") == "qwen")
    require(type(doc.get("exit_code")) is int and doc["exit_code"] == rc)
    require(type(row.get("exit_code")) is int and row["exit_code"] == rc)
    selected = row.get("selected")
    require(type(selected) is bool)
    after = row.get("after")
    require(isinstance(after, dict))
    state = after.get("state")
    require(state in valid_states)
    ep = after.get("expected_packages")
    em = after.get("expected_members")
    xm = after.get("examined_members")
    conflicts = after.get("conflicts")
    require(type(ep) is int and ep >= 0)
    require(type(em) is int and em >= 0)
    require(type(xm) is int and xm >= 0)
    require(isinstance(conflicts, list))
    require(all(isinstance(c, dict) for c in conflicts))
    top_rev = doc.get("revision")
    rev = row.get("revision") if isinstance(row.get("revision"), str) else ""
    reason = row.get("reason") if isinstance(row.get("reason"), str) else ""
    cov = doc.get("coverage") if isinstance(doc.get("coverage"), str) else "qwen-host-unexamined"
    if req_sel == "yes" and state != "unknown":
        require(selected is True)
    elif req_sel == "no":
        require(state in ("not-applicable", "unknown") and selected is False)
    if state == "current":
        require(
            selected
            and rc == 0
            and ep > 0
            and em >= ep
            and xm == em
            and not conflicts
            and isinstance(top_rev, str)
            and top_rev == rev
            and hex_rev_re.fullmatch(rev) is not None
            and cov in valid_verified_cov
        )
    elif state == "not-applicable":
        require(not selected and rc == 5 and req_sel not in ("yes", "unknown"))
    elif state == "unknown":
        require(rc == 4)
    else:
        require(selected and rc == 1 and (ep == 0 or em >= ep))
    emit({
        "state": state,
        "selected": selected,
        "root": root,
        "revision": rev,
        "expected_packages": ep,
        "expected_members": em,
        "examined_members": xm,
        "conflicts": conflicts,
        "reason": reason,
        "coverage": cov,
    })
except Exception:
    emit({
        "state": "unknown",
        "selected": req_sel != "no",
        "root": root,
        "revision": "",
        "expected_packages": 0,
        "expected_members": 0,
        "examined_members": 0,
        "conflicts": [],
        "reason": f"invalid or unparseable qwen drift output (exit {rc})",
        "coverage": "qwen-host-unexamined",
    })
' "$qwen_rc" "$QWEN_SKILLS_DIR" "$QWEN_SELECTED" 2>/dev/null || true)"
    if [ -n "$qwen_parsed" ]; then
        QWEN_SKILLS_JSON="$(printf '%s\n' "$qwen_parsed" | sed -n '1p')"
        QWEN_SKILLS_STATE="$(printf '%s\n' "$qwen_parsed" | sed -n '2p')"
        QWEN_SKILLS_EXPECTED="$(printf '%s\n' "$qwen_parsed" | sed -n '3p')"
        QWEN_SKILLS_EXPECTED_MEMBERS="$(printf '%s\n' "$qwen_parsed" | sed -n '4p')"
        QWEN_SKILLS_EXAMINED_MEMBERS="$(printf '%s\n' "$qwen_parsed" | sed -n '5p')"
        QWEN_SKILLS_CONFLICTS_COUNT="$(printf '%s\n' "$qwen_parsed" | sed -n '6p')"
        QWEN_SKILLS_REVISION="$(printf '%s\n' "$qwen_parsed" | sed -n '7p')"
        QWEN_SKILLS_REASON="$(printf '%s\n' "$qwen_parsed" | sed -n '8p')"
        QWEN_SKILLS_CONFLICT_LINES="$(printf '%s\n' "$qwen_parsed" | sed -n '9,$p' | sed 's/^CONFLICT://')"
        [ "$QWEN_SKILLS_STATE" = "not-applicable" ] || QWEN_SKILLS_APPLICABLE=1
    else
        qwen_fallback_sel="true"
        [ "$QWEN_SELECTED" = "no" ] && qwen_fallback_sel="false"
        QWEN_SKILLS_STATE="unknown"
        QWEN_SKILLS_REASON="qwen drift output parser failed"
        QWEN_SKILLS_APPLICABLE=1
        QWEN_SKILLS_JSON="{\"state\":\"unknown\",\"selected\":${qwen_fallback_sel},\"root\":\"$(printf '%s' "$QWEN_SKILLS_DIR" | sed 's/\\/\\\\/g;s/"/\\"/g')\",\"revision\":\"\",\"expected_packages\":0,\"expected_members\":0,\"examined_members\":0,\"conflicts\":[],\"reason\":\"qwen drift output parser failed\",\"coverage\":\"qwen-host-unexamined\"}"
    fi
elif [ "$QWEN_SELECTED" != "no" ] && { [ "$QWEN_SELECTED" = "yes" ] || { [ -n "$QWEN_SKILLS_DIR" ] && { [ -e "$QWEN_SKILLS_DIR" ] || [ -L "$QWEN_SKILLS_DIR" ]; }; }; }; then
    QWEN_SKILLS_STATE="unknown"
    QWEN_SKILLS_REASON="qwen drift reader unavailable"
    QWEN_SKILLS_APPLICABLE=1
    QWEN_SKILLS_JSON="{\"state\":\"unknown\",\"selected\":true,\"root\":$([ -n "$QWEN_SKILLS_DIR" ] && printf '"%s"' "$(printf '%s' "$QWEN_SKILLS_DIR" | sed 's/\\/\\\\/g;s/"/\\"/g')" || printf 'null'),\"revision\":\"\",\"expected_packages\":0,\"expected_members\":0,\"examined_members\":0,\"conflicts\":[],\"reason\":\"qwen drift reader unavailable\",\"coverage\":\"qwen-host-unexamined\"}"
fi

PLUGINS_DIR="${HOME_DIR:+$HOME_DIR/.claude/plugins}"
MKT="${PLUGINS_DIR:+$PLUGINS_DIR/marketplaces/cpp}"
CACHE="${PLUGINS_DIR:+$PLUGINS_DIR/cache/cpp}"
SCRIPTS_DIR="${HOME_DIR:+$HOME_DIR/.claude/scripts}"

# --- Retired marketplace migration state (#662) ----------------------------
FAMILIES=()
if [ -d "$CACHE" ]; then
    for family_dir in "$CACHE"/*; do
        [ -d "$family_dir" ] || continue
        FAMILIES+=("${family_dir##*/}")
    done
fi

RETIRED=0
if [ "${#FAMILIES[@]}" -gt 0 ] || [ -d "$MKT" ]; then
    RETIRED=1
fi

family_csv=""
if [ "${#FAMILIES[@]}" -gt 0 ]; then
    family_csv="$(IFS=,; printf '%s' "${FAMILIES[*]}")"
fi

# --- Installed helper parity (#622, retained through #663) -----------------
# Glob widened from *.sh to * (issue #828 review): flow-helpers-install.sh's
# own HELPERS array - the canonical install set the MISSING check below
# already judges in full - has exactly one non-.sh entry, flow-wave-plan.py.
# A *.sh-only glob could detect that file's ABSENCE (via the MISSING check)
# but never its CONTENT drifting once installed - the same membership defect
# one column over, and it landed on the exact file the missing-check's own
# 20-vs-21 count reconcile had just surfaced. -f (not -e) both excludes a
# dangling symlink, as the original *.sh-only loop already relied on, and
# now also excludes a directory, which the widened glob can otherwise match.
HELPERS_CURRENT=0
HELPERS_STALE=0
STALE_HELPERS=()
if [ -n "$SCRIPTS_DIR" ] && [ -d "$SCRIPTS_DIR" ]; then
    for installed in "$SCRIPTS_DIR"/*; do
        [ -f "$installed" ] || continue
        base="${installed##*/}"
        source_helper="$CHECKOUT/scripts/$base"
        # A file the host owns is none of this check's business. Judge only
        # installed basenames that exist in the checkout.
        [ -f "$source_helper" ] || continue
        if cmp -s "$source_helper" "$installed"; then
            HELPERS_CURRENT=$(( HELPERS_CURRENT + 1 ))
        else
            HELPERS_STALE=$(( HELPERS_STALE + 1 ))
            STALE_HELPERS+=("$base")
        fi
    done
fi
HELPERS_TOTAL=$(( HELPERS_CURRENT + HELPERS_STALE ))

# --- Installed helper ORPHAN detection (nit store #864) ---------------------
#: NEGATIVE-CONTROL: controls/install-drift
# The parity loop above reports current/stale/missing over a population derived
# ENTIRELY FROM THE CHECKOUT, so it cannot see an installed helper the checkout
# no longer ships. The Codex arm one block down has carried an `orphaned` axis
# since it was written; this arm had none, and this host already had an orphan
# it could not report: ~/.claude/scripts/project-next-vendor.py, a dangling
# symlink since af348f8 (#1144) deleted its target. Measured before the fix,
# install-drift printed `90 current, 0 stale, 0 missing` and `installed helpers
# and Codex skills match the checkout`, exit 0. The count reconciled exactly:
# 91 entries resolved into the checkout, one target was absent, 91 - 1 = 90.
#
# THE DEFECT IS THE SOURCE-SIDE GUARD IN THE LOOP ABOVE, NOT THE ENTRY-SIDE ONE.
# `[ -f "$source_helper" ]` reads like an existence test and is a REGULAR-FILE
# test: it rejects absent, directory and dangling alike, so it drops an orphan
# type-agnostically and on its own. The entry-side `[ -f "$installed" ]` is
# REDUNDANT for this failure - patching it to `-e` was measured to be a NO-OP,
# byte-identical output - and it is doing its own job, so it stays as it is.
#
# WHAT "ORPHAN" MEANS HERE, and this is NARROWER than the obvious reading. An
# orphan is something WE INSTALLED whose checkout source is now gone. It is NOT
# "any installed entry with no checkout counterpart": this repository has a
# deliberate, committed contract that a script the user put in ~/.claude/scripts
# is none of this check's business, pinned by
# test_host_only_scripts_are_not_judged - and flagging those would make the axis
# cry wolf on every host that keeps a tool there, which is how a new axis gets
# muted within a week of shipping.
#
# The discriminator is the INSTALL SHAPE, not the file type. /cpp:init and
# /cpp:update install via `cpp-host-write.sh link-into`, i.e. as symlinks INTO
# the checkout, so a symlink whose target lies under $CHECKOUT is ours by
# construction and a host-owned plain file can never be mistaken for one. That
# is also why a `__pycache__` directory cannot false-positive here: it is not a
# symlink, so it never enters the population - which matters because
# `__pycache__` is gitignored, so a fresh clone has none and the two sides are
# asymmetric on the ORDINARY host rather than an exotic one.
#
# DECLARED LIMIT: this therefore does NOT cover a COPY-installed helper whose
# source was deleted - on the legacy-cache lane a copy is a plain file and is
# indistinguishable from a host-owned one without consulting the HELPERS
# allowlist, which is not plumbed in here. Naming that gap is the point; a
# silent partial axis is the failure this whole ticket is about.
#
# THIS IS REPORTED, NOT A DRIFT VERDICT, mirroring the Codex arm exactly:
# CODEX_SKILLS_ORPHANED contributes a summary clause and a count and does not
# feed VERDICT=drift. An orphan is a thing to notice, not a reason to refuse.
HELPERS_ORPHANED=0
ORPHANED_HELPERS=()
if [ -n "$SCRIPTS_DIR" ] && [ -d "$SCRIPTS_DIR" ]; then
    for installed in "$SCRIPTS_DIR"/*; do
        # OURS BY CONSTRUCTION: a symlink with the INSTALL SHAPE - it points at
        # `<some checkout>/scripts/<its own basename>`, which is what
        # `cpp-host-write.sh link-into` creates and what nothing else does.
        #
        # Keyed on the SHAPE and not on "target is under $CHECKOUT", which was
        # the first attempt and is wrong: the installed links point at WHICHEVER
        # checkout installed them, which need not be the one this run compares
        # against. Measured - run from a worktree, that version reported the
        # live specimen as 0 orphaned while it was sitting right there.
        [ -L "$installed" ] || continue
        base="${installed##*/}"
        target="$(readlink "$installed")" || continue
        case "$target" in
            */scripts/"$base") ;;
            *) continue ;;
        esac
        # SHAPE IS NOT OWNERSHIP (counter-model review, codex, MEDIUM). A host
        # link such as ~/.claude/scripts/tool.sh -> /another-project/scripts/
        # tool.sh has the same shape, and was reported as OUR orphan the moment
        # that other project moved - judging a neighbour's file, which is the
        # cry-wolf failure the host-owned rule exists to prevent. Reproduced
        # before the fix; the existing negative case missed it only because its
        # target had no `scripts/` component.
        #
        # So the link's ROOT must still be a CPP checkout. Resolved relative to
        # the LINK'S OWN DIRECTORY when the target is relative, because that is
        # what the kernel does - resolving against the caller's cwd would answer
        # about a different path than the one that will actually be followed.
        link_root="${target%/scripts/"$base"}"
        case "$link_root" in
            /*) ;;
            *)  link_root="${installed%/*}/$link_root" ;;
        esac
        # DECLARED LIMIT: a link into a checkout that has been removed ENTIRELY
        # cannot be attributed to us any more, so it is not reported. That is
        # the conservative direction - an unreported orphan is a gap, an
        # unattributed accusation about someone else's file is a defect.
        #
        # CLAUDE.md + .claude/commands/ IS NOT ENOUGH (issue #1401, counter-model
        # review). Every Claude Code project carries both, so a dangling link
        # into a DIFFERENT real Claude project - not a host file at all, just
        # someone else's checkout that happens to also be Claude-enabled - passed
        # this test and was reported as OUR orphan. `cpp-host-write.sh
        # cmd_unlink_orphan` already carries the fix for exactly this (#1263):
        # the root must also ship `scripts/cpp-host-write.sh`, the one seam only
        # a CPP checkout has, because it is what CREATES install-shaped links in
        # the first place. This script had the same vulnerable two-marker test
        # independently and never got the matching fix.
        #
        # DECLARED LIMIT, widened by this fix: a CPP checkout old enough to
        # predate `cpp-host-write.sh` itself would now be skipped too - a link
        # into it reads as unattributable rather than as our orphan. That is an
        # UNDER-report in an axis that is reported, not drift-contributing, so
        # it is the same safe direction the "removed entirely" limit above
        # already accepts, not a new risk.
        # shellcheck disable=SC2015  # intended: continue unless ALL THREE tests hold (#972)
        [ -f "$link_root/CLAUDE.md" ] && [ -d "$link_root/.claude/commands" ] \
            && [ -f "$link_root/scripts/cpp-host-write.sh" ] || continue
        # EXISTENCE, not shape. `-e` follows the link, which is exactly "does
        # the checkout still have something at the end of this link".
        [ -e "$installed" ] && continue
        HELPERS_ORPHANED=$(( HELPERS_ORPHANED + 1 ))
        ORPHANED_HELPERS+=("$base")
    done
fi

# --- Installed helper MISSING detection (#828) ------------------------------
# See the extended job-1 header comment above for the full rationale. Shells
# out to flow-helpers-install.sh --check (read-only - see its own header) and
# keeps only its MISSING lines.
FLOW_HELPERS_INSTALLER="$CHECKOUT/scripts/flow-helpers-install.sh"
HELPERS_MISSING_CHECKED=0
HELPERS_MISSING_UNAVAILABLE_REASON=""
MISSING_HELPERS=()
if [ -f "$FLOW_HELPERS_INSTALLER" ]; then
    flow_helpers_check_output="$(FLOW_HELPERS_HOME="$HOME_DIR" FLOW_HELPERS_SOURCE="$CHECKOUT/scripts" \
        bash "$FLOW_HELPERS_INSTALLER" --check 2>/dev/null)"
    judged_lines=0
    while IFS= read -r line; do
        case "$line" in
            "OK "*|"STALE "*)
                judged_lines=$(( judged_lines + 1 ))
                ;;
            "MISSING "*)
                judged_lines=$(( judged_lines + 1 ))
                name="${line#MISSING }"
                name="${name%% *}"
                MISSING_HELPERS+=("$name")
                ;;
        esac
    done <<< "$flow_helpers_check_output"
    # A subprocess that runs but produces no recognisable OK/STALE/MISSING
    # line (format change, empty output, stderr/stdout drift) must never
    # read as "ran, found 0 missing" - that is "ran and parsed nothing", a
    # different answer (issue #828 review).
    if [ "$judged_lines" -gt 0 ]; then
        HELPERS_MISSING_CHECKED=1
    else
        HELPERS_MISSING_UNAVAILABLE_REASON="flow-helpers-install.sh --check produced no recognisable output"
    fi
else
    HELPERS_MISSING_UNAVAILABLE_REASON="flow-helpers-install.sh not found in checkout"
fi
HELPERS_MISSING=${#MISSING_HELPERS[@]}

# --- Installed helper UNLINKED detection (issue #1401) ----------------------
#: NEGATIVE-CONTROL: controls/install-drift-unlinked
# #828's MISSING check above only judges the CURATED flow-helpers-install.sh
# HELPERS array (21 of ~100 executables under scripts/); the parity loop at
# the top of this file only judges entries that are ALREADY installed.
# Neither sees a script added to scripts/ since the last /cpp:init or
# /cpp:update run - the exact gap Nit Store #864 measured directly: 17
# executables present in the checkout and absent from the stable path, none
# of them curated-missing, because the on-demand install that builds the
# farm simply had not run again since they were added.
#
# THE POPULATION IS THE INSTALLER'S OWN RULE, not every file and not a
# second curated list. `.claude/commands/cpp/init.md` (around line 690) and
# `.claude/commands/cpp/update.md` (around line 683) run BYTE-IDENTICAL
# loops - every `[ -f "$script" ] && [ -x "$script" ]` entry directly under
# scripts/, no further filter - and hand each to `cpp-host-write.sh
# link-into`, which adds no filtering of its own beyond "source exists" (see
# that function's own header comment). So "should be linked" and "every
# executable regular file directly under scripts/" are the SAME population
# by construction: a host that ran either installer after the last scripts/
# addition has every one of them linked, and this axis reports zero. A
# positive count is the signal working - a `git pull` outran the last
# install, not a false alarm about content the install loop was never going
# to touch anyway. Whether the install loop'S OWN blanket filter is the right
# one (should `check-*.py` be in the farm at all) is a separate question for
# that loop, not this comparison - the same relationship #828's MISSING axis
# already has with the HELPERS array it judges without second-guessing.
#
# "ALREADY LINKED" MATCHES THE INSTALLER'S OWN IDEMPOTENCY TEST, not a shape
# check: `cmd_link_into` treats ANY symlink at the target name as already
# installed and skips, regardless of what it resolves to - so this axis asks
# the identical question, `[ -L ]`, rather than a stricter one that could
# disagree with what a real install run would actually do.
#
# COUPLING, NAMED RATHER THAN ASSUMED: if a future change narrows either
# installer's filter beyond `[ -f ] && [ -x ]`, this axis's population would
# silently diverge from what the installer actually runs.
# tests/test_install_drift.py asserts both loops still read that literal
# filter, so an editor who changes it finds a failing test rather than
# discovering the drift by hand later.
HELPERS_UNLINKED=0
UNLINKED_HELPERS=()
# NO `[ -d "$SCRIPTS_DIR" ]` TERM (counter-model review, codex): unlike the
# parity loop above, which only has installed-side entries to iterate and so
# has nothing to say when the install root is absent, this axis iterates the
# CHECKOUT side - a host that has never installed anything has every checkout
# executable unlinked, which is exactly what this axis exists to say. Requiring
# the install root to exist first silently reported zero for "never scanned"
# and "scanned, found none" alike, hiding the gap entirely on a host that had
# not run /cpp:init at all. `-L`/`-f` on a path under a missing directory are
# simply false, so the loop body needs no other change.
if [ -n "$SCRIPTS_DIR" ] && [ -d "$CHECKOUT/scripts" ]; then
    for source_script in "$CHECKOUT/scripts"/*; do
        [ -f "$source_script" ] || continue
        [ -x "$source_script" ] || continue
        name="${source_script##*/}"
        # Already counted as curated-missing - do not report the same gap
        # under two different axis names.
        already_missing=0
        for missing in "${MISSING_HELPERS[@]:-}"; do
            [ "$missing" = "$name" ] && { already_missing=1; break; }
        done
        [ "$already_missing" -eq 1 ] && continue
        # Already judged current or stale by the parity loop above, which
        # iterates the installed side and reports content drift for any
        # plain (non-symlink) file at the stable path matching a checkout
        # basename. That axis is strictly more specific for a plain-copy
        # install (it says whether the content matches, not just whether a
        # link exists), so a name it already covers must not also appear
        # here under a different name for the identical root cause: the
        # install at that path predates the symlink-based installer.
        [ -L "$SCRIPTS_DIR/$name" ] && continue
        [ -f "$SCRIPTS_DIR/$name" ] && continue
        HELPERS_UNLINKED=$(( HELPERS_UNLINKED + 1 ))
        UNLINKED_HELPERS+=("$name")
    done
fi

# --- Installed Codex skill parity (#823) ------------------------------------
# A skill dir is OURS (managed by codex-skill-sync.py) when its SKILL.md
# carries the GENERATED marker as the first non-blank line after any YAML
# frontmatter - mirrors codex-skill-sync.py's own is_managed() exactly, so a
# hand-curated or Codex-installed skill never misreports as an orphan of ours.
CODEX_SYNC_MARKER='<!-- GENERATED by claude-power-pack - scripts/codex-skill-sync.py;'
is_managed_codex_skill() {
    local skill_md="$1/SKILL.md"
    [ -f "$skill_md" ] || return 1
    awk -v marker="$CODEX_SYNC_MARKER" '
        NR == 1 && $0 == "---" { in_fm = 1; next }
        in_fm == 1 { if ($0 == "---") in_fm = 0; next }
        $0 == "" { next }
        { print (index($0, marker) == 1) ? "yes" : "no"; exit }
    ' "$skill_md" | grep -q '^yes$'
}

CODEX_SKILLS_DIR="${HOME_DIR:+$HOME_DIR/.codex/skills}"
CODEX_SKILLS_CURRENT=0
CODEX_SKILLS_STALE=0
CODEX_SKILLS_ORPHANED=0
CODEX_SKILLS_UNEXAMINED=0
STALE_CODEX_SKILLS=()
ORPHANED_CODEX_SKILLS=()

# THE EXPECTATION IS GENERATED, NOT READ FROM THE CHECKOUT (issue #1670).
# `<checkout>/codex/skills/` was a tracked tree and this arm compared against
# it. It is ignored build output now: absent in a fresh clone, and as stale as
# its last `make codex-skills` everywhere else. Comparing against it would
# report a host "current" against yesterday's build, or every installed skill
# "orphaned" against an empty one - both confident, both wrong.
#
# So the expectation is built here, into a temp tree, by the checkout's own
# generator, and only when there is something of OURS installed to judge (the
# build costs about a second, and this runs at session start).
#
# WHEN IT CANNOT BE BUILT - no python3, no generator in the checkout, or the
# generator failing - the managed installed skills are UNEXAMINED. That is its
# own count and its own clause: never `current`, never `orphaned`, and it keeps
# the summary from saying the host matches the checkout.
CODEX_SKILLS_SOURCE=""
CODEX_SKILLS_EXPECTATION="not-needed"
CODEX_GENERATOR="$CHECKOUT/scripts/codex-skill-sync.py"
CODEX_MANAGED_INSTALLED=0
if [ -n "$CODEX_SKILLS_DIR" ] && [ -d "$CODEX_SKILLS_DIR" ]; then
    for installed in "$CODEX_SKILLS_DIR"/*/; do
        [ -d "$installed" ] || continue
        case "$(basename "$installed")" in
            .*) continue ;;
        esac
        if is_managed_codex_skill "$installed"; then
            CODEX_MANAGED_INSTALLED=$(( CODEX_MANAGED_INSTALLED + 1 ))
        fi
    done
fi
if [ "$CODEX_MANAGED_INSTALLED" -gt 0 ]; then
    if ! command -v python3 >/dev/null 2>&1; then
        CODEX_SKILLS_EXPECTATION="unavailable (python3 not found)"
    elif [ ! -f "$CODEX_GENERATOR" ]; then
        CODEX_SKILLS_EXPECTATION="unavailable (no scripts/codex-skill-sync.py in the checkout)"
    elif [ "$SAFE_SCRATCH_AVAILABLE" -ne 1 ]; then
        CODEX_EXPECT_TMP=""
        CODEX_SKILLS_EXPECTATION="unavailable (no safe scratch directory outside inspected roots)"
    elif ! CODEX_EXPECT_TMP="$(mktemp -d 2>/dev/null)"; then
        CODEX_EXPECT_TMP=""
        CODEX_SKILLS_EXPECTATION="unavailable (could not create a temp directory)"
    elif ! python3 "$CODEX_GENERATOR" --write --output-root "$CODEX_EXPECT_TMP/skills" >/dev/null 2>&1 \
         || [ ! -d "$CODEX_EXPECT_TMP/skills" ]; then
        CODEX_SKILLS_EXPECTATION="unavailable (codex-skill-sync.py --write failed)"
    else
        # A SUCCESSFUL BUILD OF NOTHING IS NOT AN EXPECTATION (counter-model
        # review, #1670). A generator that exits 0 over an empty or unreadable
        # source tree leaves an empty directory, and comparing against that
        # calls every installed skill of ours an ORPHAN - "we stopped shipping
        # it" - on the strength of having generated nothing at all. The floor
        # is one skill carrying our marker.
        CODEX_EXPECTED_COUNT=0
        for generated in "$CODEX_EXPECT_TMP/skills"/*/; do
            [ -d "$generated" ] || continue
            if is_managed_codex_skill "$generated"; then
                CODEX_EXPECTED_COUNT=$(( CODEX_EXPECTED_COUNT + 1 ))
            fi
        done
        if [ "$CODEX_EXPECTED_COUNT" -gt 0 ]; then
            CODEX_SKILLS_SOURCE="$CODEX_EXPECT_TMP/skills"
            CODEX_SKILLS_EXPECTATION="generated"
        else
            CODEX_SKILLS_EXPECTATION="unavailable (codex-skill-sync.py --write generated no skills)"
        fi
    fi
fi

if [ -z "$CODEX_SKILLS_SOURCE" ]; then
    # Nothing to compare against: every skill of ours is unexamined.
    CODEX_SKILLS_UNEXAMINED="$CODEX_MANAGED_INSTALLED"
elif [ -n "$CODEX_SKILLS_DIR" ] && [ -d "$CODEX_SKILLS_DIR" ]; then
    for installed in "$CODEX_SKILLS_DIR"/*/; do
        [ -d "$installed" ] || continue
        name="$(basename "$installed")"
        # Belt-and-braces, not the boundary itself - see the header comment.
        case "$name" in
            .*) continue ;;
        esac
        source_pkg="$CODEX_SKILLS_SOURCE/$name"
        if [ ! -f "$source_pkg/SKILL.md" ]; then
            # No repo counterpart. Judge it only if it is still marked as
            # ours: a package this checkout used to ship, deleted from
            # codex/skills/, but never pruned from the install tree is an
            # orphan (#622-shaped drift on its own), not a host's business.
            if is_managed_codex_skill "$installed"; then
                CODEX_SKILLS_ORPHANED=$(( CODEX_SKILLS_ORPHANED + 1 ))
                ORPHANED_CODEX_SKILLS+=("$name")
            fi
            continue
        fi
        if diff -rq -- "$source_pkg" "$installed" >/dev/null 2>&1; then
            CODEX_SKILLS_CURRENT=$(( CODEX_SKILLS_CURRENT + 1 ))
        else
            CODEX_SKILLS_STALE=$(( CODEX_SKILLS_STALE + 1 ))
            STALE_CODEX_SKILLS+=("$name")
        fi
    done
fi
CODEX_SKILLS_TOTAL=$(( CODEX_SKILLS_CURRENT + CODEX_SKILLS_STALE ))
# Membership floor (#823): "checked" means we found ANY CPP-owned Codex-skill
# content installed - current, stale, or orphaned. An absent or empty install
# tree leaves this 0, and 0 must never be read as "checked, clean" downstream.
#
# UNEXAMINED (#1670) IS NOT "CHECKED": ours is installed, and nothing could be
# compared. It keeps its own flag so the global skip below cannot swallow it
# and no branch can count it toward a clean host.
CODEX_SKILLS_CHECKED=0
if [ "$CODEX_SKILLS_TOTAL" -gt 0 ] || [ "$CODEX_SKILLS_ORPHANED" -gt 0 ]; then
    CODEX_SKILLS_CHECKED=1
fi

# --- Installed Claude skill parity (#1029, specimen 5) ----------------------
# See the job-4 header comment for why this delegates rather than re-implements,
# and why the directory NAME is never the ownership test.
CLAUDE_SKILLS_DIR="${HOME_DIR:+$HOME_DIR/.claude/skills}"
CLAUDE_SKILLS_CHECKED=0
CLAUDE_SKILLS_MANAGED=0
CLAUDE_SKILLS_CLEAN=0
# Packages present in the install root that skills-check did NOT examine, because
# they carry no CPP `metadata.source` marker (issue #1034). They are deliberately
# never judged - ownership is by marker - but leaving them uncounted made a run
# that compared nothing print the same line as one that compared everything.
CLAUDE_SKILLS_SKIPPED="?"
CLAUDE_SKILLS_STALE=0
CLAUDE_SKILLS_UNAVAILABLE_REASON=""
STALE_CLAUDE_SKILLS=()
SKILLS_CHECKER="$CHECKOUT/scripts/skills-check.py"
if [ -z "$CLAUDE_SKILLS_DIR" ] || [ ! -d "$CLAUDE_SKILLS_DIR" ]; then
    CLAUDE_SKILLS_UNAVAILABLE_REASON="no install root at ${CLAUDE_SKILLS_DIR:-<unset>}"
elif [ ! -f "$SKILLS_CHECKER" ]; then
    CLAUDE_SKILLS_UNAVAILABLE_REASON="skills-check.py not found in checkout"
elif ! command -v python3 >/dev/null 2>&1; then
    CLAUDE_SKILLS_UNAVAILABLE_REASON="python3 not available to run skills-check.py"
else
    # Findings go to stderr and notes to stdout, so both are captured. Only
    # MANAGED_* findings and the managed-install notes are read: this job asks
    # about the INSTALL tree, and the checker's canonical-surface findings are a
    # different question that `make skills-check` owns.
    skills_output="$(python3 "$SKILLS_CHECKER" --root "$CHECKOUT" --managed-root "$CLAUDE_SKILLS_DIR" 2>&1)"
    while IFS= read -r line; do
        case "$line" in
            *"managed installs: no CPP-marked packages"*)
                CLAUDE_SKILLS_CHECKED=1
                skipped="${line#*, skipped }"
                CLAUDE_SKILLS_SKIPPED="${skipped%% *}" ;;
            *"managed installs: checked "*)
                CLAUDE_SKILLS_CHECKED=1
                counts="${line#*managed installs: checked }"
                CLAUDE_SKILLS_MANAGED="${counts%% *}"
                CLAUDE_SKILLS_CLEAN="${counts#*package(s), }"
                CLAUDE_SKILLS_CLEAN="${CLAUDE_SKILLS_CLEAN%% *}"
                skipped="${line#*, skipped }"
                CLAUDE_SKILLS_SKIPPED="${skipped%% *}" ;;
            *MANAGED_DRIFT:*|*MANAGED_ORPHAN:*)
                # `  MANAGED_DRIFT: <path>/SKILL.md: <detail>` -> the package dir.
                pkg="${line#*: }"
                pkg="${pkg%%:*}"
                pkg="${pkg%/SKILL.md}"
                STALE_CLAUDE_SKILLS+=("${pkg##*/}") ;;
        esac
    done <<< "$skills_output"
    CLAUDE_SKILLS_STALE=${#STALE_CLAUDE_SKILLS[@]}
    case "$CLAUDE_SKILLS_MANAGED$CLAUDE_SKILLS_CLEAN" in
        *[!0-9]*) CLAUDE_SKILLS_MANAGED=0; CLAUDE_SKILLS_CLEAN=0 ;;
    esac
    # A chop that found no ", skipped " anchor leaves the whole line here, which
    # must not be printed as a count. An older checker emitting the pre-#1034
    # note lands in exactly that state, so it reports `?`, never a fabricated 0.
    case "$CLAUDE_SKILLS_SKIPPED" in
        ""|*[!0-9]*) CLAUDE_SKILLS_SKIPPED="?" ;;
    esac
    if [ "$CLAUDE_SKILLS_CHECKED" -eq 0 ]; then
        CLAUDE_SKILLS_UNAVAILABLE_REASON="skills-check.py produced no recognisable managed-install note"
    fi
fi

# AN UNANSWERED QUESTION KEEPS THE REPORT ALIVE. The terse global skip says "no
# installed ... Claude skills found", which is a CLAIM - and it is one this
# script has no right to make when the install root exists and it could not look
# inside it. "There is no root" and "there is a root and the checker was absent"
# are different answers, and only the first of them is a finding of absence.
CLAUDE_SKILLS_UNANSWERED=0
if [ -n "$CLAUDE_SKILLS_DIR" ] && [ -d "$CLAUDE_SKILLS_DIR" ] && [ "$CLAUDE_SKILLS_CHECKED" -eq 0 ]; then
    CLAUDE_SKILLS_UNANSWERED=1
fi

# --- Checkout provenance (#1029, specimen 1) --------------------------------
# Advisory. Every comparison above is against THIS checkout, so how current the
# checkout itself is, is the premise all of them rest on and none of them state.
TOOLCHAIN_HELPER="$CHECKOUT/scripts/toolchain-provenance.sh"
TOOLCHAIN_VERDICT="unavailable"
TOOLCHAIN_BEHIND="-"
TOOLCHAIN_UPSTREAM="-"
TOOLCHAIN_AGE="-"
TOOLCHAIN_AGE_SOURCE="-"
TOOLCHAIN_LINE=""
if [ -x "$TOOLCHAIN_HELPER" ]; then
    # ONE invocation, every value from the SAME output. Separate runs could
    # disagree if a concurrent fetch moved the ref between them, and numbers that
    # cannot have been measured together are not one observation.
    #
    # The KEY=value contract, NOT the JSON. Pulling these back out of JSON with
    # a regex truncated any value containing an escaped quote - a branch named
    # `fea"ture` yielded `origin/fea\` - and install-drift then re-emitted that
    # fragment into its OWN JSON, making the whole response unparseable while
    # exiting 0 (counter-model review pass 2).
    TOOLCHAIN_REPORT="$("$TOOLCHAIN_HELPER" --path "$CHECKOUT" 2>/dev/null)"
    if [ -n "$TOOLCHAIN_REPORT" ]; then
        TOOLCHAIN_VERDICT="$(printf '%s\n' "$TOOLCHAIN_REPORT" | sed -n 's/^TOOLCHAIN_PROVENANCE: //p' | tail -1)"
        TOOLCHAIN_BEHIND="$(printf '%s\n' "$TOOLCHAIN_REPORT" | sed -n 's/^TOOLCHAIN_BEHIND=//p' | tail -1)"
        TOOLCHAIN_UPSTREAM="$(printf '%s\n' "$TOOLCHAIN_REPORT" | sed -n 's/^TOOLCHAIN_UPSTREAM=//p' | tail -1)"
        TOOLCHAIN_AGE="$(printf '%s\n' "$TOOLCHAIN_REPORT" | sed -n 's/^TOOLCHAIN_FETCH_AGE=//p' | tail -1)"
        TOOLCHAIN_AGE_SOURCE="$(printf '%s\n' "$TOOLCHAIN_REPORT" | sed -n 's/^TOOLCHAIN_FETCH_AGE_SOURCE=//p' | tail -1)"
        [ -n "$TOOLCHAIN_VERDICT" ] || TOOLCHAIN_VERDICT="unavailable"
        # `-` is the helper's honest "not measured"; it must never become 0.
        for var in TOOLCHAIN_BEHIND TOOLCHAIN_UPSTREAM TOOLCHAIN_AGE TOOLCHAIN_AGE_SOURCE; do
            eval "value=\$$var"
            [ -n "$value" ] || eval "$var='-'"
        done
    fi
    TOOLCHAIN_LINE="$("$TOOLCHAIN_HELPER" --path "$CHECKOUT" --quiet 2>/dev/null)"
fi

# An install root holding packages is NOT "no installed Claude skills found",
# even when none of them is ours to judge (issue #1034, counter-model finding).
# The early exit keyed on CLAUDE_SKILLS_MANAGED alone, so a root whose packages
# had all LOST their `metadata.source` marker took it - and emitted a skip whose
# reason denied the existence of the very packages that went unexamined. That is
# the precise scenario the skipped count was added to expose, disappearing down
# the one path that reports before the count is ever printed.
# UNKNOWN IS NOT ZERO. The first cut folded `?` in with 0, which converted an
# unmeasured population into an asserted absence on the one path where that is
# supported: an OLDER checker emits the pre-#1034 note, so the root is CHECKED
# but its skipped count is unreadable - and the early exit below then reported
# "no installed Claude skills found" over packages it never counted. Live on
# the reference host, where all 12 packages under ~/.claude/skills are
# unmarked. Caught in the second counter-model pass of #1034.
CLAUDE_SKILLS_UNJUDGED=0
if [ "$CLAUDE_SKILLS_CHECKED" -eq 1 ]; then
    case "$CLAUDE_SKILLS_SKIPPED" in
        0)           ;;                            # measured, and empty
        ""|*[!0-9]*) CLAUDE_SKILLS_UNJUDGED=1 ;;   # unknown - never "absent"
        *)           CLAUDE_SKILLS_UNJUDGED=1 ;;   # measured, and non-empty
    esac
fi

# HELPERS_ORPHANED IS PART OF "DID WE FIND ANYTHING" (counter-model review,
# codex, MEDIUM). HELPERS_TOTAL counts only entries the checkout still ships, so
# a host whose ONLY installed helpers are orphans scored zero on every term
# above and took this exit - reporting "no installed checkout helpers found",
# omitting the orphan fields from --json entirely, and printing nothing in quiet
# mode. The axis was invisible in exactly the population where it is the only
# thing there is to say. Every orphan fixture happened to include a current
# helper, which is why the tests did not reach it.
#
# HELPERS_UNLINKED JOINS IT FOR THE SAME REASON (issue #1401): a host whose
# ~/.claude/scripts/ exists (so the axis actually runs - see its own guard)
# but holds no current/stale/missing/orphaned entries at all would otherwise
# score zero on every other term and skip-exit, silently dropping the one
# thing this axis exists to say about that host.
if [ "$PI_SKILLS_APPLICABLE" -eq 0 ] && [ "$AGY_SKILLS_APPLICABLE" -eq 0 ] && [ "$QWEN_SKILLS_APPLICABLE" -eq 0 ] && [ "$RETIRED" -eq 0 ] && [ "$HELPERS_TOTAL" -eq 0 ] && [ "$HELPERS_MISSING" -eq 0 ] \
   && [ "$HELPERS_ORPHANED" -eq 0 ] && [ "$HELPERS_UNLINKED" -eq 0 ] \
   && [ "$CODEX_SKILLS_CHECKED" -eq 0 ] && [ "$CODEX_SKILLS_UNEXAMINED" -eq 0 ] \
   && [ "$CLAUDE_SKILLS_MANAGED" -eq 0 ] \
   && [ "$CLAUDE_SKILLS_UNANSWERED" -eq 0 ] && [ "$CLAUDE_SKILLS_UNJUDGED" -eq 0 ]; then
    emit_skip "no retired CPP marketplace surface, installed checkout helpers, or installed Codex/Claude skills found"
fi

SPLIT=0
if [ "$RETIRED" -eq 1 ] && [ "$HELPERS_CURRENT" -gt 0 ] && [ "$HELPERS_STALE" -eq 0 ] && [ "$HELPERS_MISSING" -eq 0 ]; then
    SPLIT=1
fi

VERDICT="ok"
if [ "$HELPERS_STALE" -gt 0 ] || [ "$HELPERS_MISSING" -gt 0 ] || [ "$CODEX_SKILLS_STALE" -gt 0 ] \
   || [ "$CLAUDE_SKILLS_STALE" -gt 0 ]; then
    VERDICT="drift"
elif [ "$RETIRED" -eq 1 ] || [ "$CODEX_SKILLS_ORPHANED" -gt 0 ] \
     || [ "$CODEX_SKILLS_UNEXAMINED" -gt 0 ]; then
    # Unexamined Codex skills (#1670) can never be `ok`: `ok` prints "installed
    # helpers and Codex skills match the checkout", and nothing was compared.
    VERDICT="skipped"
fi

case "$PI_SKILLS_JSON" in
    *'"fidelity": "differs"'*|*'"fidelity": "refused"'*) VERDICT="drift" ;;
    *'"fidelity": "unknown"'*) [ "$VERDICT" = "drift" ] || VERDICT="skipped" ;;
esac
case "$AGY_SKILLS_STATE" in
    stale|hand-edited|absent|unmanaged) VERDICT="drift" ;;
    unknown) [ "$VERDICT" = "drift" ] || VERDICT="skipped" ;;
esac
case "$QWEN_SKILLS_STATE" in
    stale|hand-edited|absent|unmanaged) VERDICT="drift" ;;
    unknown) [ "$VERDICT" = "drift" ] || VERDICT="skipped" ;;
esac

# --- Output ----------------------------------------------------------------
retired_quiet_clause() {
    if [ -n "$family_csv" ]; then
        printf 'retired marketplace surface pending uninstall (#662/#663): %s' "$family_csv"
    else
        printf 'retired marketplace clone pending removal (#662/#663)'
    fi
}

skipped_reason() {
    if [ "$CODEX_SKILLS_UNEXAMINED" -gt 0 ]; then
        printf 'Codex skills unexamined - %s' "$CODEX_SKILLS_EXPECTATION"
    elif [ "$AGY_SKILLS_STATE" = "unknown" ]; then
        printf 'Antigravity skills unknown - %s' "$AGY_SKILLS_REASON"
    elif [ "$QWEN_SKILLS_STATE" = "unknown" ]; then
        printf 'Qwen skills unknown - %s' "$QWEN_SKILLS_REASON"
    elif [ "$RETIRED" -eq 1 ] && [ "$CODEX_SKILLS_ORPHANED" -gt 0 ]; then
        printf 'retired marketplace surface and orphaned Codex skills'
    elif [ "$CODEX_SKILLS_ORPHANED" -gt 0 ]; then
        printf 'orphaned Codex skills'
    else
        printf 'retired marketplace surface'
    fi
}

if [ "$MODE" = "quiet" ]; then
    clauses=()
    if [ "$HELPERS_STALE" -gt 0 ]; then
        clauses+=("${HELPERS_STALE} helper(s) stale - run /cpp:update")
    fi
    if [ "$HELPERS_MISSING" -gt 0 ]; then
        clauses+=("${HELPERS_MISSING} helper(s) missing - run /cpp:update")
    fi
    if [ "$HELPERS_UNLINKED" -gt 0 ]; then
        clauses+=("${HELPERS_UNLINKED} helper(s) added to the checkout since the last install - run /cpp:update")
    fi
    if [ "$CODEX_SKILLS_STALE" -gt 0 ]; then
        clauses+=("${CODEX_SKILLS_STALE} Codex skill(s) stale - run codex-skill-sync.py --install")
    fi
    if [ "$CODEX_SKILLS_UNEXAMINED" -gt 0 ]; then
        clauses+=("${CODEX_SKILLS_UNEXAMINED} Codex skill(s) NOT checked (expectation ${CODEX_SKILLS_EXPECTATION}) - unchecked, not clean")
    fi
    if [ "$HELPERS_ORPHANED" -gt 0 ]; then
        clauses+=("${HELPERS_ORPHANED} installed helper(s) orphaned (no longer in the checkout)")
    fi
    if [ "$CODEX_SKILLS_ORPHANED" -gt 0 ]; then
        clauses+=("${CODEX_SKILLS_ORPHANED} Codex skill(s) orphaned (no longer shipped)")
    fi
    if [ "$CLAUDE_SKILLS_STALE" -gt 0 ]; then
        clauses+=("${CLAUDE_SKILLS_STALE} Claude skill(s) stale in ${CLAUDE_SKILLS_DIR} - re-install from the checkout")
    fi
    # THE SKIPPED (unmarked, never judged) COUNT, GATED NARROWLY (issue #1401).
    # Report mode and --json have always carried CLAUDE_SKILLS_SKIPPED; quiet
    # never has, so the SessionStart hook - the one surface that actually
    # reaches a human - said nothing about a population it deliberately never
    # judged. The obvious unconditional fix was measured to cry wolf: on the
    # reference host 0 packages are CPP-marked and 13 are skipped, none of
    # them CPP's business, and printing that every session start is exactly
    # the "standing line about someone else's content" failure that trains
    # people to stop reading the hook.
    #
    # So this fires ONLY when CPP already has a real stake in this install
    # root (CLAUDE_SKILLS_MANAGED > 0) AND the skipped count is a measured,
    # positive number - never on "?" (unmeasured, #1034's own UNKNOWN-is-not-
    # ZERO rule) and never on a host with zero managed packages, where the
    # skipped count describes content that is correctly none of CPP's
    # business. This needs no persisted state (the three candidates the nit
    # named all did) and stays silent on the reference host; it only speaks
    # where a user already has CPP packages here to read the context for.
    if [ "$CLAUDE_SKILLS_MANAGED" -gt 0 ]; then
        case "$CLAUDE_SKILLS_SKIPPED" in
            ""|*[!0-9]*|0) : ;;
            *) clauses+=("${CLAUDE_SKILLS_SKIPPED} other package(s) present in ${CLAUDE_SKILLS_DIR}, unmarked and never judged (informational)") ;;
        esac
    fi
    # AN UNANSWERED QUESTION REACHES THE QUIET SURFACE TOO. Report mode said
    # "NOT CHECKED" and quiet said nothing at all, so a host whose checker was
    # missing printed exactly what a clean host prints - the report-mode fix
    # applied to one surface and not the one that actually reaches a session
    # start (counter-model review).
    if [ "$CLAUDE_SKILLS_UNANSWERED" -eq 1 ]; then
        clauses+=("Claude skills at ${CLAUDE_SKILLS_DIR} NOT checked (${CLAUDE_SKILLS_UNAVAILABLE_REASON}) - unchecked, not clean")
    fi
    case "$PI_SKILLS_JSON" in
        *'"fidelity": "differs"'*|*'"fidelity": "unknown"'*|*'"fidelity": "refused"'*)
            clauses+=("pi file snapshot differs or is unexamined; runtime effectiveness unknown (P1-A1)") ;;
    esac
    case "$AGY_SKILLS_STATE" in
        stale|hand-edited|absent|unmanaged)
            clauses+=("Antigravity skills drift (${AGY_SKILLS_STATE}; ${AGY_SKILLS_CONFLICTS_COUNT} conflict(s)) - reconcile with cpp-host-update.py refresh") ;;
        unknown)
            clauses+=("Antigravity skills NOT checked (${AGY_SKILLS_REASON}) - unchecked, not clean") ;;
    esac
    case "$QWEN_SKILLS_STATE" in
        stale|hand-edited|absent|unmanaged)
            clauses+=("Qwen skills drift (${QWEN_SKILLS_STATE}; ${QWEN_SKILLS_CONFLICTS_COUNT} conflict(s)) - reconcile with cpp-host-update.py refresh") ;;
        unknown)
            clauses+=("Qwen skills NOT checked (${QWEN_SKILLS_REASON}) - unchecked, not clean") ;;
    esac
    if [ "$RETIRED" -eq 1 ]; then
        clauses+=("$(retired_quiet_clause)")
    fi
    if [ "${#clauses[@]}" -gt 0 ]; then
        joined="${clauses[0]}"
        for clause in "${clauses[@]:1}"; do
            joined="${joined}; ${clause}"
        done
        echo "CPP install: ${joined}"
    fi
    # The provenance line is SEPARATE and unconditional-on-its-own-verdict: the
    # helper prints nothing when the checkout is current, and a line when it is
    # not. Folding it into the clause list above would let a repo with no
    # install drift suppress the one fact that says every clause above was
    # measured against a stale reference (#1029).
    [ -n "$TOOLCHAIN_LINE" ] && echo "$TOOLCHAIN_LINE"
    exit 0
fi

json_escape() {
    # `tr` first for the record separators sed cannot see - see the twin in
    # toolchain-provenance.sh. Backslash before quote, or it doubles its own work.
    printf '%s' "$1" | tr '\n\r\t' '   ' |
        sed -e 's/\\/\\\\/g' -e 's/"/\\"/g' -e 's/[[:cntrl:]]/ /g'
}

if [ "$MODE" = "json" ]; then
    printf '{"verdict":"%s",' "$VERDICT"
    printf '"pi_skills":%s,"antigravity_skills":%s,"qwen_skills":%s,"coverage":"legacy installs plus pi file snapshot, Antigravity and Qwen Option B skills; runtime effectiveness unknown",' "$PI_SKILLS_JSON" "$AGY_SKILLS_JSON" "$QWEN_SKILLS_JSON"
    if [ "$VERDICT" = "skipped" ]; then
        printf '"reason":"%s",' "$(json_escape "$(skipped_reason)")"
    fi
    printf '"checkout":"%s","marketplace_clone":%s,"cache_families":[' \
        "$CHECKOUT" "$([ -d "$MKT" ] && echo true || echo false)"
    separator=""
    for family in "${FAMILIES[@]}"; do
        printf '%s"%s"' "$separator" "$(json_escape "$family")"
        separator=,
    done
    printf '],"helpers_current":%s,"helpers_stale":%s,"stale_helpers":[' \
        "$HELPERS_CURRENT" "$HELPERS_STALE"
    separator=""
    for helper in "${STALE_HELPERS[@]}"; do
        printf '%s"%s"' "$separator" "$(json_escape "$helper")"
        separator=,
    done
    printf '],"helpers_missing":%s,"helpers_missing_checked":%s,"missing_helpers":[' \
        "$HELPERS_MISSING" "$([ "$HELPERS_MISSING_CHECKED" -eq 1 ] && echo true || echo false)"
    separator=""
    for helper in "${MISSING_HELPERS[@]}"; do
        printf '%s"%s"' "$separator" "$(json_escape "$helper")"
        separator=,
    done
    # The orphan axis reaches the MACHINE surface too. An axis reported to a
    # human and absent from the JSON is consumable by nobody, which is the
    # "printed but never consulted" shape this repository treats as decoration.
    printf '],"helpers_orphaned":%s,"orphaned_helpers":[' "$HELPERS_ORPHANED"
    separator=""
    for helper in "${ORPHANED_HELPERS[@]}"; do
        printf '%s"%s"' "$separator" "$(json_escape "$helper")"
        separator=,
    done
    printf '],"helpers_unlinked":%s,"unlinked_helpers":[' "$HELPERS_UNLINKED"
    separator=""
    for helper in "${UNLINKED_HELPERS[@]}"; do
        printf '%s"%s"' "$separator" "$(json_escape "$helper")"
        separator=,
    done
    printf '],"split":%s,"codex_skills_checked":%s,"codex_skills_current":%s,' \
        "$([ "$SPLIT" -eq 1 ] && echo true || echo false)" \
        "$([ "$CODEX_SKILLS_CHECKED" -eq 1 ] && echo true || echo false)" \
        "$CODEX_SKILLS_CURRENT"
    printf '"codex_skills_stale":%s,"stale_codex_skills":[' "$CODEX_SKILLS_STALE"
    separator=""
    for skill in "${STALE_CODEX_SKILLS[@]}"; do
        printf '%s"%s"' "$separator" "$(json_escape "$skill")"
        separator=,
    done
    printf '],"codex_skills_orphaned":%s,"orphaned_codex_skills":[' "$CODEX_SKILLS_ORPHANED"
    separator=""
    for skill in "${ORPHANED_CODEX_SKILLS[@]}"; do
        printf '%s"%s"' "$separator" "$(json_escape "$skill")"
        separator=,
    done
    printf '],"codex_skills_unexamined":%s,"codex_skills_expectation":"%s' \
        "$CODEX_SKILLS_UNEXAMINED" "$(json_escape "$CODEX_SKILLS_EXPECTATION")"
    printf '","claude_skills_root":%s,"claude_skills_checked":%s,' \
        "$([ -n "$CLAUDE_SKILLS_DIR" ] && printf '"%s"' "$CLAUDE_SKILLS_DIR" || printf 'null')" \
        "$([ "$CLAUDE_SKILLS_CHECKED" -eq 1 ] && echo true || echo false)"
    printf '"claude_skills_managed":%s,"claude_skills_clean":%s,"claude_skills_stale":%s,"claude_skills_skipped":%s,"stale_claude_skills":[' \
        "$CLAUDE_SKILLS_MANAGED" "$CLAUDE_SKILLS_CLEAN" "$CLAUDE_SKILLS_STALE" \
        "$([ "$CLAUDE_SKILLS_SKIPPED" = "?" ] && echo null || echo "$CLAUDE_SKILLS_SKIPPED")"
    separator=""
    for skill in "${STALE_CLAUDE_SKILLS[@]}"; do
        printf '%s"%s"' "$separator" "$(json_escape "$skill")"
        separator=,
    done
    printf '],"toolchain_provenance":"%s","toolchain_behind":%s,' \
        "$TOOLCHAIN_VERDICT" \
        "$([ "$TOOLCHAIN_BEHIND" = "-" ] && printf 'null' || printf '%s' "$TOOLCHAIN_BEHIND")"
    # The gap's QUALIFICATION travels with it. `current, behind 0` against a
    # remote-tracking ref last refreshed months ago is not the same claim as
    # `current` against a fresh one, and a consumer given only the first two
    # fields cannot tell them apart.
    printf '"toolchain_upstream":%s,"toolchain_fetch_age_seconds":%s,"toolchain_fetch_age_source":%s}\n' \
        "$([ "$TOOLCHAIN_UPSTREAM" = "-" ] && printf 'null' || printf '"%s"' "$(json_escape "$TOOLCHAIN_UPSTREAM")")" \
        "$([ "$TOOLCHAIN_AGE" = "-" ] && printf 'null' || printf '%s' "$TOOLCHAIN_AGE")" \
        "$([ "$TOOLCHAIN_AGE_SOURCE" = "-" ] && printf 'null' || printf '"%s"' "$TOOLCHAIN_AGE_SOURCE")"
    exit 0
fi

echo "install-drift: checkout $CHECKOUT"
echo "  pi file snapshot   $PI_SKILLS_JSON"
echo "  host helpers       ${SCRIPTS_DIR:-<none>}"
echo "    ${HELPERS_CURRENT} current, ${HELPERS_STALE} stale, ${HELPERS_MISSING} missing, ${HELPERS_ORPHANED} orphaned, ${HELPERS_UNLINKED} unlinked"
if [ "${#STALE_HELPERS[@]}" -gt 0 ]; then
    echo ""
    echo "  Stale helpers: ${STALE_HELPERS[*]}"
fi
if [ "${#MISSING_HELPERS[@]}" -gt 0 ]; then
    echo ""
    echo "  Missing helpers: ${MISSING_HELPERS[*]}"
fi
if [ "${#ORPHANED_HELPERS[@]}" -gt 0 ]; then
    echo ""
    # NAMED, never merely counted. Over this install directory the two
    # candidate predicates both yield 91 entries and are DISJOINT on two
    # members, so anyone reconciling this axis by count passes with the
    # wrong set. The names are the only checkable output.
    echo "  Orphaned helpers (installed, no longer in the checkout): ${ORPHANED_HELPERS[*]}"
fi
if [ "${#UNLINKED_HELPERS[@]}" -gt 0 ]; then
    echo ""
    echo "  Unlinked helpers (in scripts/, not yet installed - run /cpp:update): ${UNLINKED_HELPERS[*]}"
fi
if [ "$HELPERS_MISSING_CHECKED" -eq 0 ]; then
    echo ""
    echo "  (missing-helper check unavailable: $HELPERS_MISSING_UNAVAILABLE_REASON)"
fi

echo ""
echo "  codex skills       ${CODEX_SKILLS_DIR:-<none>}"
if [ "$CODEX_SKILLS_UNEXAMINED" -gt 0 ]; then
    echo "    NOT CHECKED: ${CODEX_SKILLS_UNEXAMINED} CPP-generated skill(s) installed, expectation ${CODEX_SKILLS_EXPECTATION}"
    echo "    The expectation is generated from the checkout (issue #1670), not read from it."
    echo "    Unchecked is not clean."
elif [ "$CODEX_SKILLS_CHECKED" -eq 1 ]; then
    echo "    ${CODEX_SKILLS_CURRENT} current, ${CODEX_SKILLS_STALE} stale, ${CODEX_SKILLS_ORPHANED} orphaned"
    echo "    (compared against a fresh generation from the checkout, not its codex/skills/ tree)"
else
    echo "    not installed or empty - nothing to check (issue #823)"
fi
if [ "${#STALE_CODEX_SKILLS[@]}" -gt 0 ]; then
    echo ""
    echo "  Stale Codex skills: ${STALE_CODEX_SKILLS[*]}"
fi
if [ "${#ORPHANED_CODEX_SKILLS[@]}" -gt 0 ]; then
    echo ""
    echo "  Orphaned Codex skills (ours, no longer shipped - review before pruning):"
    echo "    ${ORPHANED_CODEX_SKILLS[*]}"
fi

echo ""
echo "  claude skills      ${CLAUDE_SKILLS_DIR:-<none>}"
if [ "$CLAUDE_SKILLS_CHECKED" -eq 1 ]; then
    echo "    ${CLAUDE_SKILLS_MANAGED} CPP-marked, ${CLAUDE_SKILLS_CLEAN} clean, ${CLAUDE_SKILLS_STALE} stale, ${CLAUDE_SKILLS_SKIPPED} skipped (unmarked, never judged)"
    if [ "$CLAUDE_SKILLS_MANAGED" -eq 0 ]; then
        echo "    (packages here carry no CPP metadata.source marker, so none is ours to judge -"
        echo "     a name that matches one of our packages is NOT the ownership test, issue #1029)"
    fi
else
    echo "    NOT CHECKED: ${CLAUDE_SKILLS_UNAVAILABLE_REASON:-unknown reason}"
    echo "    Unchecked is not clean - this root loads in EVERY project (issue #1029)."
fi
if [ "${#STALE_CLAUDE_SKILLS[@]}" -gt 0 ]; then
    echo ""
    echo "  Stale Claude skills: ${STALE_CLAUDE_SKILLS[*]}"
fi

echo ""
echo "  antigravity skills ${AGY_SKILLS_DIR:-<none>}"
case "$AGY_SKILLS_STATE" in
    current)
        echo "    current: ${AGY_SKILLS_EXPECTED} expected package(s), ${AGY_SKILLS_EXAMINED_MEMBERS}/${AGY_SKILLS_EXPECTED_MEMBERS} members verified (${AGY_SKILLS_REVISION:0:8})" ;;
    not-applicable)
        echo "    not installed or unselected (Option B loose skills root)" ;;
    unknown)
        echo "    UNKNOWN: ${AGY_SKILLS_REASON:-unknown reason} (unchecked, not clean)" ;;
    *)
        echo "    DRIFT (${AGY_SKILLS_STATE}): ${AGY_SKILLS_CONFLICTS_COUNT} conflict(s), expected ${AGY_SKILLS_EXPECTED} package(s), examined ${AGY_SKILLS_EXAMINED_MEMBERS}/${AGY_SKILLS_EXPECTED_MEMBERS} members"
        if [ -n "$AGY_SKILLS_CONFLICT_LINES" ]; then
            printf '%s\n' "$AGY_SKILLS_CONFLICT_LINES" | sed 's/^/      - /'
        fi ;;
esac

echo ""
echo "  qwen skills ${QWEN_SKILLS_DIR:-<none>}"
case "$QWEN_SKILLS_STATE" in
    current)
        echo "    current: ${QWEN_SKILLS_EXPECTED} expected package(s), ${QWEN_SKILLS_EXAMINED_MEMBERS}/${QWEN_SKILLS_EXPECTED_MEMBERS} members verified (${QWEN_SKILLS_REVISION:0:8})" ;;
    not-applicable)
        echo "    not installed or unselected (Option B loose skills root)" ;;
    unknown)
        echo "    UNKNOWN: ${QWEN_SKILLS_REASON:-unknown reason} (unchecked, not clean)" ;;
    *)
        echo "    DRIFT (${QWEN_SKILLS_STATE}): ${QWEN_SKILLS_CONFLICTS_COUNT} conflict(s), expected ${QWEN_SKILLS_EXPECTED} package(s), examined ${QWEN_SKILLS_EXAMINED_MEMBERS}/${QWEN_SKILLS_EXPECTED_MEMBERS} members"
        if [ -n "$QWEN_SKILLS_CONFLICT_LINES" ]; then
            printf '%s\n' "$QWEN_SKILLS_CONFLICT_LINES" | sed 's/^/      - /'
        fi ;;
esac

echo ""
echo "  checkout provenance"
case "$TOOLCHAIN_VERDICT" in
    current)
        echo "    current - every comparison above is against a checkout at its upstream tip"
        echo "    measured against ${TOOLCHAIN_UPSTREAM}, evidence ${TOOLCHAIN_AGE}s old (source: ${TOOLCHAIN_AGE_SOURCE})" ;;
    unavailable)
        echo "    NOT MEASURED - toolchain-provenance.sh is absent or produced nothing."
        echo "    Every verdict above compares against THIS checkout and cannot say how current it is." ;;
    unknown)
        echo "    unknown - the gap could not be measured. This is not a gap of zero (issue #1029)." ;;
    *)
        echo "    ${TOOLCHAIN_VERDICT} (behind ${TOOLCHAIN_BEHIND}) - the comparisons above are against a"
        echo "    checkout that is not at its upstream tip, so 'current' here means 'matches a stale"
        echo "    reference', which is what #1029 was filed about." ;;
esac

if [ "$RETIRED" -eq 1 ]; then
    echo ""
    echo "install-drift: retired CPP marketplace surface detected (issue #662)"
    if [ -d "$MKT" ]; then
        echo "  marketplace clone  $MKT (retired)"
    fi
    if [ "${#FAMILIES[@]}" -gt 0 ]; then
        echo "  plugin cache       $CACHE (retired)"
        echo "  installed families ${FAMILIES[*]}"
        echo ""
        echo "Migration: uninstall each cached family; for example:"
        for family in "${FAMILIES[@]}"; do
            echo "  /plugin uninstall ${family}@cpp"
        done
    fi
    echo "The tiered symlink command surface returns as canonical in issue #663."
fi

echo ""
if [ "$SPLIT" -eq 1 ]; then
    echo "SPLIT INSTALL: helpers match the checkout, but retired marketplace state remains."
    echo "The helper and command halves came from independent install lanes (issue #622)."
    echo ""
fi

case "$VERDICT" in
    drift)
        if [ "$HELPERS_STALE" -gt 0 ] || [ "$HELPERS_MISSING" -gt 0 ]; then
            echo "Reconcile stale or missing helpers with /cpp:update."
        fi
        if [ "$CODEX_SKILLS_STALE" -gt 0 ]; then
            echo "Reconcile stale Codex skills with codex-skill-sync.py --install."
        fi
        if [ "$CLAUDE_SKILLS_STALE" -gt 0 ]; then
            echo "Reconcile stale Claude skills by re-installing them from ${CHECKOUT}/.claude/skills."
        fi
        case "$AGY_SKILLS_STATE" in
            stale|hand-edited|absent|unmanaged)
                echo "Reconcile Antigravity skills with scripts/cpp-host-update.py refresh --source-root ${CHECKOUT} --select antigravity." ;;
        esac
        case "$QWEN_SKILLS_STATE" in
            stale|hand-edited|absent|unmanaged)
                echo "Reconcile Qwen skills with scripts/cpp-host-update.py refresh --source-root ${CHECKOUT} --select qwen." ;;
        esac
        echo "INSTALL_DRIFT: drift" ;;
    ok)
        # NAME ONLY WHAT WAS ACTUALLY COMPARED. "CPP-marked Claude skills match"
        # is vacuously true of zero packages, and a success line that claims more
        # than its input population supports is the detector-contract failure this
        # repository gates on elsewhere.
        ok_subjects="installed helpers and Codex skills"
        # An orphan does not make this `drift` (the Codex arm treats its own
        # the same way), but the success sentence must not imply it found
        # nothing when it named something. Say it on the ok path too.
        if [ "$HELPERS_ORPHANED" -gt 0 ]; then
            ok_subjects="$ok_subjects (with ${HELPERS_ORPHANED} orphaned helper(s) named above)"
        fi
        if [ "$HELPERS_UNLINKED" -gt 0 ]; then
            ok_subjects="$ok_subjects (with ${HELPERS_UNLINKED} unlinked helper(s) named above)"
        fi
        if [ "$CLAUDE_SKILLS_MANAGED" -gt 0 ]; then
            ok_subjects="$ok_subjects and ${CLAUDE_SKILLS_MANAGED} CPP-marked Claude skill(s)"
        fi
        if [ "$AGY_SKILLS_STATE" = "current" ]; then
            ok_subjects="$ok_subjects and ${AGY_SKILLS_EXPECTED} Antigravity skill(s)"
        fi
        if [ "$QWEN_SKILLS_STATE" = "current" ]; then
            ok_subjects="$ok_subjects and ${QWEN_SKILLS_EXPECTED} Qwen skill(s)"
        fi
        echo "install-drift: $ok_subjects match the checkout."
        if [ "$CLAUDE_SKILLS_UNANSWERED" -eq 1 ]; then
            echo "  NOT included in that statement: ${CLAUDE_SKILLS_DIR} (${CLAUDE_SKILLS_UNAVAILABLE_REASON})."
        fi
        echo "INSTALL_DRIFT: ok" ;;
    skipped)
        echo "INSTALL_DRIFT: skipped" ;;
esac
exit 0
