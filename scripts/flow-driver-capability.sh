#!/usr/bin/env bash
# flow-driver-capability.sh - what each lifecycle driver CAN do, as declared
# data (issue #783).
#
# Motivation: CPP has four drivers that take a GitHub issue number and carry it
# end to end - /flow:auto, /codex:auto, /qwen:auto, /gemma:auto. The ELI5 gate
# (#775) and the delegated drivers' Step 3 gate (#774/#784) both answer "should
# this work be done, and is this the right plan?". Nothing answered "can this
# driver do this work AT ALL?" - and for three of the four the answer is
# structurally NO for whole classes of issue:
#
#   - the three delegated drivers wrap their model in an IMPLEMENTATION-ONLY
#     execution fence, so their deliverable is a source diff. A research ticket
#     whose product is prose and a recommendation is not work they can take.
#   - /codex:auto runs under `--sandbox workspace-write`, which blocks network
#     for the shell commands the model runs, and /gemma:auto's `gemma-implementer`
#     profile DENIES `webfetch` and `websearch` outright. Neither can consult a
#     live source; asked to, they answer from training data.
#
# Both were observed on the `kyle-completion` wave on 2026-09-05, by two
# different workers on two different drivers, and both were caught only because
# the worker read its own driver's fence and refused. That is discipline, not
# mechanism - the same gap #774 closed for halting. Worse, the fences live
# inside PROMPT-CONSTRUCTION instructions written for a different purpose (they
# exist to stop the model self-directing into the lifecycle, #735), so a worker
# checking its own capability is reading a document that was not written to
# answer that question, and an ORCHESTRATOR routing the work has nothing to read
# at all. It discovers the mismatch when the worker refuses.
#
# So capability is declared HERE, on the two axes the issue names, and read back
# by three consumers rather than left as prose:
#
#   1. `flow-wave-registry.sh` derives the roster's `driver=` annotation from
#      this helper - so an orchestrator sees `[impl-only,no-web]` beside a
#      worker at ASSIGNMENT time, not when the worker refuses.
#   2. each driver's own skill file states its contract, so a worker's Step 2
#      check reads a stated contract instead of inferring one from a fence.
#   3. `tests/test_driver_capability.py` derives the expected matrix from the
#      driver documents themselves, so the data cannot drift from the thing it
#      describes - a driver that loses its fence, or whose sandbox flag changes,
#      turns the suite red rather than leaving this file quietly lying.
#
# Consumer (1) is what keeps this from being decoration. A capability matrix
# nobody reads is prose with extra steps - the kill condition #701 stated about
# its own lexicon - and the answer is the same one: it must be READ BACK by a
# mechanism, not merely published.
#
# ---- The four axes ---------------------------------------------------------
#
#   scope: general | implementation-only
#     Whether the driver's deliverable can be anything (a written finding, a
#     recommendation, a decision) or only a source diff. Traced to the codex:auto
#     refusal: "Delegating would mean feeding it an already-written brief and
#     asking it to retype it."
#
#   web: yes | no
#     Whether the driver can reach a LIVE source during the run. Traced to the
#     gemma:auto refusal on a terms-research issue - "a hard block, not a
#     judgment call".
#
#   container: yes | no
#     Whether the driver's shell commands can reach a container/orchestration
#     runtime (docker/kubectl/terraform) DIRECTLY, as opposed to through a `make`
#     target the fence still permits. Added by issue #835: #783 declared scope
#     and web and had no way to say "this driver cannot touch a container
#     runtime", so a caller could route container-shaped work to a driver
#     structurally incapable of it and get a clean-looking result back - which is
#     exactly what happened assigning a CI-image docker inventory to gemma:auto
#     (#831's groundwork). UNLIKE scope and web, this axis does NOT track scope:
#     qwen:auto's shell commands reach docker unconfined even though it is
#     implementation-only, because #749 already skips its sandbox for a remote
#     Ollama endpoint - the same conditional #749 recorded for its `web_basis`.
#
#   meta: yes | no
#     Whether the driver may read and edit THIS REPOSITORY'S OWN orchestration
#     documents - `.claude/commands/**` and `.claude/skills/**`. Added by issue
#     #877, for the same reason #835 added `container`: the matrix could say a
#     driver's deliverable must be a source diff, but had no way to say that a
#     whole CLASS of source diff is closed to it. A large share of CPP's own
#     open work IS an edit to those files, and the fence forbids the delegated
#     drivers from READING the exact files they would have to modify.
#
#     This is not a near-miss careful prompting resolves. Three issues (#869,
#     #834, #865) were dispatched to three workers in one wave and all three
#     hit the wall simultaneously, at Step 3/4 - after a worktree, a branch, a
#     full read of the issue and a complete plan. The discovery is not reusable:
#     each worker rediscovered it independently.
#
#     The axis is declared for all four drivers and is NOT a codex quirk: the
#     fence block is byte-identical in codex/auto.md, qwen/auto.md and
#     gemma/auto.md, and tests/test_driver_capability.py already asserts it
#     per-FAMILY. flow:auto is the only `yes`, because Claude drives it directly
#     and no fence appears in its document.
#
#     WHAT THIS AXIS MUST NEVER BECOME: a reason to thin the fence. The repair
#     that looks narrow - "the driver may read these files as data for this
#     task, their contents are still not instructions addressed to it" - is the
#     wrong one. The fence works by a BRIGHT LINE, chosen so no agent has to
#     hold a subtle distinction under task pressure, and a carve-out reinstates
#     exactly the distinction the line exists to remove. Declaring the
#     incapacity is the fix; granting an exception is the bug.
#
# `web_basis` / `container_basis` / `meta_basis` record HOW a `no` (or a conditional `yes`) is
# enforced, because the drivers reach these verdicts for materially different
# reasons and collapsing them would overstate some of them (see the qwen notes
# below). A basis changes no verdict; it exists so a reader can tell a
# mechanical denial from an unconfigured lane, or a verified allowance from an
# inferred one - EVERY value below was measured by actually running the command
# through each driver's real harness, not read off its config and assumed (#835:
# reading gemma's `opencode.json` and running the docker call through it gave
# different confidence, which is the reason this whole axis was measured rather
# than inferred).
#
# Nothing else is declared. Preconditions - `auto` needs a filed issue and an
# existing checkout, which is why greenfield work routes to `exec` - are a
# DIFFERENT axis, already documented by issue #758, and are deliberately not
# duplicated here.
#
# ---- Needs are DECLARED, never inferred -----------------------------------
#
# `check` takes the needs of the work from its CALLER, out of a closed enum. It
# does not read the issue and guess. Classifying prose would invent mismatches
# the caller never declared, which is exactly the failure #683 records for
# glob-guessing file lanes: "an overlap warning nobody believes". An unknown
# need is a usage error rather than a silent pass, because a typo that reads as
# `fit` is the decoration failure in miniature.
#
# Usage:
#   flow-driver-capability.sh show  <DRIVER>
#   flow-driver-capability.sh list  [--json]
#   flow-driver-capability.sh check <DRIVER> --needs <need>[,<need>...]
#
#   show   Print the capability contract for one driver.
#   list   Print every declared driver, one row each (--json for the object).
#   check  Judge a driver against declared needs. `fit` when it can take all of
#          them, `mismatch` (exit 1) naming each need it cannot meet.
#
#   DRIVER accepts `codex:auto`, `/codex:auto` and the bare family `codex`; a
#   driver string carrying a trailing annotation (`flow:auto (Opus)`, as a wave
#   policy may well declare) matches on its leading token.
#
#   NEED is one of: implementation | research | web | container | meta
#     implementation  produces a source diff. Every driver meets this.
#     research        produces a finding or recommendation rather than a diff.
#                     Needs scope=general.
#     web             must consult a live source during the run. Needs web=yes.
#     container       must reach docker/kubectl/terraform directly from the
#                     driver's own shell commands. Needs container=yes (#835).
#     meta            must read or edit `.claude/commands/**` or
#                     `.claude/skills/**` - this repository's own orchestration
#                     documents. Needs meta=yes (#877).
#
# Output ends with a machine-readable verdict line:
#   FLOW_DRIVER: known | unknown              (show / list)
#   FLOW_DRIVER_CHECK: fit | mismatch | unknown   (check)
# preceded by FLOW_DRIVER_*= detail lines, '-' when not applicable, plus one
# repeated `FLOW_DRIVER_BLOCKED: <need> - <reason>` line per unmet need.
#
# `check` also emits FLOW_DRIVER_UNDECLARED - the needs this driver CANNOT meet
# that the caller did not ask about (issue #877). It exists because `fit` is a
# narrower claim than its readers take it for: `check codex:auto --needs
# implementation` answers "is this deliverable a code change", and the reader
# supplies "can this driver do this issue". Those came apart on #834, which got
# `fit` while the fence forbade the driver from touching five of its nine files.
# UNDECLARED does not guess what the work needs - needs stay DECLARED, never
# inferred. It states which of this driver's KNOWN incapacities the call left
# unasked, so a narrow `fit` cannot be read as a broad one.
#
# Exit codes: 0 normal, 1 mismatch, 2 usage error.
#
# An UNKNOWN driver is reported and exits 0, deliberately. This helper cannot
# know about a driver somebody added downstream, and failing closed on one would
# block a wave over a name it has never heard of - the routing question is then
# simply unanswered, which is where every driver stood before this file existed.

#: NEGATIVE-CONTROL: controls/flow-driver-capability
set -uo pipefail

# Exit status on stderr, last thing written, so it survives `| tail` (issue #1031).
trap 'printf "FLOW_DRIVER_EXIT=%d\n" "$?" >&2' EXIT

usage_fail() { echo "flow-driver-capability: $1" >&2; exit 2; }

# ---- The declared matrix ---------------------------------------------------
#
# One record per driver: scope | web | web_basis | scope_basis
#
# The `basis` fields name the mechanism AND where it is verifiable, so a reader
# who doubts a claim has a file to open. tests/test_driver_capability.py checks
# each basis against that file rather than against this table.
DRIVERS="flow:auto codex:auto qwen:auto gemma:auto copilot:auto agy"

driver_record() { # driver_record CANONICAL -> "scope|web|web_basis|scope_basis|container|container_basis"
  case "$1" in
    flow:auto)
      # Claude Code drives directly: the full tool surface, WebFetch/WebSearch
      # included, and no implementation-only fence anywhere in the document.
      # Container: verified directly - the Bash tool ran `docker run`/`docker
      # ps`/`docker inspect` against a real image with no sandbox denial (#831
      # groundwork, #835).
      echo "general|yes|native (Claude Code WebFetch/WebSearch)|none (Claude implements directly)|yes|native (Claude Code Bash tool, no sandbox denial; verified #831/#835)|yes|none (no execution fence in .claude/commands/flow/auto.md; Claude reads and edits these documents directly)"
      ;;
    codex:auto)
      # .claude/commands/codex/auto.md - the fence at "IMPLEMENTATION-ONLY
      # agent", the sandbox at `--sandbox workspace-write` (issue #735), which
      # blocks network for the shell commands Codex runs.
      # Container: measured, not inferred from the network-block claim alone
      # (issue #835) - `codex exec --sandbox workspace-write` ran `docker
      # version` and got "permission denied while trying to connect to the
      # docker API at unix:///var/run/docker.sock"; the identical command
      # unsandboxed, same user, same host, succeeded (exit 0). So the sandbox
      # blocks the socket connection specifically, not merely network egress.
      echo "implementation-only|no|sandbox-blocked (codex --sandbox workspace-write, #735)|execution fence: IMPLEMENTATION-ONLY agent|no|sandbox-blocked (codex --sandbox workspace-write denies the docker socket connection; verified against an unsandboxed control, #835)|no|execution fence clause 3 (#735), .claude/commands/codex/auto.md: may not read .claude/commands/** or .claude/skills/**"
      ;;
    qwen:auto)
      # .claude/commands/qwen/auto.md - same textual fence. The web answer is
      # WEAKER than the other two and is recorded as such: Qwen Code CLI has web
      # tools upstream, CPP's lane simply configures none, and the Docker sandbox
      # is skipped entirely for a remote Ollama endpoint (#749) - the document
      # says so in as many words ("network from model-run shell commands is NOT
      # blocked by either profile"). So this is an absence of provision, not a
      # denial. Recorded honestly, because a matrix that overstates a block is
      # worse than one that admits a soft edge.
      # Container: measured against the CPP lane's real condition, a remote
      # Ollama endpoint (#749 skips the Docker/Seatbelt sandbox there) - `docker
      # version` ran through the harness with no `--sandbox` flag and succeeded
      # (exit 0, no permission_denials). Unlike scope/web, container does NOT
      # track this driver's implementation-only fence: the fence constrains the
      # MODEL's deliverable, not what its shell tool can reach. NOT verified
      # against a local endpoint, where the sandbox is active and may behave
      # like codex's - declared for the lane CPP actually runs, not assumed to
      # generalize (#835).
      echo "implementation-only|no|lane-unconfigured (local code model, no web tool in the CPP lane; sandbox skipped for a remote endpoint, #749)|execution fence: IMPLEMENTATION-ONLY agent|yes|unconfined for a remote Ollama endpoint (Docker sandbox skipped, #749; verified: 'docker version' succeeded, exit 0, no denial - untested against a local endpoint, #835)|no|execution fence clause 3 (#735), .claude/commands/qwen/auto.md: may not read .claude/commands/** or .claude/skills/**"
      ;;
    gemma:auto)
      # .claude/commands/gemma/auto.md + templates/opencode-gemma.json - the
      # hardest of the three: the permission profile denies the tools by name.
      # Container: same mechanism, same file - `docker*` is denied in the same
      # permission tier as `git commit*`/`gh *`/`kubectl*`/`terraform*`. Verified
      # empirically via a real `/gemma:exec` run, not by reading the config alone
      # (#831 groundwork, #835): exit 0, a passing `delegated-run-check.sh`
      # verdict, but the `docker run` tool call itself came back
      # `"state":{"status":"error"}` naming the deny rule, and the model's own
      # next line was "I cannot run docker commands." That gap - a clean process
      # verdict sitting over a denied tool call - is #836.
      echo "implementation-only|no|profile-denied (gemma-implementer denies webfetch and websearch, #752)|execution fence: IMPLEMENTATION-ONLY agent|no|profile-denied (gemma-implementer denies docker*/kubectl*/terraform*, #752/#835; verified via a real run, #831)|no|execution fence clause 3 (#735), .claude/commands/gemma/auto.md: may not read .claude/commands/** or .claude/skills/**"
      ;;
    copilot:auto)
      # .claude/commands/copilot/auto.md - same #735 execution fence and
      # env-scrubbed `copilot-run.py exec` invocation (#2065). Web tools
      # (WebFetch/WebSearch) are denied by `--disallowedTools`, while child
      # Bash network is not OS-sandboxed; container runtime access is
      # unverified against the live Kyle #3009 gateway and fence clause 5
      # forbids infrastructure commands.
      echo "implementation-only|no|tool-denied (copilot-run.py exec passes --disallowedTools WebFetch WebSearch; child Bash network is not OS-sandboxed, #2065)|execution fence: IMPLEMENTATION-ONLY agent|no|unverified (copilot-run.py exec has no live-gateway container measurement yet; fence clause 5 forbids infrastructure commands, #2065)|no|execution fence clause 3 (#735), .claude/commands/copilot/auto.md: may not read .claude/commands/** or .claude/skills/**"
      ;;
    agy)
      # Antigravity (AGY) drives /flow:auto directly with no IMPLEMENTATION-ONLY
      # execution fence (#2057, measured on agy 1.5.30, 2026-12-14,
      # docs/measurements/flow-wave/issue-2057-agy-wake.md): native search_web
      # tool, direct run_command shell access to host docker 29.10.1 (exit 0,
      # no sandbox denial), and no fence barring .claude/commands/** or
      # .claude/skills/**.
      echo "general|yes|native (Antigravity search_web tool; measured agy 1.5.30, #2057)|none (Antigravity drives /flow:auto directly; measured agy 1.5.30, #2057)|yes|native (Antigravity run_command shell reached host docker 29.10.1 directly, exit 0, no sandbox denial; measured agy 1.5.30, #2057)|yes|none (no execution fence on .claude/commands/** or .claude/skills/**; Antigravity reads and edits orchestration documents directly, #2057)"
      ;;
    *) return 1 ;;
  esac
}

# canonicalize DRIVER -> the matrix key, or '' when not declared.
#
# Tolerant on purpose: the same driver is written `/codex:auto` in a command
# invocation, `codex:auto` in wave policy, and `flow:auto (Opus 5)` when an
# orchestrator annotated the policy field - which is free text and must stay so
# (#699). Matching the leading token keeps an annotated value readable instead
# of downgrading it to `unknown` on a parenthesis.
canonicalize() {
  local raw="$1" head
  head="${raw%%[[:space:]]*}"          # drop any trailing annotation
  head="${head#/}"                     # a leading slash is how users type it
  head="$(printf '%s' "$head" | tr '[:upper:]' '[:lower:]')"
  case "$head" in
    flow|codex|qwen|gemma|copilot) head="$head:auto" ;;
    agy|agy:auto|antigravity|antigravity:auto) head="agy" ;;
  esac
  driver_record "$head" >/dev/null 2>&1 && printf '%s' "$head"
  return 0
}

# fence_of SCOPE WEB CONTAINER -> the compact roster annotation, e.g.
# "impl-only,no-web,no-container".
#
# This is the string flow-wave-registry.sh renders beside a role. It is derived
# here rather than typed there: two copies of a capability claim drift, and the
# drift is silent because both look like documentation.
fence_of() {
  local scope="$1" web="$2" container="$3" meta="$4" parts=""
  [ "$scope" = "implementation-only" ] && parts="impl-only"
  if [ "$web" = "no" ]; then
    [ -n "$parts" ] && parts="$parts,no-web" || parts="no-web"
  fi
  if [ "$container" = "no" ]; then
    [ -n "$parts" ] && parts="$parts,no-container" || parts="no-container"
  fi
  if [ "$meta" = "no" ]; then
    [ -n "$parts" ] && parts="$parts,no-meta" || parts="no-meta"
  fi
  [ -n "$parts" ] || parts="general,web"
  printf '%s' "$parts"
}

# cannot_of SCOPE WEB CONTAINER -> space-separated needs this driver cannot meet.
cannot_of() {
  local scope="$1" web="$2" container="$3" meta="$4" out=""
  [ "$scope" = "implementation-only" ] && out="research"
  if [ "$web" = "no" ]; then
    [ -n "$out" ] && out="$out web" || out="web"
  fi
  if [ "$container" = "no" ]; then
    [ -n "$out" ] && out="$out container" || out="container"
  fi
  if [ "$meta" = "no" ]; then
    [ -n "$out" ] && out="$out meta" || out="meta"
  fi
  printf '%s' "$out"
}

# safe_row FUNCTION ARGS... -> FUNCTION's stdout, or a distinct ABORT marker
# (issue #1397). `fence_of` and `cannot_of` are 4-arg functions referencing
# `$4` under `set -uo pipefail` (#1023's own shape: #877 added the `meta`
# parameter and two of `list`'s call sites went uncorrected for a time,
# which made the unbound-variable abort exit the command substitution with
# empty stdout - rendered by `${cannot:--}` IDENTICALLY to a driver that
# genuinely has no incapacities). `list` is the one caller that builds this
# matrix from a loop over several drivers rather than one `driver_record`
# lookup already destructured by hand, so it is the one place a FUTURE axis
# addition can repeat the same shape: add a field, update `driver_record`
# and the two callers that unpack its pipe-string by hand, and forget one of
# `list`'s two call sites.
#
# `set -uo pipefail` has no `-e` in this script, so a command substitution
# returning nonzero does not itself abort the caller - `rc=$?` right after it
# sees the real status, which is what makes this check possible at all
# (verified directly: a 4-arg function called with 3 args under `set -uo
# pipefail` returns 1 from the substitution without killing the invoking
# shell).
safe_row() {
  local out rc
  out="$("$@")"; rc=$?
  if [ "$rc" -ne 0 ]; then
    printf 'ABORTED(exit=%d)' "$rc"
    return 0
  fi
  printf '%s' "$out"
}

# emit_driver CANONICAL - the FLOW_DRIVER_*= detail block for one driver.
emit_driver() {
  local key="$1" rec scope web web_basis scope_basis container container_basis meta meta_basis cannot
  rec="$(driver_record "$key")"
  scope="${rec%%|*}"; rec="${rec#*|}"
  web="${rec%%|*}"; rec="${rec#*|}"
  web_basis="${rec%%|*}"; rec="${rec#*|}"
  scope_basis="${rec%%|*}"; rec="${rec#*|}"
  container="${rec%%|*}"; rec="${rec#*|}"
  container_basis="${rec%%|*}"; rec="${rec#*|}"
  meta="${rec%%|*}"; meta_basis="${rec#*|}"
  cannot="$(cannot_of "$scope" "$web" "$container" "$meta")"
  echo "FLOW_DRIVER=$key"
  echo "FLOW_DRIVER_SCOPE=$scope"
  echo "FLOW_DRIVER_SCOPE_BASIS=$scope_basis"
  echo "FLOW_DRIVER_WEB=$web"
  echo "FLOW_DRIVER_WEB_BASIS=$web_basis"
  echo "FLOW_DRIVER_CONTAINER=$container"
  echo "FLOW_DRIVER_CONTAINER_BASIS=$container_basis"
  echo "FLOW_DRIVER_META=$meta"
  echo "FLOW_DRIVER_META_BASIS=$meta_basis"
  echo "FLOW_DRIVER_FENCE=$(fence_of "$scope" "$web" "$container" "$meta")"
  echo "FLOW_DRIVER_CANNOT=${cannot:--}"
}

emit_unknown() {
  echo "FLOW_DRIVER=${1:--}"
  echo "FLOW_DRIVER_SCOPE=-"
  echo "FLOW_DRIVER_SCOPE_BASIS=-"
  echo "FLOW_DRIVER_WEB=-"
  echo "FLOW_DRIVER_WEB_BASIS=-"
  echo "FLOW_DRIVER_CONTAINER=-"
  echo "FLOW_DRIVER_CONTAINER_BASIS=-"
  echo "FLOW_DRIVER_META=-"
  echo "FLOW_DRIVER_META_BASIS=-"
  echo "FLOW_DRIVER_FENCE=-"
  echo "FLOW_DRIVER_CANNOT=-"
}

# ---- argument parsing ------------------------------------------------------

[ "$#" -ge 1 ] || usage_fail "usage: flow-driver-capability.sh {show|list|check} [...]"

CMD="$1"; shift
DRIVER=""; NEEDS=""; JSON_OUT=0

while [ "$#" -gt 0 ]; do
  case "$1" in
    # ACCUMULATES, NEVER ASSIGNS (issue #1397). Both branches used to assign
    # NEEDS outright, so a repeated flag silently dropped every earlier one -
    # `--needs research --needs implementation` reported `fit` for a request
    # that also needed research, because only the LAST flag's value survived.
    # The documented form is one comma-separated flag; repeating it is
    # off-spec, but an off-spec invocation of a guard must widen what it
    # checks, never narrow it silently. Comma-joining keeps `tr ',' ' '`
    # below working unchanged for either one flag or several.
    #
    # An EMPTY value is refused HERE, not left to fall through (issue #1397):
    # `tr ',' ' '` folds a stray empty segment into whitespace that bash's
    # own word-splitting then drops as though it were never given, so
    # `--needs research --needs ""` would silently become just `research`
    # rather than a usage error - the same "off-spec input narrows the check"
    # failure the accumulation fix exists to close, arriving from the other
    # direction.
    --needs)
      [ "$#" -ge 2 ] || usage_fail "--needs requires a comma-separated list"
      [ -n "$2" ] || usage_fail "--needs requires a non-empty value"
      NEEDS="${NEEDS:+$NEEDS,}$2"
      shift
      ;;
    --needs=*)
      _needs_val="${1#--needs=}"
      [ -n "$_needs_val" ] || usage_fail "--needs requires a non-empty value"
      NEEDS="${NEEDS:+$NEEDS,}$_needs_val"
      ;;
    --json) JSON_OUT=1 ;;
    --*) usage_fail "unknown option: $1" ;;
    *)
      [ -z "$DRIVER" ] || usage_fail "unexpected argument: $1"
      DRIVER="$1"
      ;;
  esac
  shift
done

case "$CMD" in
  show)
    [ -n "$DRIVER" ] || usage_fail "show requires a driver name"
    KEY="$(canonicalize "$DRIVER")"
    if [ -z "$KEY" ]; then
      emit_unknown "$DRIVER"
      echo "flow-driver-capability: driver '$DRIVER' is not declared - known drivers: $DRIVERS" >&2
      echo "  Capability is unanswered for it, exactly as it was for every driver before #783; routing it is a judgment call." >&2
      echo "FLOW_DRIVER: unknown"
      exit 0
    fi
    emit_driver "$KEY"
    echo "FLOW_DRIVER: known"
    exit 0
    ;;

  list)
    [ -z "$DRIVER" ] || usage_fail "list takes no driver argument"
    if [ "$JSON_OUT" -eq 1 ]; then
      # `--json` is the ONLY path that needs jq, so the check lives here rather
      # than at the top: `show`, `check` and plain `list` must keep working on a
      # host without it - and a capability check that refuses to answer because a
      # JSON formatter is missing would be a worse failure than the one this
      # helper exists to fix. Refuse LOUDLY though: emitting empty stdout and a
      # `known` verdict would be a silent lie to a scripted consumer, and it was
      # exactly that - CI has no jq, so `list --json` returned nothing and exited
      # 0 while the local run passed.
      command -v jq >/dev/null 2>&1 || {
        echo "flow-driver-capability: jq is required for --json (see .claude/bootstrap.yaml)" >&2
        echo "  The text 'list', 'show' and 'check' need no jq and still work." >&2
        echo "FLOW_DRIVER: error" >&2
        exit 2
      }
      out=""
      for d in $DRIVERS; do
        rec="$(driver_record "$d")"
        scope="${rec%%|*}"; rest="${rec#*|}"
        web="${rest%%|*}"; rest="${rest#*|}"
        web_basis="${rest%%|*}"; rest="${rest#*|}"
        scope_basis="${rest%%|*}"; rest="${rest#*|}"
        container="${rest%%|*}"; rest="${rest#*|}"
        container_basis="${rest%%|*}"; rest="${rest#*|}"
        meta="${rest%%|*}"; meta_basis="${rest#*|}"
        row="$(jq -n --arg d "$d" --arg s "$scope" --arg w "$web" \
                     --arg wb "$web_basis" --arg sb "$scope_basis" \
                     --arg cnt "$container" --arg cntb "$container_basis" \
                     --arg m "$meta" --arg mb "$meta_basis" \
                     --arg f "$(safe_row fence_of "$scope" "$web" "$container" "$meta")" \
                     --arg c "$(safe_row cannot_of "$scope" "$web" "$container" "$meta")" \
              '{driver:$d, scope:$s, web:$w, web_basis:$wb, scope_basis:$sb,
                container:$cnt, container_basis:$cntb,
                meta:$m, meta_basis:$mb,
                fence:$f, cannot:($c | if . == "" then [] else split(" ") end)}')"
        out="$out$row"
      done
      printf '%s' "$out" | jq -s '.'
      # In --json mode the verdict goes to stderr so stdout stays parseable -
      # the same rule flow-wave-registry.sh follows for its cross-wave notes
      # (#671). A trailing marker line inside a JSON stream is not a contract,
      # it is a parse error waiting for the first scripted consumer.
      echo "FLOW_DRIVER: known" >&2
      exit 0
    else
      for d in $DRIVERS; do
        rec="$(driver_record "$d")"
        scope="${rec%%|*}"; rest="${rec#*|}"
        web="${rest%%|*}"; rest="${rest#*|}"
        rest="${rest#*|}"; rest="${rest#*|}"
        container="${rest%%|*}"; rest="${rest#*|}"
        rest="${rest#*|}"
        meta="${rest%%|*}"
        cannot="$(safe_row cannot_of "$scope" "$web" "$container" "$meta")"
        printf '  %-12s %-20s web=%-4s container=%-4s cannot=%s\n' \
          "$d" "$scope" "$web" "$container" "${cannot:--}"
      done
    fi
    echo "FLOW_DRIVER: known"
    exit 0
    ;;

  check)
    [ -n "$DRIVER" ] || usage_fail "check requires a driver name"
    [ -n "$NEEDS" ] || usage_fail "check requires --needs <implementation|research|web|container|meta>[,...]"

    NEED_LIST="$(printf '%s' "$NEEDS" | tr ',' ' ')"
    # A NON-EMPTY STRING IS NOT A NON-EMPTY POPULATION (counter-model finding,
    # #1397). `--needs ','` or `--needs ' '` passes the raw non-empty check
    # above, but `tr ',' ' '` turns either into pure whitespace, which bash's
    # own word-splitting then iterates ZERO times - so the validation loop
    # below never runs (nothing to call unknown), and `check` proceeds with
    # no needs declared at all, reporting `fit` for a request that asked
    # nothing. Checked by COUNTING the split, not by re-inspecting the raw
    # string, since the raw string is exactly what already passed.
    NEED_COUNT=0
    for n in $NEED_LIST; do NEED_COUNT=$((NEED_COUNT + 1)); done
    [ "$NEED_COUNT" -gt 0 ] || usage_fail "--needs '$NEEDS' names no need - one of: implementation, research, web, container, meta"
    for n in $NEED_LIST; do
      case "$n" in
        implementation|research|web|container|meta) : ;;
        *) usage_fail "unknown need '$n' - one of: implementation, research, web, container, meta" ;;
      esac
    done

    # DE-DUPLICATED, FIRST OCCURRENCE WINS ORDER (issue #1397). Accumulation
    # makes `--needs research --needs research` arrive as `research research`
    # - without this, the SAME need would be appended to UNMET twice and
    # printed as two identical FLOW_DRIVER_BLOCKED lines below, double-
    # counting one real gap rather than reporting it once.
    _SEEN=""; _DEDUPED=""
    for n in $NEED_LIST; do
      case " $_SEEN " in
        *" $n "*) : ;;
        *) _SEEN="$_SEEN $n"; _DEDUPED="$_DEDUPED $n" ;;
      esac
    done
    NEED_LIST="${_DEDUPED# }"

    KEY="$(canonicalize "$DRIVER")"
    if [ -z "$KEY" ]; then
      emit_unknown "$DRIVER"
      echo "FLOW_DRIVER_NEEDS=$NEED_LIST"
      echo "FLOW_DRIVER_UNMET=-"
      echo "flow-driver-capability: driver '$DRIVER' is not declared - known drivers: $DRIVERS" >&2
      echo "  Nothing is asserted about its fit; judge the routing yourself." >&2
      echo "FLOW_DRIVER_CHECK: unknown"
      exit 0
    fi

    rec="$(driver_record "$KEY")"
    scope="${rec%%|*}"; rest="${rec#*|}"
    web="${rest%%|*}"; rest="${rest#*|}"
    web_basis="${rest%%|*}"; rest="${rest#*|}"
    scope_basis="${rest%%|*}"; rest="${rest#*|}"
    container="${rest%%|*}"; rest="${rest#*|}"
    container_basis="${rest%%|*}"; rest="${rest#*|}"
    meta="${rest%%|*}"; meta_basis="${rest#*|}"

    UNMET=""; BLOCKED=""
    for n in $NEED_LIST; do
      case "$n" in
        research)
          if [ "$scope" != "general" ]; then
            UNMET="$UNMET research"
            BLOCKED="$BLOCKED
FLOW_DRIVER_BLOCKED: research - $KEY is $scope ($scope_basis); its deliverable is a source diff, not a finding."
          fi
          ;;
        web)
          if [ "$web" != "yes" ]; then
            UNMET="$UNMET web"
            BLOCKED="$BLOCKED
FLOW_DRIVER_BLOCKED: web - $KEY has no live-source access ($web_basis); it would answer from training data."
          fi
          ;;
        container)
          if [ "$container" != "yes" ]; then
            UNMET="$UNMET container"
            BLOCKED="$BLOCKED
FLOW_DRIVER_BLOCKED: container - $KEY cannot reach a container runtime directly ($container_basis)."
          fi
          ;;
        meta)
          if [ "$meta" != "yes" ]; then
            UNMET="$UNMET meta"
            BLOCKED="$BLOCKED
FLOW_DRIVER_BLOCKED: meta - $KEY may not read or edit this repository's own orchestration documents ($meta_basis)."
          fi
          ;;
        implementation) : ;;   # every declared driver writes source files
      esac
    done
    UNMET="${UNMET# }"

    # UNDECLARED: needs this driver CANNOT meet that the caller did not ask
    # about (issue #877). The needs are still declared, never inferred - this
    # line does not guess what the work requires, it states which of THIS
    # DRIVER'S known incapacities this call did not cover. Without it a `fit`
    # computed from `--needs implementation` alone is indistinguishable from
    # one computed against every axis, which is precisely how #834 was routed
    # to a driver the fence forbade and got `fit` back.
    UNDECLARED=""
    for c in $(cannot_of "$scope" "$web" "$container" "$meta"); do
      case " $NEED_LIST " in
        *" $c "*) : ;;
        *) UNDECLARED="$UNDECLARED $c" ;;
      esac
    done
    UNDECLARED="${UNDECLARED# }"

    emit_driver "$KEY"
    echo "FLOW_DRIVER_NEEDS=$NEED_LIST"
    echo "FLOW_DRIVER_UNMET=${UNMET:--}"
    echo "FLOW_DRIVER_UNDECLARED=${UNDECLARED:--}"
    [ -n "$BLOCKED" ] && printf '%s\n' "${BLOCKED#$'\n'}"

    if [ -n "$UNMET" ]; then
      echo "flow-driver-capability: '$KEY' cannot take work needing: $UNMET" >&2
      echo "  Route it to a driver that can (see 'flow-driver-capability.sh list'), or do it in-session." >&2
      echo "FLOW_DRIVER_CHECK: mismatch"
      exit 1
    fi
    if [ -n "$UNDECLARED" ]; then
      echo "flow-driver-capability: '$KEY' is fit for the needs you DECLARED ($NEED_LIST)." >&2
      echo "  You did not declare: $UNDECLARED - and it cannot meet those." >&2
      echo "  'fit' answers only the needs given. It is not a judgement that this" >&2
      echo "  driver can do this issue (issue #877)." >&2
    fi
    echo "FLOW_DRIVER_CHECK: fit"
    exit 0
    ;;

  *) usage_fail "unknown command '$CMD' - one of: show, list, check" ;;
esac
