#!/usr/bin/env bash
# gh-pr-merge.sh - Squash-merge a PR robustly from any git worktree layout.
#
# Problem (issue #461):
#   From inside a LINKED worktree - a native `.claude/worktrees/<name>` checkout
#   or a legacy sibling dir - `gh pr merge <N> --squash --delete-branch` fails
#   AFTER the remote merge has already succeeded:
#
#     failed to run git: fatal: 'main' is already checked out at '<main-repo>'
#
#   gh, having merged and deleted the remote branch, tries to switch THIS worktree
#   off the now-gone branch onto the default branch - which is checked out in the
#   primary worktree, so the local checkout errors and gh exits non-zero. The
#   remote squash still landed (and `Closes #N` still fired); only gh's local
#   post-merge step failed. Callers that trust the exit code read this as a failed
#   merge and stop - a false negative that cost a full re-diagnosis on flow:auto
#   #433.
#
# Transient un-mergeability (issue #485):
#   Right after a `git push`, GitHub is still asynchronously computing the PR's
#   mergeability, so `gh pr view --json mergeable` returns UNKNOWN for a beat and a
#   raw `gh pr merge` fails with "Pull Request is not mergeable". That is a purely
#   transient blip - a re-check moments later returns MERGEABLE and the squash
#   succeeds. To stop that from being a false STOP, poll mergeability before the
#   merge: proceed only on MERGEABLE, hard-stop on a genuine CONFLICTING, and
#   fail-open (attempt the merge anyway) if it never resolves - the post-merge
#   MERGED-state check below stays the final backstop.
#
# Stale CONFLICTING treated as transient too (issue #805):
#   The #485 poll trusted `CONFLICTING` as authoritative on the first read, but
#   after a push both UNKNOWN and CONFLICTING can be stale - a session hit this
#   live: the helper refused twice with `mergeable: CONFLICTING` on a branch
#   with nothing conflicting, while a direct `gh pr view` moments earlier still
#   read UNKNOWN (GitHub had not finished recomputing); waiting ~10s and
#   re-reading gave MERGEABLE. Two reads a few seconds apart inside the same
#   recompute window are one cached value read twice, not independent
#   corroboration, so the hard stop now requires a decisive read taken at
#   least GH_PR_MERGE_CONFLICT_SETTLE real seconds (default 10) after the
#   first CONFLICTING sighting - a window that is topped up explicitly before
#   the decisive read if the normal attempts x delay budget would otherwise
#   exhaust first, so a CONFLICTING seen late in the poll still gets a genuine
#   chance to be corroborated. A sighting that is never corroborated fails
#   open, consistent with the existing UNKNOWN fail-open; the refusal and
#   fail-open messages both name the measured interval and observed value
#   rather than asserting a conclusion the helper cannot prove.
#
# Base moved at squash time (issue #502):
#   The pre-merge poll structurally cannot catch a sibling PR that merges in the
#   poll->merge race window: the squash then fails with "Base branch was
#   modified. Review and try the merge again." even though a refetch + re-attempt
#   succeeds moments later (observed live on the flow:auto #485 run itself). On
#   that specific error - and no other - refetch, re-poll mergeability, and
#   re-attempt the squash a bounded number of times before reporting failure.
#
# Branch protection blocks an owner merge (issue #517):
#   With main branch-protected (PR + review + CI required, the #449 posture), a
#   repo owner's squash is rejected by GitHub until it is re-run with --admin, so
#   every owner merge otherwise stalls at a manual `gh pr merge --squash --admin`.
#   Handle it two ways: an opt-in --admin flag that forces the override from the
#   first attempt, and - when a squash fails with a protection-block message, the
#   caller did not pass --admin, the actor is a repo admin AND the caller passed
#   --allow-admin-retry (issue #1489) - a single retry with --admin. The override
#   only ever fires for a repo admin, only once, and the MERGED-state check below
#   stays authoritative. --admin bypasses every protection at once (including a
#   red required check), so the retry is deliberately bounded and admin-gated.
#
# Required status checks are WAITED FOR, never overridden (issue #577, ADR 0004):
#   With a required status check on the base branch (CPP's posture makes the
#   Woodpecker PR pipeline required), a squash attempted the instant after a push
#   is rejected because the check has not reported yet. The #517 auto-retry above
#   would then "fix" that by merging with --admin - bypassing the very check the
#   posture exists to enforce, on every single run. That is protection theatre.
#   So: before merging, resolve the base branch's required contexts and POLL the
#   PR head until they are green; hard-stop on a genuinely red one; and exclude a
#   required-status-check block from the --admin auto-retry (a review block, the
#   #517 case, is unchanged). An explicit --admin from the caller still skips the
#   wait - a conscious owner override is the documented break-glass.
#
# The wait must never fire on contexts it only IMAGINED (issue #610):
#   The #577 resolver read one endpoint - classic branch protection - and threw
#   away its exit code. Two independent consequences, and both of them turned a
#   green PR into a 10-minute stall plus a hard refusal (25 flow:auto runs,
#   roughly 4h of wall-clock, every one ending in a manual `gh pr merge --squash`):
#     1. `gh api` prints the ERROR body on stdout WITHOUT applying --jq, so a 404
#        `{"message":"Branch not protected", ...}` was mapped straight into the
#        required-contexts list. The wait then polled for a context literally
#        named `{"message": ...` - which can never report - and hard-stopped.
#     2. GitHub declares required checks through TWO mechanisms, and the legacy
#        endpoint cannot see the modern one: a branch guarded by a repository
#        RULESET returns that same 404, so a repo that genuinely does require a
#        check reads as unprotected.
#   So resolution now reads BOTH sources - /branches/{b}/protection/... and
#   /repos/{o}/{r}/rules/branches/{b} - treats ONLY a 2xx response as data, and
#   reports one of three states: `declared` (wait, exactly as #577 does),
#   `none` (a source answered and nothing is required -> skip the wait), or
#   `unresolved` (neither source readable -> fall back to what the PR itself
#   reports). Enumeration failure is no longer allowed to outrank observed
#   reality, and the client-side wait is defence in depth: GitHub enforces the
#   posture server-side at squash time, so a plain `gh pr merge --squash` cannot
#   bypass a ruleset even when this script decides not to wait.
#
# Base moved DURING the required-check wait (issue #767):
#   /flow:auto syncs the branch with the base and re-runs the quality gate before
#   invoking this helper, but the required-check wait can then last several
#   minutes. A sibling PR can advance the base during that window, leaving the
#   checks green for a tree that is no longer the tree the squash would land.
#   Snapshot the fetched base tip before the non-admin wait and compare it after
#   the checks succeed. An unchanged tip, or a new tip already contained in HEAD,
#   proceeds; unreadable snapshots fail open. A changed tip not contained in HEAD
#   is a clean exit-6 stop before the review gate or squash work. The explicit
#   --allow-base-move flag is the loud, per-merge override; --admin skips this
#   guard together with the queue and required-check waits it already bypasses.
#
# This wrapper makes the merge layout-aware:
#   * Linked worktree (cwd's `.git` is a FILE): run `gh pr merge --squash` WITHOUT
#     --delete-branch so gh never attempts the local branch switch, then delete the
#     REMOTE branch ourselves (what --delete-branch would have done). Local worktree
#     + branch removal is left to the caller (worktree-remove.sh / ExitWorktree),
#     so the native cleanup path is unaffected.
#   * Primary repo (cwd's `.git` is a DIRECTORY): keep --delete-branch; the local
#     switch to the default branch is safe there.
#   * Either way, verify the PR actually reached MERGED before returning non-zero,
#     so a stray local post-merge error is never mistaken for a merge failure.
#   * Either way, report whether the cleanup COMPLETED, as `GH_PR_MERGE_CLEANUP:
#     ok|incomplete|unknown` (issue #852). Exit 0 answers "did the merge happen";
#     it has never answered "did the cleanup finish", and a caller reading only
#     the exit code cannot tell a clean merge from one that left a branch behind.
#     This marker NEVER changes the exit code - the merge landed either way, and
#     `/flow:auto` Step 6's "0 means proceed" contract is deliberately intact.
#
# Usage:  gh-pr-merge.sh [--admin] [--allow-admin-retry] [--allow-negated-close] [--allow-incidental-close] [--allow-base-move] [--allow-local-divergence] [--wait-ci[=SECS]] [--match-head-commit <sha>] <pr-number> <branch-name>
#           --admin  force `gh pr merge --admin` from the first attempt - the
#                    conscious, HUMAN-TYPED branch-protection override (issues
#                    #517/#579). It skips the required-check wait AND the review
#                    gate. Without it, a repo admin's squash that is
#                    blocked by the residual ADMINISTRATIVE protection family
#                    (protected-branch / push-authorization / base-branch-policy
#                    blocks) is retried once with --admin ONLY when
#                    --allow-admin-retry is passed (issue #1489) - never for a
#                    required status check (#577) and never for a required
#                    review (#579): automation must not bypass a
#                    human-approval control.
#           --allow-admin-retry  permit that single admin retry (issue #1489).
#           --allow-negated-close  consciously bypass the issue #726 refusal
#                    after the detected trigger and surrounding text are printed;
#                    this is a loud, per-merge override, never persistent config.
#           --allow-incidental-close  consciously bypass the issue #794 refusal
#                    (a close/fix/resolve keyword adjacent to #N that reads as
#                    incidental, not a directive) after the detected trigger and
#                    surrounding text are printed; loud, per-merge, never
#                    persistent config.
#           --allow-base-move  consciously bypass the issue #767 clean stop when
#                    the base advances during the required-check wait; the moved
#                    tips and an override-consumed audit line are still printed.
#           --match-head-commit <sha>  (or =<sha>; full 40-hex) PIN the squash
#                    to the PR head the caller verified (issue #1543). Passed to
#                    EVERY `gh pr merge` this helper makes - the first squash,
#                    the #502 retries and the #517 admin retry - so GitHub
#                    refuses server-side if the head moved. The helper also
#                    re-reads the head BEFORE the required-check wait (so the
#                    checks it waits on belong to the pinned sha) and again
#                    immediately before the squash. A mismatch at either read,
#                    or GitHub's own "Head branch was modified" refusal, is a
#                    CLEAN STOP, exit 11, PR untouched: never retried and never
#                    escalated to --admin, because a different head is a
#                    different change, not a race to win. Marker:
#                    `GH_PR_MERGE_HEAD_PIN: 0|<pinned> -> <actual>|skipped|-`.
#                    Before #1543 a caller who needed this pin had to bypass the
#                    helper with a plain `gh pr merge`, and so lost every
#                    close-keyword guard: that is how skillc#513 was closed.
# Deletion surfacing + post-merge completeness (issue #657):
#   A collapse onto a moved base (`git reset --soft origin/main` + commit, the
#   #655-thread workaround) silently records the DELETION of everything the
#   moved base added - poker-measure lost a merged 2,085-line feature this way
#   with a conflict-free merge and honestly-green CI. GitHub cannot distinguish
#   authored deletions from collapse damage at merge time (the damage IS inside
#   the PR's own file list - incident PR #234 listed all 40 paths), so this
#   helper does the two things that ARE sound here, both fail-open (#610
#   posture: enumeration failure never outranks observed reality):
#     * BEFORE the squash, surface every path the PR deletes vs its base -
#       `GH_PR_MERGE_DELETIONS: <n> <paths...>` (or `0`, or `skipped` when the
#       diff is unreadable) - so a reviewer/orchestrator sees "this squash
#       lands N deletions" while there is still time to stop. Opt-in
#       GH_PR_MERGE_STRICT_DELETIONS=1 turns any surfaced deletion into a
#       CLEAN pre-squash stop (exit 4, PR untouched).
#     * AFTER a confirmed merge, verify the landed squash commit touched ONLY
#       paths in the PR's file list - `GH_PR_MERGE_COMPLETENESS: ok|violation|
#       skipped`. A violation is LOUD but never flips the exit code (the merge
#       already landed); it catches base-race/squash contamination, and
#       honestly does NOT catch the collapse incident (damage inside the file
#       list) - that guard lives at collapse time (auto.md Step 5 recipe).
#   All git reads here are ref-scoped (`git -C <root>`, full refs, no bare
#   relative pathspecs) - the companion #657 finding: a cwd-drifted relative
#   pathspec reads as an empty diff, indistinguishable from "no changes".
#
# Negated close keywords still close issues (issues #726 and #772):
#   GitHub matches a literal close/fix/resolve keyword plus `#N` even when prose
#   negates it, so "does not close #N" closes the issue when the squash lands.
#   Author-time prose cannot reliably prevent that composition trap. Immediately
#   before the squash, scan the exact title/body being sent, trim each keyword's
#   prefix at the nearest sentence or clause boundary, and recognize only an
#   adjacent negation with at most two intervening words. CLEAN STOP before any
#   merge attempt. The per-invocation --allow-negated-close escape hatch stays
#   loud: it prints every detected issue/context plus an audit line before
#   deliberately proceeding.
#
# Incidental proximity also closes issues, and every PR commit is a surface
# (issue #794): GitHub matches close/fix/resolve + #N by proximity, ignoring
# grammar - a keyword that is not a directive at all, merely adjacent, still
# closes on squash. Two real near-misses: a commit subject where the keyword was
# an ADJECTIVE ("...with the resolved #N/topic finding") and a PR body where the
# keyword governed a different noun ("closes #N's investigation against..."),
# neither negated so #726's guard does not see them. A closing directive is
# conventionally the whole clause (`Closes #N` at a line/clause start); flag
# instead when the keyword is NOT clause-initial, or when #N is immediately
# followed by a possessive or a slash-compound modifier (the two concrete shapes
# above), on the title, body, AND every commit subject on the PR branch - the
# squash composes its message from the PR's own commits whenever neither
# --subject nor --body is supplied (issue #716 above), so a `git commit -m`
# typed inline is exactly as much a closing surface as the PR description, and
# never passes through whatever review the body gets. Same CLEAN STOP shape as
# #726, and its own --allow-incidental-close escape hatch. The guard verifies
# its own classifier against a fixed, unreachable-numbered self-check pair
# before trusting a clean scan - a scan that silently cannot run must never
# read the same as a scan that ran and found nothing (this repo has hit exactly
# that failure mode before: a regex that could not compile printed no output
# and was indistinguishable from a clean result).
#
# Squash-commit trailer carries the tested tree hash (issue #716):
#   poker-measure's CI throughput on its single shared Woodpecker agent
#   (WOODPECKER_MAX_WORKFLOWS=2) is capped enough that every squash-to-main
#   re-runs the full suite and competes for a scarce slot with the next PR's
#   pipeline (poker-measure#236). When this PR's branch was up to date with
#   its base at squash time - no intervening base commits since the branch
#   point - the squashed tree is PROVABLY identical to the PR head that
#   already passed CI, so this helper appends a git trailer naming the TESTED
#   TREE HASH: `Woodpecker-Tested-Tree: <sha1 of HEAD^{tree}>`. Deliberately
#   NOT a boolean trailer - `gh pr merge --squash` composes the squash body
#   from the PR's own commits when neither --subject nor --body is given, so
#   a bare `Woodpecker-Skip-Full-Test: true` typed into ANY commit message
#   would silently propagate and skip the consuming CI's full suite with this
#   script's up-to-date check never consulted. The tree hash is
#   self-verifying instead: the consumer (poker-measure/.woodpecker.yml)
#   recomputes `git rev-parse HEAD^{tree}` on the squash commit it just
#   checked out and skips only when it EQUALS this value - forging a skip
#   then requires naming the exact tree hash of genuinely matching content.
#   Fail-open per component (the #610 posture): an unreadable base, an
#   unresolvable ancestry check, or a branch behind its base all omit the
#   trailer, and the consumer's push pipeline runs the full suite - the safe
#   default either way.
#
# Poll window vs. CI queue depth (issue #717):
#   The required-check poll below (GH_PR_MERGE_CHECK_ATTEMPTS x
#   GH_PR_MERGE_CHECK_DELAY) counts from when polling STARTS, not from when
#   the pipeline is actually picked up - so on the same shared 2-worker
#   Woodpecker agent, a PR that sits queued behind others eats into the same
#   budget as one that is genuinely stuck. Measured the same night: 8 of 8
#   poker-measure merges needed exactly one retry - a deterministic tax, not
#   an intermittent fault. GitHub's classic commit-status API - what
#   Woodpecker posts (`ci/woodpecker/pr/woodpecker`) - has no queued-vs-
#   running distinction in its `state` field (only GitHub Check Runs expose
#   that), so the fix asks Woodpecker's OWN pipeline API instead: when
#   WOODPECKER_API_TOKEN is set (the same credential /flow:auto Step 7a uses
#   for post-merge CI verification), wait out a QUEUED pipeline on a separate
#   bounded budget (GH_PR_MERGE_QUEUE_WAIT_ATTEMPTS x
#   GH_PR_MERGE_QUEUE_WAIT_DELAY) before the existing check-poll budget
#   starts counting - so that budget only has to cover genuine run time.
#   Entirely fail-open: no token, no curl/jq, an unresolvable repo id, or no
#   matching pipeline all fall straight through to the unchanged pre-#717
#   poll. This can only ever shrink the effective wait; it is never a new way
#   to stop the merge.
#
# Stacked dependent PRs are retargeted before branch deletion (poker-measure#405):
#   During the 2026-08-20 poker wave merge drain, squash-merging PR #375 through
#   this helper deleted its branch and GitHub auto-closed open PR #382, whose base
#   was that branch, in the same second. GitHub retargets stacked children only
#   in its web-UI merge flow, not when the API/CLI squash and branch deletion used
#   here remove the base ref. Before any squash attempt, enumerate every open PR
#   based on `$BRANCH` and retarget it to the repo's resolved default branch; the
#   temporarily inflated child diff self-corrects after the parent lands. The
#   operation is non-destructive and fail-open per the #610 posture: unreadable
#   enumeration/default metadata prints `GH_PR_MERGE_STACKED_RETARGET: skipped`,
#   while successful edits print `GH_PR_MERGE_STACKED_RETARGET: <n> <PRs...>`;
#   one failed child edit warns but never blocks the remaining edits or merge.
#
# Exit:   0  the PR is merged on the remote
#         1  the PR genuinely did not merge (conflicts, red required check,
#            unresolvable state)
#         2  usage error (bad flag or missing pr-number/branch-name)
#         3  CLEAN STOP, not a failure (issue #579): merge awaits a human review
#            (reviewDecision REVIEW_REQUIRED or CHANGES_REQUESTED). The PR is
#            left open, current, and green - approve or merge it on GitHub, then
#            resume with /flow:merge (or re-run with an explicit --admin to
#            consciously override the review requirement).
#         4  CLEAN STOP, not a failure (issue #657): GH_PR_MERGE_STRICT_DELETIONS=1
#            is set and the PR deletes files vs its base. The PR is left open and
#            untouched - review the surfaced paths, then re-run without strict
#            mode (or fix the branch) once the deletions are confirmed intended.
#         5  CLEAN STOP, not a failure (issue #726): the squash title, body, or a
#            commit subject on the branch has a negated close/fix/resolve
#            keyword that GitHub would still honor. The PR is left open and
#            untouched - reword it or consciously re-run with
#            --allow-negated-close after reviewing the printed context.
#         6  CLEAN STOP, not a failure (issue #767): the base advanced during the
#            required-check wait and its new tip is not contained in HEAD. The PR
#            is left open and untouched - sync the base, re-run the quality gate,
#            push, and re-run the merge (or consciously use --allow-base-move).
#         7  CLEAN STOP, not a failure (issue #794): the squash title, body, or a
#            commit subject on the branch has a close/fix/resolve keyword
#            adjacent to #N that is not actually a directive (not clause-
#            initial, or #N is immediately followed by a possessive or a
#            slash-compound). The PR is left open and untouched - reword it or
#            consciously re-run with --allow-incidental-close after reviewing
#            the printed context.
#         8  the incidental-close classifier (issue #794) failed its own
#            self-check - this is a BROKEN CHECK, not a clean scan, and is
#            never conflated with "no hazard found". Investigate the guard
#            itself before re-running; there is no override for this one.
#         9  CLEAN STOP, not a failure (issue #1262): a worktree of this
#            repository has the PR's head branch checked out at a commit that is
#            NOT the PR's head on GitHub - a session may be mid-finish there.
#            The PR is left open and untouched - push or discard that work, then
#            re-run (or consciously re-run with --allow-local-divergence).
#        10  CLEAN STOP, not a failure (issue #1300): the required-check wait ran
#            out (60 x 10s, or the --wait-ci deadline). Never a merge, never a
#            "failed" check: the message names contexts still RUNNING apart from
#            any that never posted a status. Re-run when CI is green.
#
# Already merged (issue #1262): a PR that is MERGED when the helper is invoked
# prints GH_PR_MERGE_ALREADY_MERGED: <n>, skips every base guard and the squash,
# runs the post-merge cleanup and completeness checks, and exits 0.
#
# Env (test hooks - unset in normal use):
#   GH_PR_MERGE_HOST_PREFLIGHT  override the read-only host preflight command
#   GH_PR_MERGE_GH             override the `gh` binary (default: gh)
#   GH_PR_MERGE_GIT            override the `git` binary (default: git)
#   GH_PR_MERGE_POLL_ATTEMPTS  mergeability poll attempts (default: 5)
#   GH_PR_MERGE_POLL_DELAY     seconds between poll attempts (default: 2)
#   GH_PR_MERGE_CONFLICT_SETTLE  seconds a CONFLICTING read must be corroborated after (default: 10, issue #805)
#   GH_PR_MERGE_BASE_RETRY_ATTEMPTS  squash retries on "Base branch was modified" (default: 2)
#   GH_PR_MERGE_BASE_RETRY_DELAY     seconds before each such retry (default: 2)
#   GH_PR_MERGE_CHECK_ATTEMPTS       required-check poll attempts (default: 60)
#   GH_PR_MERGE_CHECK_DELAY          seconds between check polls (default: 10)
#   GH_PR_MERGE_CLOCK                command printing epoch seconds for the --wait-ci
#                                    deadline (default: `date +%s`; tests stub it)
#   GH_PR_MERGE_CURL                 override the `curl` binary (default: curl)
#   GH_PR_MERGE_QUEUE_WAIT_ATTEMPTS  Woodpecker queued-pipeline poll attempts
#                                    before the check-poll budget starts (default: 30)
#   GH_PR_MERGE_QUEUE_WAIT_DELAY     seconds between queued-pipeline polls (default: 10)
#
# Env (optional integration, issue #717):
#   WOODPECKER_API_TOKEN      enables the queued-pipeline wait; unset skips it
#                              entirely (same credential /flow:auto Step 7a uses)
#   WOODPECKER_SERVER         explicit Woodpecker base URL (WOODPECKER_HOST is also accepted)
#
# Env (operator opt-in):
#   GH_PR_MERGE_STRICT_DELETIONS=1   turn surfaced deletions into the exit-4
#                                    clean pre-squash stop (issue #657)

#: NEGATIVE-CONTROL: controls/gh-pr-merge-app-identity

set -uo pipefail
_coordination_original_args=("$@")

# An older installed bundle can lack this rollout helper. Unknown stays on
# the original path; installing a new caller alone never activates coordination.
coordination_admission_on() { return 1; }
_coordination_dir="$(cd "$(dirname "${BASH_SOURCE[0]}")" 2>/dev/null && pwd)"
if [[ -r "$_coordination_dir/coordination-admission.sh" ]]; then
    # shellcheck source=scripts/coordination-admission.sh
    . "$_coordination_dir/coordination-admission.sh"
fi

# Exit status on stderr, last thing written, so it survives `| tail` (issue #1031).
# Only the coordinator can report the final status after lease release (#2051).
if [[ "${CPP_GH_MERGE_CHILD:-}" != 1 || -z "${CPP_GH_MERGE_SOCKET:-}" ]]; then
    trap 'printf "GH_PR_MERGE_EXIT=%d\n" "$?" >&2' EXIT
fi
unset CPP_GH_MERGE_CHILD

# Parse optional per-invocation flags from anywhere in the argv, keeping the two
# positional args (pr-number, branch-name) backward-compatible for every caller.
ADMIN_OPT_IN=0
ALLOW_ADMIN_RETRY=0
ALLOW_NEGATED_CLOSE=0
ALLOW_INCIDENTAL_CLOSE=0
ALLOW_BASE_MOVE=0
ALLOW_LOCAL_DIVERGENCE=0
WAIT_CI_SECS=""
MATCH_HEAD_COMMIT=""
MATCH_HEAD_SET=0
POSITIONAL=()
while [[ $# -gt 0 ]]; do
    case "$1" in
        --admin)
            ADMIN_OPT_IN=1
            shift
            ;;
        --allow-admin-retry)
            ALLOW_ADMIN_RETRY=1
            shift
            ;;
        --allow-negated-close)
            ALLOW_NEGATED_CLOSE=1
            shift
            ;;
        --allow-incidental-close)
            ALLOW_INCIDENTAL_CLOSE=1
            shift
            ;;
        --allow-base-move)
            ALLOW_BASE_MOVE=1
            shift
            ;;
        --allow-local-divergence)
            ALLOW_LOCAL_DIVERGENCE=1
            shift
            ;;
        --wait-ci)
            # Bare means 1800s (issue #1300). It NEVER takes the next argument:
            # the PR number is numeric too, so `--wait-ci 42 feature` would
            # silently consume it (counter-model review). Seconds: --wait-ci=SECS.
            WAIT_CI_SECS=1800
            shift
            ;;
        --wait-ci=*)
            WAIT_CI_SECS="${1#*=}"
            [[ "$WAIT_CI_SECS" =~ ^[0-9]+$ ]] || { echo "gh-pr-merge.sh: --wait-ci needs seconds" >&2; exit 2; }
            shift
            ;;
        --match-head-commit)
            # Takes the next argument, unlike bare --wait-ci: the sha is
            # required, and the 40-hex check below refuses a PR number or a
            # branch name that a missing sha would otherwise swallow.
            MATCH_HEAD_COMMIT="${2-}"
            MATCH_HEAD_SET=1
            shift
            [[ $# -gt 0 ]] && shift
            ;;
        --match-head-commit=*)
            MATCH_HEAD_COMMIT="${1#*=}"
            MATCH_HEAD_SET=1
            shift
            ;;
        --)
            shift
            while [[ $# -gt 0 ]]; do POSITIONAL+=("$1"); shift; done
            ;;
        -*)
            echo "gh-pr-merge.sh: unknown option '$1'" >&2
            echo "Usage: gh-pr-merge.sh [--admin] [--allow-admin-retry] [--allow-negated-close] [--allow-incidental-close] [--allow-base-move] [--allow-local-divergence] [--wait-ci[=SECS]] [--match-head-commit <sha>] <pr-number> <branch-name>" >&2
            exit 2
            ;;
        *)
            POSITIONAL+=("$1")
            shift
            ;;
    esac
done

PR_NUMBER="${POSITIONAL[0]:-}"
BRANCH="${POSITIONAL[1]:-}"

# A full sha only (issue #1543): GitHub's expectedHeadOid is a full object id,
# and an abbreviation that gh forwarded would fail server-side as an opaque
# merge error instead of a usage error here.
if (( MATCH_HEAD_SET )) && [[ ! "$MATCH_HEAD_COMMIT" =~ ^[0-9a-f]{40}$ ]]; then
    echo "gh-pr-merge.sh: --match-head-commit needs a full 40-character lowercase hex sha (got '${MATCH_HEAD_COMMIT}')" >&2
    exit 2
fi

if [[ -z "$PR_NUMBER" || -z "$BRANCH" ]]; then
    echo "Usage: gh-pr-merge.sh [--admin] [--allow-admin-retry] [--allow-negated-close] [--allow-incidental-close] [--allow-base-move] [--allow-local-divergence] [--wait-ci[=SECS]] [--match-head-commit <sha>] <pr-number> <branch-name>" >&2
    exit 2
fi

GH_BIN="${GH_PR_MERGE_GH:-gh}"
_coordination_active=0
if coordination_admission_on || [[ -n "${CPP_GH_MERGE_SOCKET:-}" ]]; then
    _coordination_active=1
fi
if (( _coordination_active )) && [[ -z "${CPP_GH_MERGE_SOCKET:-}" ]]; then
    if ! command -v python3 >/dev/null 2>&1 || [[ ! -r "$_coordination_dir/gh-pr-merge-coordination.py" ]]; then
        echo "GH_PR_MERGE_COORDINATION: wait (coordinator runtime unavailable)" >&2
        exit 75
    fi
    # The parent owns renewal. Callbacks below acquire only at the first real
    # squash, after preflights, and keep one durable intent across all retries.
    exec python3 "$_coordination_dir/gh-pr-merge-coordination.py" run \
        --script "${BASH_SOURCE[0]}" --gh "$GH_BIN" --pr "$PR_NUMBER" \
        -- "${_coordination_original_args[@]}"
fi
coordination_merge_request() {
    if (( _coordination_active )); then
        python3 "$_coordination_dir/gh-pr-merge-coordination.py" call \
            --socket "${CPP_GH_MERGE_SOCKET:-}" --action "$1" --pr "$PR_NUMBER"
    else
        return 0
    fi
}
GIT_BIN="${GH_PR_MERGE_GIT:-git}"
CURL_BIN="${GH_PR_MERGE_CURL:-curl}"

# stderr of the last `gh pr merge` attempt - inspected by is_protection_block.
LAST_MERGE_ERR=""

# A linked worktree has a `.git` FILE (a gitdir pointer); the primary repo has a
# `.git` DIRECTORY. This is the exact condition under which --delete-branch trips.
# Checks the INVOKING worktree only - a sibling worktree elsewhere in the same
# repo is not examined here (see branch_checked_out_in_sibling_worktree below).
in_linked_worktree() { [[ -f .git ]]; }

# True when $1 is checked out in a worktree OTHER than the one this script was
# invoked from (issue #848). in_linked_worktree() above covers the invoking
# worktree only; a sibling worktree holding the same branch is invisible to a
# `.git`-file-vs-directory check by construction, whichever side of it we're
# on. Kept as a SEPARATE, additive check rather than folded into one - the
# common case (no sibling holds the branch) still costs nothing but the
# original `[[ -f .git ]]`, and every existing test that doesn't care about
# siblings keeps working without stubbing a worktree listing at all.
#
# Known, accepted limitation: awk's $2 splits on whitespace, so a worktree
# path containing a space is truncated and can miss the is_self comparison -
# that worktree then reads as a stranger even when it's the one we're in.
# This is safe, not silent: over-detection only omits --delete-branch, and
# the unconditional post-merge ls-remote verification below still cleans up
# the remote branch either way. Under-detection - the dangerous direction -
# cannot happen from this, so it is priced in rather than worked around.
branch_checked_out_in_sibling_worktree() {
    local branch="$1" self
    self=$("$GIT_BIN" rev-parse --show-toplevel 2>/dev/null) || return 1
    "$GIT_BIN" worktree list --porcelain 2>/dev/null | awk -v self="$self" -v want="refs/heads/$branch" '
        /^worktree / { path = $2; is_self = (path == self) }
        /^branch /   { if (!is_self && $2 == want) found = 1 }
        END          { exit !found }
    '
}

# A squash rejected by branch protection (issue #517) vs. any other failure.
# Matches the required-review / required-status-check / protected-branch families
# GitHub returns, and deliberately NOT the #502 "Base branch was modified" text -
# that race has its own bounded retry and must never trigger an --admin override.
is_protection_block() {
    grep -qiE \
        'required status check|approving review|review is required|changes must be made through|protected branch|branch protection|not authorized to push|base branch policy|at least [0-9]+ (approving )?review' \
        <<<"$LAST_MERGE_ERR"
}

# A protection block caused specifically by a REQUIRED STATUS CHECK that is not
# green (issue #577). Distinguished from the review-required family above because
# the two want opposite handling: a review block is the #517 owner-authority case
# the --admin retry exists for, while a status-check block means CI has not passed
# - overriding it with --admin would defeat the posture on every run. This is the
# narrower match, so it is tested BEFORE the generic protection families.
is_required_check_block() {
    grep -qiE \
        'required status check|expected status check|status checks? (are|is) (expected|pending|failing)|checks? (are|is) still (pending|running|expected)' \
        <<<"$LAST_MERGE_ERR"
}

# A protection block caused specifically by a REQUIRED REVIEW (issue #579).
# Split out of the generic protection family because it must NEVER trigger the
# #517 --admin auto-retry: a review requirement is a human-approval control, and
# automation overriding it silently defeats the rule the owner set up. Only an
# explicit, human-typed --admin may do that. A match here becomes the exit-3
# clean stop instead.
is_review_block() {
    grep -qiE \
        'approving review|review is required|changes (have been |were )?requested|at least [0-9]+ (approving )?review' \
        <<<"$LAST_MERGE_ERR"
}

# Pre-squash review gate (issue #579): detect a review-blocked PR BEFORE
# attempting the merge, and hand off cleanly instead of failing or bypassing.
# Fail-open on an empty/unreadable reviewDecision (no review protection, or an
# API hiccup) - GitHub enforces the rule server-side at squash time regardless,
# and the is_review_block backstop below catches what this gate misses.
review_stop() {
    local decision="$1" pr_url
    pr_url=$("$GH_BIN" pr view "$PR_NUMBER" --json url --jq '.url' 2>/dev/null)
    echo "CLEAN STOP: PR #$PR_NUMBER awaits a human review (reviewDecision: $decision) - this is a handoff, NOT a failure (issue #579)." >&2
    echo "  The branch is synced and green; nothing more for automation to do." >&2
    echo "  Next: approve or merge the PR on GitHub: ${pr_url:-<gh pr view $PR_NUMBER --web>}" >&2
    echo "        then resume with /flow:merge." >&2
    echo "  To consciously override the review requirement instead (owner call):" >&2
    echo "        gh-pr-merge.sh --admin $PR_NUMBER $BRANCH" >&2
    exit 3
}

review_gate() {
    local decision
    decision=$("$GH_BIN" pr view "$PR_NUMBER" --json reviewDecision --jq '.reviewDecision' 2>/dev/null)
    case "$decision" in
        REVIEW_REQUIRED | CHANGES_REQUESTED)
            review_stop "$decision"
            ;;
    esac
    return 0
}

# True when the authenticated actor has admin permission on the repo - the only
# actor for whom `gh pr merge --admin` can override protection (issue #517).
is_repo_admin() {
    local perm
    perm=$("$GH_BIN" repo view --json viewerPermission --jq '.viewerPermission' 2>/dev/null)
    [[ "$perm" == "ADMIN" ]]
}

# Wait out a transient `mergeable=UNKNOWN` before attempting the squash (issue
# #485). A `CONFLICTING` read gets the same distrust before it is acted on
# (issue #805): after a push, both values can be stale, and two reads a few
# seconds apart inside the same recompute window are one cached value read
# twice, not independent corroboration. The hard stop fires only once a
# CONFLICTING sighting is corroborated by a decisive read taken at least
# GH_PR_MERGE_CONFLICT_SETTLE real seconds later (default 10 - the interval
# the issue's own observation outlasted); that settle window is GUARANTEED,
# never squeezed into the remaining attempts x delay budget, by topping up to
# it explicitly before the decisive read. Returns 0 to proceed (MERGEABLE, or
# fail-open when a CONFLICTING sighting was never corroborated), 1 to stop
# (CONFLICTING confirmed by a read taken at least $settle seconds after the
# first sighting).
poll_mergeable() {
    local attempts="${GH_PR_MERGE_POLL_ATTEMPTS:-5}"
    local delay="${GH_PR_MERGE_POLL_DELAY:-2}"
    local settle="${GH_PR_MERGE_CONFLICT_SETTLE:-10}"
    local i mergeable elapsed
    local conflict_first_at=-1  # $SECONDS at the first CONFLICTING read; -1 = not seen yet
    for ((i = 1; i <= attempts; i++)); do
        mergeable=$("$GH_BIN" pr view "$PR_NUMBER" --json mergeable --jq '.mergeable' 2>/dev/null)
        case "$mergeable" in
            MERGEABLE)
                return 0
                ;;
            CONFLICTING)
                # Record the first sighting only; the decisive corroboration read
                # happens once, in the tail below, after the settle window has
                # genuinely elapsed - not here, so there is exactly one hard-stop
                # decision point (issue #805 review).
                (( conflict_first_at < 0 )) && conflict_first_at=$SECONDS
                if [[ $i -lt $attempts ]]; then
                    sleep "$delay"
                fi
                ;;
            *)
                # UNKNOWN or empty: GitHub is still computing mergeability. Wait and
                # retry, unless this was the last attempt (then fall through to
                # fail-open below).
                if [[ $i -lt $attempts ]]; then
                    sleep "$delay"
                fi
                ;;
        esac
    done
    if (( conflict_first_at >= 0 )); then
        # Saw CONFLICTING at least once. The settle window is guaranteed, not
        # optional (issue #805): top up to it before the one decisive read, so a
        # CONFLICTING seen late in the poll still gets a genuine chance to be
        # corroborated (or not) rather than being squeezed out by however much
        # of attempts x delay remained.
        elapsed=$(( SECONDS - conflict_first_at ))
        (( elapsed < settle )) && sleep "$(( settle - elapsed ))"
        mergeable=$("$GH_BIN" pr view "$PR_NUMBER" --json mergeable --jq '.mergeable' 2>/dev/null)
        if [[ "$mergeable" == "CONFLICTING" ]]; then
            echo "error: PR #$PR_NUMBER is not mergeable (mergeable: CONFLICTING on reads" \
                 "$(( SECONDS - conflict_first_at ))s apart) - resolve the conflicts, then" \
                 "re-run." >&2
            return 1
        fi
        echo "note: PR #$PR_NUMBER read CONFLICTING but a read $(( SECONDS - conflict_first_at ))s" \
             "later did not corroborate it (mergeable: ${mergeable:-<empty>}); attempting the" \
             "merge anyway (post-merge state check is the backstop)." >&2
    else
        echo "note: mergeability still UNKNOWN for PR #$PR_NUMBER after $attempts" \
             "check(s); attempting the merge anyway (post-merge state check is the" \
             "backstop)." >&2
    fi
    return 0
}

# `gh api <path> --jq <filter>`, but ONLY a successful response counts as data
# (issue #610). On any non-2xx, gh writes the raw error body to STDOUT with the
# --jq filter unapplied, so a caller that ignores the exit code silently promotes
# `{"message":"Branch not protected"}` to a required status-check context. Return
# 1 printing nothing in that case, so an error can never be mistaken for a fact.
_gh_api_jq() {
    local path="$1" filter="$2" out rc
    out=$("$GH_BIN" api "$path" --jq "$filter" 2>/dev/null)
    rc=$?
    (( rc != 0 )) && return 1
    [[ -n "$out" ]] && printf '%s\n' "$out"
    return 0
}

# Resolution result, set by resolve_required_contexts:
#   REQUIRED_CONTEXTS  the contexts the base branch requires (may be empty)
#   RESOLVE_STATUS     declared | none | unresolved (see the header, issue #610)
REQUIRED_CONTEXTS=()
RESOLVE_STATUS="unresolved"

# The status-check contexts the BASE branch requires, read from BOTH mechanisms
# GitHub offers (issues #577, #610):
#   * classic branch protection - /branches/{base}/protection/required_status_checks,
#     in both its API shapes (the legacy `contexts` list and the newer
#     `checks[].context` form)
#   * repository rulesets - /repos/{o}/{r}/rules/branches/{base}, the modern
#     mechanism, entirely invisible to the endpoint above
# A source that 404s (or is not permitted) contributes NOTHING and does not mark
# the lookup as answered; only a 2xx does. That distinction is the whole fix: a
# branch with no protection of either kind gets a 200 + empty array from the
# rulesets endpoint, so it resolves as `none` and skips the wait, while a branch
# whose posture is simply unreadable resolves as `unresolved` and falls back to
# the PR's own checks rather than to a 10-minute stall.
resolve_required_contexts() {
    REQUIRED_CONTEXTS=()
    RESOLVE_STATUS="unresolved"

    local out line
    [[ -z "$PR_BASE_BRANCH" ]] && return 0

    local -a found=()
    local answered=0

    # jq variables are intentionally literal in this filter.
    # shellcheck disable=SC2016
    if out=$(_gh_api_jq "repos/{owner}/{repo}/branches/${PR_BASE_BRANCH}/protection/required_status_checks" \
                        '(.checks // []) as $checks |
                         ([($checks[] | (if .app_id == null or .app_id == -1 then "legacy|" else "app|" + (.app_id|tostring) + "|" end) + (.context|@json))]
                         + [(.contexts // [])[] | select(. as $name | all($checks[]; .context != $name)) | "legacy|" + (. | @json)]) | unique | .[]'); then
        answered=1
        while IFS= read -r line; do
            [[ -n "$line" ]] && found+=("$line")
        done <<<"$out"
    fi

    if out=$(_gh_api_jq "repos/{owner}/{repo}/rules/branches/${PR_BASE_BRANCH}" \
                        '[.[] | select(.type == "required_status_checks")
                              | .parameters.required_status_checks[]?
                              | (if .integration_id == null or .integration_id == -1 then "legacy|" else "app|" + (.integration_id|tostring) + "|" end) + (.context|@json)] | unique | .[]'); then
        answered=1
        while IFS= read -r line; do
            [[ -n "$line" ]] && found+=("$line")
        done <<<"$out"
    fi

    # Union the two sources - a context declared by both must be waited on once.
    local -A seen=()
    local ctx
    for ctx in ${found+"${found[@]}"}; do
        [[ -n "${seen[$ctx]:-}" ]] && continue
        seen["$ctx"]=1
        REQUIRED_CONTEXTS+=("$ctx")
    done

    if (( ${#REQUIRED_CONTEXTS[@]} > 0 )); then
        RESOLVE_STATUS="declared"
    elif (( answered )); then
        RESOLVE_STATUS="none"
    else
        RESOLVE_STATUS="unresolved"
    fi
}

# Keys have a fixed origin prefix and JSON-encoded name; a delimiter or newline
# in a status/check name cannot impersonate another identity.
# Unbound legacy requirements use the PR rollup. App-bound requirements use
# REST check-runs: gh's statusCheckRollup projection does not expose app.id.
# Read all returned latest attempts on one immutable head (the API considers
# at most the 1000 most recent suites). Superseded red attempts must not block a
# successful rerun. Never admit an unattributed status-context row as an
# app-authenticated check, or partial API output after a failed page.
check_states() {
    local key need_legacy=0 need_apps=0 out head
    if [[ "$RESOLVE_STATUS" == unresolved ]]; then need_legacy=1; fi
    for key in ${REQUIRED_CONTEXTS+"${REQUIRED_CONTEXTS[@]}"}; do
        if [[ "$key" == app\|* ]]; then need_apps=1; else need_legacy=1; fi
    done
    if (( need_legacy )); then
        out=$("$GH_BIN" pr view "$PR_NUMBER" --json statusCheckRollup \
            --jq '.statusCheckRollup[]? | "legacy|\((.context // .name)|@json)|\(.state // .conclusion // .status // "PENDING")"' \
            2>/dev/null) || return 1
        [[ -z "$out" ]] || printf '%s\n' "$out"
    fi
    if (( need_apps )); then
        head="$MATCH_HEAD_COMMIT"
        if [[ -z "$head" ]]; then
            head=$("$GH_BIN" pr view "$PR_NUMBER" --json headRefName,headRefOid \
                --jq '.headRefName + " " + .headRefOid' 2>/dev/null) || return 1
            head="${head##* }"
        fi
        [[ "$head" =~ ^[0-9a-f]{40}$ ]] || return 1
        out=$("$GH_BIN" api "repos/{owner}/{repo}/commits/${head}/check-runs?filter=latest&per_page=100" \
            --paginate --jq '.check_runs[] | select(.head_sha == "'"$head"'") |
                "app|\(.app.id)|\(.name|@json)|\(if .status == "completed" then (.conclusion // "UNKNOWN") else .status end)"' \
            2>/dev/null) || return 1
        [[ -z "$out" ]] || printf '%s\n' "$out"
    fi
    return 0
}

# Conservative within one identity, independent of response order. Red beats
# pending, which beats green. In particular a same-name green from another app
# is a different key and cannot hide the required app's red or missing result.
check_state_rank() {
    case "${1^^}" in
        FAILURE|ERROR|CANCELLED|TIMED_OUT|ACTION_REQUIRED|STARTUP_FAILURE|STALE) echo 3 ;;
        SUCCESS|NEUTRAL|SKIPPED) echo 1 ;;
        *) echo 2 ;;
    esac
}

# THE WAIT'S BUDGET (issue #1300). Without --wait-ci it is the historical
# GH_PR_MERGE_CHECK_ATTEMPTS x GH_PR_MERGE_CHECK_DELAY (60 x 10s); with it, a
# DEADLINE of that many seconds, because CI here takes 15-20 minutes and a fixed
# 10-minute poll count expired on pipelines that were merely running. The clock
# is a command so tests can drive the deadline without sleeping (#1311).
now_epoch() {
    if [[ -n "${GH_PR_MERGE_CLOCK:-}" ]]; then "$GH_PR_MERGE_CLOCK" 2>/dev/null || date +%s
    else date +%s; fi
}
wait_budget_label() {
    if [[ -n "$WAIT_CI_SECS" ]]; then echo "${WAIT_CI_SECS}s"
    else echo "${GH_PR_MERGE_CHECK_ATTEMPTS:-60}x${GH_PR_MERGE_CHECK_DELAY:-10}s"; fi
}
# 0 while the wait may continue after poll number $1, 1 once the budget is spent.
wait_budget_left() {
    local i="$1"
    if [[ -n "$WAIT_CI_SECS" ]]; then
        (( $(now_epoch) < WAIT_DEADLINE ))
    else
        (( i < ${GH_PR_MERGE_CHECK_ATTEMPTS:-60} ))
    fi
}
WAIT_DEADLINE=0

# Wait for every required context to go green before the squash (issue #577).
# Returns 0 to proceed, 1 to stop. A required check that FAILS is a hard stop -
# never an --admin override - and so is one that never reports within the budget.
wait_for_required_checks() {
    resolve_required_contexts

    case "$RESOLVE_STATUS" in
        none)
            # A source answered and declares nothing required: pre-#577 behavior.
            echo "GH_PR_MERGE_CI_WAIT: none-required"
            return 0
            ;;
        unresolved)
            wait_for_observed_checks
            return $?
            ;;
    esac

    local -a required=("${REQUIRED_CONTEXTS[@]}")

    # Pin even callers that supplied no explicit --match-head-commit when app
    # provenance is load-bearing. Otherwise a green snapshot of A could permit
    # a squash of B after the PR head moves. The existing final/server pin closes
    # that window, including retries. Unbound legacy behavior stays unchanged.
    local requirement observed_head
    for requirement in "${required[@]}"; do
        if [[ "$requirement" == app\|* ]] && (( MATCH_HEAD_SET == 0 )); then
            observed_head=$("$GH_BIN" pr view "$PR_NUMBER" --json headRefName,headRefOid \
                --jq '.headRefName + " " + .headRefOid' 2>/dev/null) || observed_head=""
            observed_head="${observed_head##* }"
            if [[ ! "$observed_head" =~ ^[0-9a-f]{40}$ ]]; then
                echo "GH_PR_MERGE_CI_WAIT: unknown (app-bound check head unreadable)" >&2
                return 1
            fi
            MATCH_HEAD_COMMIT="$observed_head"
            MATCH_HEAD_SET=1
        fi
    done

    local delay="${GH_PR_MERGE_CHECK_DELAY:-10}"
    local i ctx state line pending failed missing running key old snapshot readable unreadable app_missing
    [[ -n "$WAIT_CI_SECS" ]] && WAIT_DEADLINE=$(( $(now_epoch) + WAIT_CI_SECS ))

    for ((i = 1; ; i++)); do
        local -A states=()
        readable=1
        snapshot=$(check_states) || { snapshot=""; readable=0; }
        while IFS= read -r line; do
            [[ -z "$line" ]] && continue
            key="${line%|*}"
            state="${line##*|}"
            old="${states[$key]:-}"
            if [[ -z "$old" ]] || (( $(check_state_rank "$state") > $(check_state_rank "$old") )); then
                states["$key"]="$state"
            fi
        done <<<"$snapshot"

        pending=""
        failed=""
        missing=""
        running=""
        unreadable=""
        app_missing=""
        for ctx in "${required[@]}"; do
            state="${states[$ctx]:-MISSING}"
            case "${state^^}" in
                SUCCESS|NEUTRAL|SKIPPED)
                    ;;
                FAILURE|ERROR|CANCELLED|TIMED_OUT|ACTION_REQUIRED|STARTUP_FAILURE|STALE)
                    failed+="${ctx} (${state}) "
                    ;;
                MISSING)
                    pending+="${ctx} (${state}) "
                    if (( readable == 0 )); then
                        unreadable+="${ctx} "
                    elif [[ "$ctx" == app\|* ]]; then
                        app_missing+="${ctx} "
                    else
                        missing+="${ctx} "
                    fi
                    ;;
                *)
                    pending+="${ctx} (${state}) "
                    running+="${ctx} (${state}) "
                    ;;
            esac
        done

        if [[ -n "$failed" ]]; then
            echo "GH_PR_MERGE_CI_WAIT: red"
            echo "error: required status check(s) are RED on PR #$PR_NUMBER: ${failed}" >&2
            echo "       Fix CI and push again - this is a required check, so it is" \
                 "never merged past automatically (issue #577, ADR 0004)." >&2
            return 1
        fi
        if [[ -z "$pending" ]]; then
            echo "GH_PR_MERGE_CI_WAIT: green"
            (( i > 1 )) && echo "note: required status check(s) are green; merging." >&2
            return 0
        fi
        wait_budget_left "$i" || break
        (( i == 1 )) && echo "note: waiting for required status check(s) on PR" \
            "#$PR_NUMBER (budget $(wait_budget_label)): ${pending}" >&2
        sleep "$delay"
    done

    # AN EXPIRED WAIT IS ITS OWN VERDICT (issue #1300): not a red check, not a
    # failed merge, and not "never registered" for a pipeline that is running.
    # Exit 10 - a clean stop that never merges - with the two states named apart.
    echo "GH_PR_MERGE_CI_WAIT: expired ($(wait_budget_label))"
    echo "CLEAN STOP: the required-check wait for PR #$PR_NUMBER ran out ($(wait_budget_label)) - not merging, and not a failure (issue #1300)." >&2
    [[ -n "$running" ]] && echo "  still running: ${running}- CI has not finished; re-run the merge when it is green (--wait-ci[=SECS] waits longer)." >&2
    [[ -n "$unreadable" ]] && echo "  unreadable check snapshot: ${unreadable}- the provider/API read failed; no conclusion about whether CI posted is available." >&2
    if [[ -n "$app_missing" ]]; then
        echo "  no attributable latest check run: ${app_missing}" >&2
        echo "  Limitation: this helper is unable to authenticate app-authored commit statuses. GitHub may accept one from the bound app, but this client only authenticates check runs; inspect the provider before using the documented owner override." >&2
    fi
    [[ -n "$missing" ]] && echo "  never posted a status: ${missing}- no pipeline has reported these contexts at all; check that CI was triggered for this head." >&2
    echo "  Do NOT re-gate or re-sync for this: nothing about the branch is wrong." \
         "Overriding a required check would defeat the posture; the break-glass is" \
         "'gh-pr-merge.sh --admin $PR_NUMBER $BRANCH' (issue #577, ADR 0004)." >&2
    return 10
}

# Neither mechanism could be read (issue #610), so nothing is KNOWN to be
# required. Hard-stopping here is what cost 25 runs ~4h of waiting, so trust what
# the PR itself reports instead - the same rollup the declared path polls:
#   * no checks at all, or all of them terminal and green -> merge immediately
#   * any check genuinely RED                             -> hard stop; a red
#     check is authoritative on its own, whoever declared it
#   * still pending -> poll, then FAIL OPEN once the budget is spent. GitHub
#     enforces any ruleset/protection posture server-side at squash time, so the
#     squash itself is the real gate; a client-side guess must never be the thing
#     that blocks a PR whose posture it cannot even see.
wait_for_observed_checks() {
    local delay="${GH_PR_MERGE_CHECK_DELAY:-10}"
    local i line name state pending failed observed announced=0
    [[ -n "$WAIT_CI_SECS" ]] && WAIT_DEADLINE=$(( $(now_epoch) + WAIT_CI_SECS ))

    for ((i = 1; ; i++)); do
        pending=""
        failed=""
        observed=0
        while IFS= read -r line; do
            [[ -z "$line" ]] && continue
            observed=$(( observed + 1 ))
            name="${line%|*}"
            state="${line##*|}"
            case "${state^^}" in
                SUCCESS|NEUTRAL|SKIPPED)
                    ;;
                FAILURE|ERROR|CANCELLED|TIMED_OUT|ACTION_REQUIRED|STARTUP_FAILURE|STALE)
                    failed+="${name} (${state}) "
                    ;;
                *)
                    pending+="${name} (${state}) "
                    ;;
            esac
        done < <(check_states)

        if [[ -n "$failed" ]]; then
            echo "GH_PR_MERGE_CI_WAIT: red"
            echo "error: status check(s) are RED on PR #$PR_NUMBER: ${failed}" >&2
            echo "       Required contexts could not be enumerated (issue #610), but a red" \
                 "check is authoritative on its own - fix CI and push again." >&2
            return 1
        fi
        if [[ -z "$pending" ]]; then
            # NOTHING OBSERVED IS NOT GREEN (counter-model review): with no
            # enumerable posture and an empty rollup, the #610 fail-open still
            # proceeds - GitHub enforces the posture at squash time - but the
            # marker must not claim a check passed when none was seen.
            # Decided from THE SNAPSHOT JUST CLASSIFIED (counter-model review,
            # pass 2) - a second read could differ from the one judged green.
            if (( observed > 0 )); then
                echo "GH_PR_MERGE_CI_WAIT: green"
            else
                echo "GH_PR_MERGE_CI_WAIT: none-observed"
            fi
            if (( announced && observed > 0 )); then
                echo "note: reported check(s) are green; merging." >&2
            fi
            return 0
        fi
        wait_budget_left "$i" || break
        if (( announced == 0 )); then
            echo "note: required status-check contexts are not enumerable for PR" \
                 "#$PR_NUMBER (no classic branch protection and no readable ruleset)" \
                 "- waiting on the check(s) the PR itself reports: ${pending}" >&2
            announced=1
        fi
        sleep "$delay"
    done

    echo "GH_PR_MERGE_CI_WAIT: observed-fail-open"
    echo "note: check(s) still pending on PR #$PR_NUMBER after $(wait_budget_label):" \
         "${pending}" >&2
    echo "      Not treating that as a required-check violation - the posture was never" \
         "enumerable, and GitHub enforces it server-side at squash time. Attempting the" \
         "merge (issue #610)." >&2
    return 0
}

# Resolve the Woodpecker repo id once (issue #717). Sets WOODPECKER_REPO_ID /
# WOODPECKER_SERVER_RESOLVED on success. Fails (return 1) - and stays failed
# for the rest of the run - on a missing token, a missing curl/jq, or an
# unresolvable repo; every caller must treat that as "skip the queue wait
# entirely", never as a merge blocker.
WOODPECKER_REPO_ID=""
WOODPECKER_SERVER_RESOLVED=""
woodpecker_repo_id() {
    [[ ",$FLOW_MERGE_LANES," == *,woodpecker,* ]] || return 1
    [[ -n "$WOODPECKER_REPO_ID" ]] && return 0
    [[ -z "${WOODPECKER_API_TOKEN:-}" ]] && return 1
    command -v "$CURL_BIN" >/dev/null 2>&1 || return 1
    command -v jq >/dev/null 2>&1 || return 1
    local server repo_full raw id
    server="${WOODPECKER_SERVER:-${WOODPECKER_HOST:-}}"
    [[ -n "$server" ]] || return 1
    repo_full=$("$GH_BIN" repo view --json nameWithOwner --jq '.nameWithOwner' 2>/dev/null)
    [[ -z "$repo_full" ]] && return 1
    raw=$(printf 'Authorization: Bearer %s\n' "$WOODPECKER_API_TOKEN" | "$CURL_BIN" -sf -H @- \
        -H "Accept: application/json" "${server}/api/repos/lookup/${repo_full}" 2>/dev/null) || return 1
    id=$(jq -r '.id // empty' <<<"$raw" 2>/dev/null)
    [[ -z "$id" || "$id" == "null" ]] && return 1
    WOODPECKER_REPO_ID="$id"
    WOODPECKER_SERVER_RESOLVED="$server"
    return 0
}

# The status ("pending" | "running" | "success" | "failure" | ...) of the
# Woodpecker pipeline for the current HEAD commit - the PR's pushed head,
# under the same HEAD-is-PR-head assumption the #716 trailer relies on.
# Prints nothing (and the caller must fail-open) on any unreadable input.
woodpecker_pipeline_status() {
    local sha raw
    sha=$("$GIT_BIN" rev-parse HEAD 2>/dev/null)
    [[ -z "$sha" ]] && return 1
    raw=$(printf 'Authorization: Bearer %s\n' "$WOODPECKER_API_TOKEN" | "$CURL_BIN" -sf -H @- \
        -H "Accept: application/json" \
        "${WOODPECKER_SERVER_RESOLVED}/api/repos/${WOODPECKER_REPO_ID}/pipelines?per_page=5" 2>/dev/null) || return 1
    jq -r --arg sha "$sha" '[.[] | select(.commit == $sha)] | .[0].status // empty' <<<"$raw" 2>/dev/null
}

# Wait out a QUEUED Woodpecker pipeline on its OWN bounded budget, before the
# required-check poll below starts counting (issue #717). Entirely advisory:
# an unresolvable token/repo/pipeline, or a status that already left "pending",
# returns immediately - callers get the unchanged pre-#717 poll either way.
wait_out_woodpecker_queue() {
    woodpecker_repo_id || return 0
    local attempts="${GH_PR_MERGE_QUEUE_WAIT_ATTEMPTS:-30}"
    local delay="${GH_PR_MERGE_QUEUE_WAIT_DELAY:-10}"
    local i status announced=0
    for ((i = 1; i <= attempts; i++)); do
        status=$(woodpecker_pipeline_status)
        [[ -z "$status" || "$status" != "pending" ]] && return 0
        if (( announced == 0 )); then
            echo "note: Woodpecker pipeline for PR #$PR_NUMBER is queued (not yet" \
                 "running) - waiting it out before starting the required-check poll" \
                 "budget (issue #717)." >&2
            announced=1
        fi
        (( i < attempts )) && sleep "$delay"
    done
    return 0
}

# Issue #852: say whether the post-merge CLEANUP completed, as a marker a
# caller can read, because `MERGE_EXIT=0` answers "did the merge happen" and
# not "did the merge complete". #851 closed the one known cause of an
# incomplete cleanup (a sibling worktree holding the branch); it did not give
# anyone a way to notice a DIFFERENT cause, and until now the delete's result
# was discarded by `|| true` and printed nothing at all - so a second cause
# would have been found the way the first was, by accident.
#
# NEVER flips the exit code. The merge has already landed and is not undone by
# a leftover branch, so turning this into a failure would make callers treat a
# successful merge as a failed one - the same judgement `GH_PR_MERGE_COMPLETENESS`
# already makes one function below, and `/flow:auto` Step 6's "0 means proceed"
# contract stays intact.
#
# Deliberately NOT named GH_PR_MERGE_COMPLETENESS: that marker exists and means
# something else (did the landed squash touch only paths in the PR's file list).
# Two different questions under one marker name would make both unreadable.
report_branch_cleanup() {
    echo "GH_PR_MERGE_CLEANUP: $1"
    case "$1" in
        incomplete)
            echo "warning: PR #$PR_NUMBER MERGED but its remote branch '$BRANCH' is STILL" >&2
            echo "         PRESENT after the delete attempt (issue #852) - the merge landed," >&2
            echo "         the cleanup did not. Nothing is broken; a stale branch is left:" >&2
            echo "         git push origin --delete $BRANCH" >&2
            ;;
        preserved)
            echo "warning: PR #$PR_NUMBER was already MERGED, but its remote branch '$BRANCH' now" >&2
            echo "         points at a commit that is NOT the merged head (issue #1262) - it was" >&2
            echo "         pushed to or recreated after the merge. It was left in place:" >&2
            echo "         git ls-remote --heads origin $BRANCH" >&2
            ;;
        unknown)
            echo "warning: PR #$PR_NUMBER MERGED but whether its remote branch '$BRANCH' was" >&2
            echo "         deleted could NOT be established (issue #852) - the delete failed" >&2
            echo "         and the remote was unreadable on re-check. Do not assume either:" >&2
            echo "         git ls-remote --heads origin $BRANCH" >&2
            ;;
    esac
    return 0
}

# Post-merge completeness verification (issue #657): the landed squash commit
# must touch ONLY paths in the PR's own file list. A violation is LOUD but never
# flips the exit code - the merge already landed, so this is a signal to
# investigate, not a failure to report (the #610 loud-never-obstructive posture).
# Honestly scoped: it catches base-race/squash contamination, NOT a collapse
# whose damage is inside the file list - that guard lives at collapse time.
# Fail-open per component: any unreadable input prints `skipped`, never silence.
verify_completeness() {
    local root merge_sha files landed extras path
    local expected listed
    root=$("$GIT_BIN" rev-parse --show-toplevel 2>/dev/null)
    merge_sha=$("$GH_BIN" pr view "$PR_NUMBER" --json mergeCommit --jq '.mergeCommit.oid' 2>/dev/null)
    # THE WHOLE FILE LIST, AND PROOF THAT IT IS WHOLE (issue #1262). `gh pr view
    # --json files` stops at 100 entries with no error and no marker, so on a
    # 150-file PR every landed path past the 100th read as OUTSIDE the PR's own
    # file list: a false `violation` against the PR's own work. The REST listing
    # paginates, and its length is checked against the PR's `changedFiles` - a
    # listing shorter than the PR is an incomplete population, and an incomplete
    # population cannot convict a landed path of being foreign.
    files=$("$GH_BIN" api "repos/{owner}/{repo}/pulls/$PR_NUMBER/files" --paginate \
        --jq '.[].filename' 2>/dev/null)
    if [[ -z "$root" || -z "$merge_sha" || "$merge_sha" == "null" || -z "$files" ]]; then
        echo "GH_PR_MERGE_COMPLETENESS: skipped"
        return 0
    fi
    expected=$("$GH_BIN" pr view "$PR_NUMBER" --json changedFiles --jq '.changedFiles' 2>/dev/null)
    listed=$(grep -c . <<<"$files")
    if ! [[ "$expected" =~ ^[0-9]+$ ]]; then
        echo "GH_PR_MERGE_COMPLETENESS: skipped (changedFiles unreadable; ${listed} path(s) listed)"
        return 0
    fi
    if (( listed < expected )); then
        echo "GH_PR_MERGE_COMPLETENESS: skipped (file list incomplete: ${listed} of ${expected})"
        return 0
    fi
    "$GIT_BIN" -C "$root" fetch origin --quiet 2>/dev/null || true
    if ! landed=$("$GIT_BIN" -C "$root" diff --name-only "${merge_sha}^" "$merge_sha" 2>/dev/null); then
        echo "GH_PR_MERGE_COMPLETENESS: skipped"
        return 0
    fi
    extras=""
    while IFS= read -r path; do
        [[ -z "$path" ]] && continue
        if ! grep -qxF "$path" <<<"$files"; then
            extras+="$path"$'\n'
        fi
    done <<<"$landed"
    if [[ -n "$extras" ]]; then
        echo "GH_PR_MERGE_COMPLETENESS: violation"
        echo "warning: the landed squash ${merge_sha:0:7} touched path(s) OUTSIDE PR #$PR_NUMBER's" >&2
        echo "         file list (issue #657) - the merge landed, but investigate before building on it:" >&2
        printf '%s' "$extras" | sed 's/^/         unexpected: /' >&2
    else
        echo "GH_PR_MERGE_COMPLETENESS: ok"
    fi
    return 0
}

# The post-merge tail, as a function so a PR that is ALREADY merged when this
# helper is invoked can run it without a squash (issue #1262). It records the
# landed head, deletes and verifies the remote branch, and checks completeness;
# `merge_exit` must be set by the caller. It always ends the process with 0.
finish_merged() {
    coordination_merge_request finish || exit "$?"
    if [[ $merge_exit -ne 0 ]]; then
        echo "note: gh exited $merge_exit but PR #$PR_NUMBER is MERGED - a local" \
             "post-merge step failed, not the merge itself. Continuing." >&2
    fi

    # Record that the PR's head commit LANDED, before the delete below destroys
    # the only other evidence (issue #916).
    #
    # THE DEFECT THIS CLOSES. `worktree-remove.sh`'s #905 unpushed check asks
    # `git log HEAD --not --remotes`. After a SQUASH merge the branch's commits
    # are rewritten onto main under a different sha, so they are ancestors of
    # nothing; the verdict then rests entirely on `refs/remotes/origin/<branch>`
    # surviving, and the `push --delete` further below removes it. This
    # repository squash-merges exclusively, so every merged worktree read as
    # holding unreachable commits and #887's sweep removed NOTHING.
    #
    # WHY HERE. Offline git holds no evidence after the delete and no wider ref
    # pattern recovers it, so the answer has to come from the one caller that
    # both KNOWS the branch landed and destroys the proof. That is this block.
    #
    # WHAT MAKES IT SAFE IS THE OID, NOT THE CLEANUP. `git branch -D` does clear
    # `branch.<name>.*`, but `git update-ref -d refs/heads/<name>` does NOT -
    # measured - so a record CAN outlive the ref it describes. It is harmless
    # anyway because the reader accepts it only when it equals HEAD exactly: a
    # surviving record names an OID that genuinely landed, so if HEAD matches
    # the claim is true, and if HEAD differs it is refused. Do not "simplify"
    # this to a boolean or key it on the branch name - the OID is the whole
    # guarantee, and the cleanup is a convenience that does not always happen.
    #
    # RECORD THE PR'S HEAD, NOT THE LOCAL TIP (cross-model review on #916).
    # `MERGED` establishes that the PR's REMOTE head landed. The local branch
    # can be ahead of it - a commit made after the push, or one that landed
    # while the merge waited on checks - and recording the local tip would
    # mark that unmerged commit as landed. The reader then finds an exact HEAD
    # match, says `landed`, and deletes the worktree holding the only copy:
    # the #899 data-loss path, reopened by the fix for its false refusal.
    #
    # So the OID comes from GitHub, and it is accepted only if the PR's head
    # branch IS this branch - a wrong PR number must record nothing rather
    # than a foreign OID under this branch's name. A local branch that has
    # moved past the recorded head will not equal it, and the reader refuses:
    # that is the protection working, not a gap.
    #
    # Fails open in both directions: unreadable or mismatched metadata writes
    # nothing, and a failed write never fails the merge. A missing record means
    # the reader falls through to today's refusal, which is the safe direction.
    pr_head=$("$GH_BIN" pr view "$PR_NUMBER" --json headRefName,headRefOid \
        --jq '.headRefName + " " + .headRefOid' 2>/dev/null) || pr_head=""
    pr_head_name="${pr_head%% *}"
    pr_head_oid="${pr_head#* }"
    if [[ -n "$pr_head" && "$pr_head_name" == "$BRANCH" \
          && "$pr_head_oid" =~ ^[0-9a-f]{40}$ ]]; then
        "$GIT_BIN" config "branch.${BRANCH}.cpp-merged-head" "$pr_head_oid" 2>/dev/null || true
    fi

    # Verify the remote branch is actually gone rather than predicting it from
    # which worktree invoked us (issue #848) - --delete-branch silently can't
    # reach it from a sibling worktree holding the same branch, and a local
    # post-merge failure above can mask our own manual delete too. One check
    # replaces both the old in_linked_worktree-gated sites; it runs whenever
    # the PR actually merged, regardless of exit code or invoking worktree.
    #
    # `ls-remote --exit-code` has THREE outcomes, not two, and they must NOT
    # collapse into one branch: exit 0 means the ref is still there (delete
    # it); exit 2 is git's own signal for "no such ref" (already gone,
    # nothing to do); anything else (128 for an unreachable remote, a
    # transient auth failure, ...) means we don't actually know - and reading
    # "unknown" as "already gone" would silently reintroduce the very orphan
    # this fix exists to close. So only a DEFINITIVE absence (rc == 2) skips
    # the delete; every other outcome attempts it, and the attempt is
    # harmless (`|| true`) if the branch really was already gone. Do not
    # simplify this to `-eq 0` or `! ... ; then` - that puts 2 and 128 back
    # on the same branch, which is the bug.
    rc=0
    remote_line=$("$GIT_BIN" ls-remote --exit-code --heads origin "$BRANCH" 2>/dev/null) || rc=$?
    remote_tip="${remote_line%%[[:space:]]*}"
    cleanup="ok"
    lease=()
    # ON THE ALREADY-MERGED PATH, DELETE ONLY THE COMMIT THAT MERGED (issue #1262,
    # counter-model review). Straight after our own squash the remote branch IS
    # the PR head. Invoked on a PR that merged earlier, it may not be: the branch
    # can have been pushed to again, or recreated for new work, since. So there
    # the delete requires the remote tip to equal the merged head, and carries a
    # lease on it so a push racing the delete is not destroyed either. A tip that
    # moved is `preserved`; one that cannot be read is `unknown` - never deleted.
    if [[ "${1:-fresh}" == "already" && $rc -ne 2 ]]; then
        # A shared commit is not a shared identity (counter-model review, pass
        # 2): an unrelated branch can point at the merged commit too, so the
        # branch being deleted must also BE the PR's head branch.
        if [[ $rc -ne 0 || ! "$remote_tip" =~ ^[0-9a-f]{40}$ || ! "$pr_head_oid" =~ ^[0-9a-f]{40}$ \
              || "$pr_head_name" != "$BRANCH" ]]; then
            cleanup="unknown"
        elif [[ "$remote_tip" != "$pr_head_oid" ]]; then
            cleanup="preserved"
        else
            lease=("--force-with-lease=refs/heads/${BRANCH}:${remote_tip}")
        fi
    fi
    if [[ $rc -ne 2 && "$cleanup" == "ok" ]]; then
        if ! "$GIT_BIN" push origin --delete "$BRANCH" ${lease+"${lease[@]}"} >/dev/null 2>&1; then
            # The delete did not succeed. Do NOT infer from that what is on the
            # remote - ask it, for the same reason the check above does: a
            # failed push and an absent branch are different facts, and one of
            # the ways a push "fails" is racing someone who deleted it first.
            # Re-checked ONLY here, never on the success path: `push --delete`
            # returning 0 is the remote's own answer, while an ls-remote taken
            # immediately after a successful delete can still observe the ref
            # and would report a false `incomplete`.
            vrc=0
            "$GIT_BIN" ls-remote --exit-code --heads origin "$BRANCH" >/dev/null 2>&1 || vrc=$?
            case $vrc in
                2) cleanup="ok" ;;
                0) cleanup="incomplete" ;;
                *) cleanup="unknown" ;;
            esac
        fi
    fi
    report_branch_cleanup "$cleanup"

    verify_completeness
    echo "merged"
    exit 0
}

# ALREADY MERGED BEFORE WE STARTED (issue #1262). A squash puts the branch's work
# on the base under a NEW sha, so the branch will never contain the commit that
# carries its own work: every base guard below reads a merged PR as "behind" and
# printed "merge origin/main and re-gate" - a full gate cycle spent on a closed PR,
# repeated for as long as the base kept moving (seen: four in thirty minutes).
# The PR's state is the fact that decides it, so read it first. A separate
# `--json state,number` query from the post-merge one on purpose: the two ask
# about different moments. Unreadable state falls through to the normal path.
PR_STATE_BEFORE=$("$GH_BIN" pr view "$PR_NUMBER" --json state,number --jq '.state' 2>/dev/null)
if [[ "$PR_STATE_BEFORE" == "MERGED" ]]; then
    echo "GH_PR_MERGE_ALREADY_MERGED: $PR_NUMBER"
    echo "note: PR #$PR_NUMBER is ALREADY MERGED - nothing to squash, and no base guard" >&2
    echo "      applies (a squash-merged branch never contains its own landed commit)." >&2
    echo "      Running the post-merge cleanup and completeness checks only (issue #1262)." >&2
    merge_exit=0
    finish_merged already
fi

# The live merge preflight is distinct from deterministic quality/enrolment gates.
# A SELECTED missing host capability stops; unknown (including containers) warns.
_host_path=$("$GIT_BIN" rev-parse --show-toplevel 2>/dev/null) || _host_path=""
[[ -n "$_host_path" ]] || _host_path="$PWD"
_host_report=""
if [[ -n "${GH_PR_MERGE_HOST_PREFLIGHT:-}" ]]; then
    _host_report=$("$GH_PR_MERGE_HOST_PREFLIGHT" "$_host_path")
    _host_rc=$?
else
    _host_report=$(python3 -I - "${BASH_SOURCE[0]}" "$_host_path" <<'PYCODE'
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
            code = "import sys; sys.path.insert(0, sys.argv[1]); from lib.cicd.flow import host_preflight_main; raise SystemExit(host_preflight_main(sys.argv[3]))"
            os.execv(str(runtime), [str(runtime), "-I", "-c", code, str(root), str(script), *sys.argv[2:]])
        sys.path.insert(0, str(root))
        from lib.cicd.flow import host_preflight_main
        raise SystemExit(host_preflight_main(sys.argv[2]))
print("flow-host-preflight: CPP provider reader unavailable; restore the CPP installation", file=sys.stderr)
print("FLOW_CI_HOST: unknown (project provider unreadable)")
raise SystemExit(2)
PYCODE
    )
    _host_rc=$?
fi
printf '%s\n' "$_host_report"
FLOW_MERGE_LANES=$(sed -n 's/^FLOW_CI_HOST_LANES: //p' <<<"$_host_report")
if [[ "$_host_rc" -ne 0 || -z "$FLOW_MERGE_LANES" ]]; then
    echo "GH_PR_MERGE_HOST_PREFLIGHT: stop" >&2
    echo "CLEAN STOP: recorded provider/host preflight refused this merge; refresh with /cpp:init Tier 4 on the host." >&2
    exit 13
fi
echo "GH_PR_MERGE_HOST_PREFLIGHT: proceed"

if ! poll_mergeable; then
    exit 1
fi

# Resolve the PR base once for every feature that needs it. A failed or empty
# metadata read remains fail-open at each caller; GitHub is the final arbiter.
PR_BASE_BRANCH=$("$GH_BIN" pr view "$PR_NUMBER" --json baseRefName --jq '.baseRefName' 2>/dev/null)

# A LOCAL CHECKOUT OF THIS BRANCH THAT IS NOT AT THE PR HEAD (issue #1262).
# GitHub's view of a PR - BEHIND, green, mergeable - cannot tell an abandoned PR
# from one a session is mid-finish on: measured, a PR read as stale while a
# worktree held its branch one merge ahead of the pushed head, running the gate
# before pushing. Merging then lands the stale head and the author finds out as
# a conflict on their own branch. The cheap, decisive comparison is local:
# every worktree of THIS repository that has the PR's head branch checked out
# must be at the PR's head commit. It sees this host only - a checkout on
# another machine is out of reach, and that limit is stated rather than implied.
# Fail-open: an unreadable PR head or worktree list checks nothing and says so.
check_local_divergence() {
    local pr_head head_name head_oid line wt="" wt_head="" wt_branch="" diverged="" listing
    local matched=0 cross
    pr_head=$("$GH_BIN" pr view "$PR_NUMBER" --json headRefName,headRefOid \
        --jq '.headRefName + " " + .headRefOid' 2>/dev/null) || pr_head=""
    head_name="${pr_head%% *}"
    head_oid="${pr_head#* }"
    if [[ -z "$pr_head" || ! "$head_oid" =~ ^[0-9a-f]{40}$ ]]; then
        echo "GH_PR_MERGE_LOCAL_DIVERGENCE: skipped (PR head unreadable)"
        return 0
    fi
    # A FORK PR'S BRANCH IS NOT OURS (counter-model review). Its head branch lives
    # in another repository, so a local branch of the same name here is a
    # neighbour's, and a sha difference proves nothing about the PR.
    # Compared only when GitHub says EXPLICITLY that the PR is not a fork
    # (counter-model review, pass 2): an unreadable answer is not "same repo".
    cross=$("$GH_BIN" pr view "$PR_NUMBER" --json isCrossRepository --jq '.isCrossRepository' 2>/dev/null)
    if [[ "$cross" == "true" ]]; then
        echo "GH_PR_MERGE_LOCAL_DIVERGENCE: skipped (fork PR - its head branch is not this repository's)"
        return 0
    elif [[ "$cross" != "false" ]]; then
        echo "GH_PR_MERGE_LOCAL_DIVERGENCE: skipped (isCrossRepository unreadable)"
        return 0
    fi
    # A FAILED LISTING IS NOT AN EMPTY ONE (counter-model review). Read into a
    # variable so the status is seen; a process substitution would discard it,
    # and a failed `git worktree list` would then print the same `0` as a
    # checked, clean population.
    if ! listing=$("$GIT_BIN" worktree list --porcelain 2>/dev/null); then
        echo "GH_PR_MERGE_LOCAL_DIVERGENCE: skipped (worktree list unreadable)"
        return 0
    fi
    while IFS= read -r line; do
        case "$line" in
            "worktree "*) wt="${line#worktree }"; wt_head=""; wt_branch="" ;;
            "HEAD "*)     wt_head="${line#HEAD }" ;;
            "branch refs/heads/"*)
                wt_branch="${line#branch refs/heads/}"
                if [[ "$wt_branch" == "$head_name" && -n "$wt_head" ]]; then
                    matched=$(( matched + 1 ))
                    # \037 (unit separator), never a space: a worktree path can
                    # contain spaces, and #698/#700 forbid whitespace-IFS reads.
                    [[ "$wt_head" != "$head_oid" ]] && diverged+="$wt"$'\037'"$wt_head"$'\n'
                fi
                ;;
        esac
    done <<<"$listing"
    if [[ -z "$diverged" ]]; then
        # Say what was examined: "no checkout holds the branch" and "every
        # checkout that holds it is at the head" are both clean, and different.
        echo "GH_PR_MERGE_LOCAL_DIVERGENCE: 0 (${matched} local checkout(s) of '$head_name', all at the PR head)"
        return 0
    fi
    echo "GH_PR_MERGE_LOCAL_DIVERGENCE: $(grep -c . <<<"$diverged")"
    if (( ALLOW_LOCAL_DIVERGENCE )); then
        echo "warning: override consumed: --allow-local-divergence bypassed the issue #1262 local-checkout check for PR #$PR_NUMBER." >&2
        return 0
    fi
    echo "CLEAN STOP: a local checkout holds '$head_name' at a commit that is NOT the PR's head (issue #1262)." >&2
    echo "  PR #$PR_NUMBER head on GitHub: $head_oid" >&2
    while IFS=$'\037' read -r wt wt_head; do
        [[ -n "$wt" ]] && echo "  $wt is at $wt_head" >&2
    done <<<"$diverged"
    echo "  A session may be mid-finish there (committed or merged, not yet pushed). Merging now" >&2
    echo "  lands the PR head, not that work. Push it, or discard it, then re-run the merge." >&2
    echo "  This sees this host only. Conscious override: re-run with --allow-local-divergence." >&2
    exit 9
}
check_local_divergence

# Pre-squash deletion surfacing (issue #657): print every path this PR deletes
# vs its base BEFORE the squash - and before the (possibly long) required-check
# wait, so the signal is out while there is still time to act on it - as one
# greppable marker line. Fail-open: an unreadable root/base/diff prints
# `skipped`, never silence and never a block. Ref-scoped reads only -
# `git -C <root>` with full refs, no bare relative pathspecs (the #657
# companion finding: a cwd-drifted relative pathspec reads as an empty diff,
# which is indistinguishable from "no deletions").
surface_deletions() {
    local root deletions n
    root=$("$GIT_BIN" rev-parse --show-toplevel 2>/dev/null)
    if [[ -z "$root" || -z "$PR_BASE_BRANCH" ]]; then
        echo "GH_PR_MERGE_DELETIONS: skipped"
        return 0
    fi
    "$GIT_BIN" -C "$root" fetch origin "$PR_BASE_BRANCH" --quiet 2>/dev/null || true
    if ! deletions=$("$GIT_BIN" -C "$root" diff --name-only --diff-filter=D "origin/${PR_BASE_BRANCH}...HEAD" 2>/dev/null); then
        echo "GH_PR_MERGE_DELETIONS: skipped"
        return 0
    fi
    deletions=$(printf '%s\n' "$deletions" | sed '/^$/d')
    if [[ -z "$deletions" ]]; then
        echo "GH_PR_MERGE_DELETIONS: 0"
        return 0
    fi
    n=$(printf '%s\n' "$deletions" | wc -l | tr -d ' ')
    echo "GH_PR_MERGE_DELETIONS: $n $(printf '%s\n' "$deletions" | tr '\n' ' ' | sed 's/ $//')"
    echo "warning: this squash will land $n deletion(s) vs origin/${PR_BASE_BRANCH} - confirm they are" >&2
    echo "         intended by PR #$PR_NUMBER, not a collapse onto a moved base (issue #657):" >&2
    printf '%s\n' "$deletions" | sed 's/^/         deleted: /' >&2
    if [[ "${GH_PR_MERGE_STRICT_DELETIONS:-0}" == "1" ]]; then
        echo "CLEAN STOP: GH_PR_MERGE_STRICT_DELETIONS=1 and the PR deletes files - not merging (issue #657)." >&2
        echo "  The PR is left open and untouched. Review the paths above; if the deletions are" >&2
        echo "  intended, re-run without strict mode." >&2
        exit 4
    fi
    return 0
}

# Retarget open stacked children BEFORE the squash can delete their base branch
# (poker-measure#405). GitHub's API/CLI path closes an open PR when its base ref
# is deleted; only the web-UI merge flow retargets it automatically. Enumeration
# and default-branch resolution are advisory reads, so either failing prints
# `skipped` and never blocks the merge (#610 posture). Each edit is independently
# fail-open so one unreadable child cannot strand the rest.
retarget_stacked_children() {
    local listed default_branch child n
    local -a children=() retargeted=()

    if ! listed=$("$GH_BIN" pr list --state open --base "$BRANCH" --json number \
        --jq '.[].number' 2>/dev/null); then
        echo "GH_PR_MERGE_STACKED_RETARGET: skipped"
        return 0
    fi
    while IFS= read -r child; do
        [[ -n "$child" ]] && children+=("$child")
    done <<<"$listed"
    if (( ${#children[@]} == 0 )); then
        echo "GH_PR_MERGE_STACKED_RETARGET: 0"
        return 0
    fi

    if ! default_branch=$("$GH_BIN" repo view --json defaultBranchRef \
        --jq '.defaultBranchRef.name' 2>/dev/null) || \
        [[ -z "$default_branch" || "$default_branch" == "null" ]]; then
        echo "GH_PR_MERGE_STACKED_RETARGET: skipped"
        return 0
    fi

    for child in "${children[@]}"; do
        # The list is base-filtered, so every returned child's observed base is
        # BRANCH. If that is already the resolved default, there is nothing to do.
        [[ "$BRANCH" == "$default_branch" ]] && continue
        if "$GH_BIN" pr edit "$child" --base "$default_branch" >/dev/null 2>&1; then
            retargeted+=("$child")
        else
            echo "warning: failed to retarget stacked child PR #$child from '$BRANCH'" \
                 "to '$default_branch' before branch deletion (poker-measure#405); continuing." >&2
        fi
    done

    n=${#retargeted[@]}
    if (( n == 0 )); then
        echo "GH_PR_MERGE_STACKED_RETARGET: 0"
        return 0
    fi
    echo "GH_PR_MERGE_STACKED_RETARGET: $n ${retargeted[*]}"
    echo "note: retargeted stacked child PR(s) ${retargeted[*]} from '$BRANCH' to" \
         "'$default_branch' before deleting '$BRANCH' (poker-measure#405), so GitHub" \
         "does not auto-close them when their base branch is removed." >&2
    return 0
}

# Every close/fix/resolve-keyword surface for this squash (issue #794): the
# title and body this script sends as --subject/--body, PLUS every commit
# subject on the PR branch. The squash composes its message from the PR's own
# commits whenever neither --subject nor --body is supplied (issue #716 above),
# and GitHub's own closing-issue linking already reads every commit in the PR
# independently of that - so a `git commit -m` typed inline is exactly as much
# a closing surface as the PR description, and it never passes through
# whatever review the body gets. Populates the parallel global arrays
# CLOSE_SCAN_SOURCES (a label per entry: title, body, commit:<short-sha>) and
# CLOSE_SCAN_TEXTS (that entry's text) for both close-keyword guards to share.
# Fail-open on an unreadable commit list (network hiccup, PR closed mid-run):
# title/body are always scanned regardless.
CLOSE_SCAN_SOURCES_LOADED=0
close_keyword_scan_sources() {
    # Memoized: both guards call this, and the commit-list fetch is a real
    # gh API round trip - do it once per run, not once per guard.
    (( CLOSE_SCAN_SOURCES_LOADED )) && return 0
    CLOSE_SCAN_SOURCES=(title body)
    CLOSE_SCAN_TEXTS=("$SQUASH_TITLE" "${SQUASH_BODY:-}")
    local commit_out sha subject
    # \037 (unit separator), never a whitespace char, is this repo's field
    # separator for exactly this reason (issues #698/#700): a tab- or
    # space-delimited `read` shifts fields silently - never an error - the
    # instant a commit subject happens to contain that same whitespace char.
    commit_out=$("$GH_BIN" pr view "$PR_NUMBER" --json commits \
        --jq '.commits[] | (.oid // "") + "" + (.messageHeadline // "")' 2>/dev/null) || commit_out=""
    while IFS=$'\037' read -r sha subject; do
        [[ -z "$sha" && -z "$subject" ]] && continue
        CLOSE_SCAN_SOURCES+=("commit:${sha:0:7}")
        CLOSE_SCAN_TEXTS+=("$subject")
    done <<< "$commit_out"
    CLOSE_SCAN_SOURCES_LOADED=1
}

# Negated issue-closing keywords (issues #726 and #772): GitHub's matcher sees
# the literal trigger even in "does not close #N", so a disclaimer silently
# closes the issue after merge. Trim each prefix at sentence and clause
# boundaries, then require the negation to be adjacent to the close/fix/resolve
# keyword with no more than two intervening words. Stop before either squash
# call. The per-merge override is deliberately loud so consuming it leaves an
# audit trail.
guard_negated_close_keywords() {
    local keyword_re auxiliary_re negation_re source text entry offset match issue
    # shellcheck disable=SC2178  # found is a scalar flag here; a same-named array lives in another function (#972)
    local after prefix suffix context found=0 idx
    local en_dash=$'\xE2\x80\x93' em_dash=$'\xE2\x80\x94' apostrophe=$'\xE2\x80\x99'
    # grep -b reports byte offsets, so keep Bash and the grep children byte-oriented.
    local -x LC_ALL=C
    # `(?:[\w.-]+/[\w.-]+)?` before `#` (issue #1412) recognizes GitHub's
    # cross-repo closing syntax, `owner/repo#N` - without it, "Does not close
    # cooneycw/kyle#99" matched NOTHING, so this guard never saw it at all and
    # the merge proceeded, the same class of silent-close #726 exists to stop,
    # just invisible to the regex rather than defeated by negation.
    # LOOSER than real GitHub owner/repo naming rules, deliberately (counter-
    # model review): `\w` admits an underscore, which a GitHub owner name
    # never contains, so a string shaped like "foo_bar/repo#N" that is not
    # actually a valid cross-repo reference can still trigger a refusal. The
    # error direction is the safe one for a guard - a spurious refusal costs
    # a human a look, same as the other near-miss shapes these two guards
    # already accept catching too broadly rather than too narrowly.
    keyword_re='(?i)\b(?:close(?:s|d)?|fix(?:es|ed)?|resolve(?:s|d)?)\b:?\s*(?:[\w.-]+/[\w.-]+)?#[[:digit:]]+'
    auxiliary_re='does|do|did|will|would|shall|should|can|could|must|may|might|is|are|was|were|be|been|has|have|had'
    negation_re="(?i)(?:\\b(?:(?:${auxiliary_re})\\h+not|not|never|no)\\b|\\b[[:alpha:]]+n(?:'|${apostrophe})t\\b)(?:\\h+[[:alpha:]]+){0,2}\\h*$"

    # SCAN EACH SOURCE AS ONE TEXT, NOT LINE BY LINE (issue #1191). The keyword
    # pattern above already tolerates a newline between the keyword and `#N`
    # (`\s*`), but feeding it one line at a time meant it could never be handed
    # both halves. Measured on the real body from cooneycw/kyle PR #1313:
    # line-by-line scanning yields ZERO matches while the identical pattern over
    # the whole text matches. `grep -Pob` reports PER-LINE offsets even on
    # multi-line input, so `-z` is what makes the whole source one record and
    # the offsets text-relative.
    #
    # The hazard shape: a markdown heading ending on the keyword, then the
    # reference opening the paragraph below it. That is the most idiomatic way
    # to write a disclaimer, which is why it is the highest-risk placement.
    #
    # WIDENING THE MATCH SPAN DOES NOT WIDEN THE NEGATION WINDOW, and that is
    # what keeps issue #772 intact: #772 narrowed this guard because it fired on
    # any negation earlier in the sentence and blocked valid merges. NEWLINE is
    # therefore part of the prefix trim set below, so the window still cannot
    # reach past the keyword's own line.
    #
    # REVERSAL TRIGGER, pre-committed rather than decided later under pressure:
    # if valid merges start being refused after this, narrow the SPAN to the
    # enclosing markdown block. Do NOT restore line-orientation - that is the
    # blindness this issue exists to remove. The allow-side cases that would go
    # red first are test_distant_not_in_issue_771_title_does_not_block_merge,
    # test_distant_no_in_summary_clause_does_not_block_merge and
    # test_plain_close_keyword_passes.
    close_keyword_scan_sources
    for idx in "${!CLOSE_SCAN_SOURCES[@]}"; do
        source="${CLOSE_SCAN_SOURCES[$idx]}"
        text="${CLOSE_SCAN_TEXTS[$idx]}"
        while IFS= read -r -d '' entry; do
            [[ -z "$entry" ]] && continue
            offset=${entry%%:*}
            match=${entry#*:}
            prefix=${text:0:offset}
            prefix=${prefix##*$'\n'}
            prefix=${prefix##*[.!?,;:()]}
            prefix=${prefix##*"$en_dash"}
            prefix=${prefix##*"$em_dash"}
            if ! printf '%s\n' "$prefix" | grep -Pqi "$negation_re"; then
                continue
            fi
            issue=${match##*#}
            after=$(( offset + ${#match} ))
            suffix=${text:after:30}
            suffix=${suffix%%[.!?]*}
            suffix=${suffix%%$'\n'*}
            context="${prefix}${match}${suffix}"
            printf 'GH_PR_MERGE_NEGATED_CLOSE: %s matched #%s in "%s"\n' \
                "$source" "$issue" "$context" >&2
            # shellcheck disable=SC2178  # found is a scalar flag here; a same-named array lives in another function (#972)
            found=1
        done < <(printf '%s' "$text" | grep -Pzob "$keyword_re" || true)
    done

    (( found == 0 )) && return 0
    if (( ALLOW_NEGATED_CLOSE )); then
        echo "override consumed: --allow-negated-close bypassed the issue #726 negated-close-keyword refusal." >&2
        return 0
    fi
    echo "CLEAN STOP: negated issue-closing keyword detected - not merging (issue #726)." >&2
    echo "  The PR is left open and untouched. Reword without the literal trigger pattern," >&2
    echo "  e.g. '#N remains open for T0xx' instead of 'does not close #N', then re-run." >&2
    exit 5
}

# Classify one close/fix/resolve + #N match as incidental (issue #794): flag
# when #N is immediately followed by a possessive or a slash-compound modifier
# ("closes #N's investigation...", "...the resolved #N/topic finding" -
# checked first and unconditionally, since it stands regardless of what
# precedes the keyword), OR when the keyword is not clause-initial (other
# words precede it in its sentence/clause) AND those words are not a
# recognized adjacent NEGATION - that shape is issue #726's guard's hazard,
# not this one's, and the two must never both fire off the same text asking
# for two different overrides of what is, to a human, one decision. A plain
# "Closes #N" / "Fixes #N" at a line or clause start, with nothing but
# punctuation or another reference after the digits, is a legitimate directive
# and is NOT flagged. $1 = prefix (already trimmed to the nearest clause
# boundary, as guard_negated_close_keywords also does), $2 = the up-to-4-byte
# text immediately following the matched digits. Echoes 1 (incidental) or 0.
_is_incidental_close_match() {
    local prefix="$1" immediate_suffix="$2" apostrophe=$'\xE2\x80\x99'
    local clause_initial_re='^[[:space:]]*(?:[-*+]|[0-9]+[.)])?[[:space:]]*$'
    local bad_suffix_re="(?i)^(?:'s|${apostrophe}s|/[[:alpha:]])"
    local auxiliary_re='does|do|did|will|would|shall|should|can|could|must|may|might|is|are|was|were|be|been|has|have|had'
    local negation_re="(?i)(?:\\b(?:(?:${auxiliary_re})\\h+not|not|never|no)\\b|\\b[[:alpha:]]+n(?:'|${apostrophe})t\\b)(?:\\h+[[:alpha:]]+){0,2}\\h*$"
    # grep sees ZERO lines - never a match, regardless of anchors - on a
    # zero-byte stream, so an empty $prefix/$immediate_suffix (the common,
    # legitimate case) must still be handed to grep AS one empty line, not as
    # no input at all: printf '%s\n' (never bare '%s') makes that distinction
    # for every check below.
    # THE NEGATION TEST NOW COMES FIRST, and this reorder is issue #1191's, not
    # #794's (counter-model review). The possessive test used to be checked
    # first and unconditionally. That was harmless while the scan was
    # line-oriented, because a construction that is BOTH negated and possessive
    # spans a paragraph and neither guard could see it. This change makes such a
    # construction visible, and with the old order BOTH guards fire on it: the
    # operator is refused at exit 5, consciously passes --allow-negated-close,
    # and is refused again at exit 7 for the same sentence. The file's own
    # header forbids exactly that - "the two must never both fire off the same
    # text asking for two different overrides of what is, to a human, one
    # decision."
    #
    # A match carrying an adjacent negation therefore BELONGS to
    # guard_negated_close_keywords, which uses this same negation pattern on this
    # same prefix, so ownership is symmetric rather than a guess. #794's two real
    # shapes ("closes #N's investigation", "the resolved #N/topic finding") are
    # not negated, so neither moves - and the self-check below pins that.
    if printf '%s\n' "$prefix" | grep -Pqi "$negation_re"; then
        echo 0
        return
    fi
    if printf '%s\n' "$immediate_suffix" | grep -Pq "$bad_suffix_re"; then
        echo 1
        return
    fi
    if printf '%s\n' "$prefix" | grep -Pq "$clause_initial_re"; then
        echo 0
        return
    fi
    echo 1
}

# A scan that silently cannot run must never read the same as a scan that ran
# and found nothing (this repo has hit exactly that failure mode: a regex that
# failed to compile printed no output and was indistinguishable from a clean
# result). Before trusting a clean guard_incidental_close_keywords pass, prove
# the classifier still recognizes each concrete shape it exists to catch - the
# not-clause-initial case AND the bad-suffix case, both independently, plus a
# known-legitimate case it must NOT flag. These are calls to the classifier
# directly, never text sent to GitHub, so no real issue number is at risk.
# Exits 8 (a distinct code from every merge-refusal exit) and refuses to
# proceed if the classifier's own answer ever changes.
_incidental_close_selfcheck() {
    local hit_position hit_suffix miss owned
    hit_position=$(_is_incidental_close_match "note: the resolved " "")
    hit_suffix=$(_is_incidental_close_match "" "'s inv")
    miss=$(_is_incidental_close_match "" "")
    # OWNERSHIP (issue #1191): a negated prefix belongs to the #726 guard, so
    # this classifier must decline it even when the suffix is possessive -
    # otherwise one sentence demands two overrides. Pinned here because the
    # ordering that produces it is invisible to the three cases above.
    owned=$(_is_incidental_close_match "## What this does NOT " "'s rem")
    if [[ "$hit_position" != 1 || "$hit_suffix" != 1 || "$miss" != 0 || "$owned" != 0 ]]; then
        echo "GH_PR_MERGE_INCIDENTAL_CLOSE_SELFCHECK: broken - classifier answered" \
             "position=$hit_position suffix=$hit_suffix miss=$miss owned=$owned (expected 1, 1, 0, 0)" >&2
        echo "CLEAN STOP: the incidental-close classifier failed its own self-check - refusing to" >&2
        echo "  trust a clean scan rather than silently merging (issue #794)." >&2
        exit 8
    fi
}

# Incidental proximity still closes issues (issue #794): a close/fix/resolve
# keyword adjacent to #N that is not actually a directive - not negated, #726's
# guard does not see it, but GitHub's proximity matcher does not care that the
# keyword is an adjective or governs a different noun. Same sources as the
# negated guard (title, body, every commit subject), same CLEAN STOP shape, own
# escape hatch.
guard_incidental_close_keywords() {
    local keyword_re source text entry offset match issue idx
    # shellcheck disable=SC2178  # found is a scalar flag here; a same-named array lives in another function (#972)
    local after prefix suffix display_suffix context found=0 immediate_suffix
    local en_dash=$'\xE2\x80\x93' em_dash=$'\xE2\x80\x94'
    local -x LC_ALL=C
    # Same cross-repo widening as guard_negated_close_keywords (issue #1412):
    # `owner/repo#N` must be visible to this guard too, or an incidental
    # cross-repo reference waves through unexamined.
    keyword_re='(?i)\b(?:close(?:s|d)?|fix(?:es|ed)?|resolve(?:s|d)?)\b:?\s*(?:[\w.-]+/[\w.-]+)?#[[:digit:]]+'

    _incidental_close_selfcheck

    close_keyword_scan_sources
    for idx in "${!CLOSE_SCAN_SOURCES[@]}"; do
        source="${CLOSE_SCAN_SOURCES[$idx]}"
        text="${CLOSE_SCAN_TEXTS[$idx]}"
        while IFS= read -r -d '' entry; do
            [[ -z "$entry" ]] && continue
            offset=${entry%%:*}
            match=${entry#*:}
            prefix=${text:0:offset}
            prefix=${prefix##*$'\n'}
            prefix=${prefix##*[.!?,;:()]}
            prefix=${prefix##*"$en_dash"}
            prefix=${prefix##*"$em_dash"}
            issue=${match##*#}
            after=$(( offset + ${#match} ))
            immediate_suffix=${text:after:4}
            # IMMEDIATE means immediate (counter-model review, issue #1191).
            # Now that the match span may cross a newline, this window can too -
            # and `_is_incidental_close_match` tests it with a LINE-oriented grep
            # anchored on `^`, so `printf '%s\n'` on a multi-line value hands grep
            # SEVERAL lines and `^/[[:alpha:]]` matches a later one. Measured: a
            # legitimate directive followed by a paragraph opening "/api ..." was
            # classified as a slash-compound modifier and refused with exit 7,
            # blocking a merge because of a neighbouring paragraph it does not own.
            immediate_suffix=${immediate_suffix%%$'\n'*}
            if [[ "$(_is_incidental_close_match "$prefix" "$immediate_suffix")" != 1 ]]; then
                continue
            fi
            suffix=${text:after:30}
            display_suffix=${suffix%%[.!?]*}
            display_suffix=${display_suffix%%$'\n'*}
            context="${prefix}${match}${display_suffix}"
            printf 'GH_PR_MERGE_INCIDENTAL_CLOSE: %s matched #%s in "%s"\n' \
                "$source" "$issue" "$context" >&2
            # shellcheck disable=SC2178  # found is a scalar flag here; a same-named array lives in another function (#972)
            found=1
        done < <(printf '%s' "$text" | grep -Pzob "$keyword_re" || true)
    done

    (( found == 0 )) && return 0
    if (( ALLOW_INCIDENTAL_CLOSE )); then
        echo "override consumed: --allow-incidental-close bypassed the issue #794 incidental-close-keyword refusal." >&2
        return 0
    fi
    echo "CLEAN STOP: incidental issue-closing keyword detected - not merging (issue #794)." >&2
    echo "  The PR is left open and untouched. The matched keyword reads as adjacent to #N," >&2
    echo "  not a directive - reword the clause, or consciously re-run with" >&2
    echo "  --allow-incidental-close after reviewing the printed context." >&2
    exit 7
}

surface_deletions
retarget_stacked_children

# Names the advance and the remedy on every exit-6 path (issue #1412). The
# literal ask behind #1412(b) - tell a genuinely moved base from ordinary
# churn, so disjoint sibling merges could proceed - was DECLINED: branch
# protection already requires an up-to-date head (measured directly on PR
# #1417, rejected with "the head branch is not up to date with the base
# branch"), so relaxing this guard for disjoint changes would only move the
# SAME refusal from here to the server, with a worse message. The guard's
# ancestry check is correct and agrees with the server's own rule; this
# function exists only to make the already-correct refusal legible, never to
# change when it fires. $1=worktree root, $2=old (last-known-contained) tip,
# $3=new tip, $4=base branch name.
_report_base_advance() {
    local root="$1" old="$2" new="$3" base_branch="$4"
    local n base_files pr_files overlap
    echo "  base advanced (${old:-unknown}..$new)" >&2
    if [[ -n "$root" && -n "$old" ]]; then
        n=$("$GIT_BIN" -C "$root" rev-list --count "${old}..${new}" 2>/dev/null)
        if [[ -n "$n" ]]; then
            echo "  $n commit(s):" >&2
            "$GIT_BIN" -C "$root" log --oneline "${old}..${new}" 2>/dev/null | sed 's/^/    /' >&2
            # INFORMATIONAL ONLY (counter-model note: never read as a reason to
            # relax the exit) - overlap or its absence does not change anything
            # below. `old` is the last tip THIS guard already confirmed as an
            # ancestor of HEAD, so `old..HEAD` is exactly this PR's own changes.
            # This is the NET diff endpoint-to-endpoint, not a union over every
            # intervening commit (counter-model review): a file touched then
            # reverted within the base's own advance reports no overlap here,
            # even though an intermediate commit did touch it. Acceptable for
            # a line that never decides anything - the exit stays 6 either way.
            base_files=$("$GIT_BIN" -C "$root" diff --name-only "${old}..${new}" 2>/dev/null)
            pr_files=$("$GIT_BIN" -C "$root" diff --name-only "${old}..HEAD" 2>/dev/null)
            if [[ -n "$base_files" && -n "$pr_files" ]]; then
                overlap=$(comm -12 <(sort <<<"$base_files") <(sort <<<"$pr_files") 2>/dev/null)
                if [[ -n "$overlap" ]]; then
                    echo "  touches file(s) this PR also changes (informational only, does not change the refusal):" >&2
                    printf '%s\n' "$overlap" | sed 's/^/    /' >&2
                else
                    echo "  touches no file this PR changes (informational only - still refused: branch protection requires an up-to-date head regardless)" >&2
                fi
            fi
        fi
    fi
    echo "  branch protection requires an up-to-date head - rebase and re-run:" >&2
    echo "        git fetch origin $base_branch" >&2
    echo "        git merge origin/$base_branch" >&2
}

# HEAD PIN (issue #1543). With --match-head-commit, the PR head on GitHub must
# still be the sha the caller verified. Read at TWO moments: before the
# required-check wait, because check_states reads the rollup of the PR's
# CURRENT head - so the checks the wait accepts belong to the pinned sha only if
# the head is the pinned sha when the wait starts - and again immediately before
# the squash. GitHub's own expectedHeadOid check (the flag is also passed to
# every `gh pr merge`) closes the last instant between that read and the squash.
# An unreadable head is `skipped`, never `0`: it fails open to the server-side
# pin, never to "matched". Runs on the --admin path too - an admin override is
# about protection, not about which commit lands.
head_pin_check() {
    local moment="$1" pr_head actual
    if (( MATCH_HEAD_SET == 0 )); then
        echo "GH_PR_MERGE_HEAD_PIN: -"
        return 0
    fi
    pr_head=$("$GH_BIN" pr view "$PR_NUMBER" --json headRefName,headRefOid \
        --jq '.headRefName + " " + .headRefOid' 2>/dev/null) || pr_head=""
    actual="${pr_head##* }"
    if [[ ! "$actual" =~ ^[0-9a-f]{40}$ ]]; then
        echo "GH_PR_MERGE_HEAD_PIN: skipped"
        echo "note: PR #$PR_NUMBER head unreadable $moment - relying on GitHub's server-side --match-head-commit check (issue #1543)." >&2
        return 0
    fi
    if [[ "$actual" == "$MATCH_HEAD_COMMIT" ]]; then
        echo "GH_PR_MERGE_HEAD_PIN: 0"
        return 0
    fi
    echo "GH_PR_MERGE_HEAD_PIN: $MATCH_HEAD_COMMIT -> $actual"
    head_pin_stop "PR #$PR_NUMBER's head is $actual $moment, not the pinned $MATCH_HEAD_COMMIT"
}

head_pin_stop() {
    echo "CLEAN STOP: $1 - not merging (issue #1543)." >&2
    echo "  A different head is a different change: the commit that was verified is not the one that would land." >&2
    echo "  The PR is left open and untouched. This is never retried and never escalated to --admin." >&2
    echo "  Re-verify the current head (CI, review), then re-run with --match-head-commit <that sha>." >&2
    exit 11
}

head_pin_check "before the required-check wait"

# An explicit --admin is a conscious owner override of protection, so it also
# skips the wait, the queue wait that precedes it, and the base-move guard around
# them (issues #717/#767); without it, required checks must be green before the
# squash and the gated tree must still contain the fetched base.
if (( ADMIN_OPT_IN == 0 )); then
    BASE_WAIT_ROOT=$("$GIT_BIN" rev-parse --show-toplevel 2>/dev/null)
    BASE_TIP_BEFORE=""
    if [[ -n "$BASE_WAIT_ROOT" && -n "$PR_BASE_BRANCH" ]] && \
       "$GIT_BIN" -C "$BASE_WAIT_ROOT" fetch origin "$PR_BASE_BRANCH" --quiet 2>/dev/null; then
        BASE_TIP_BEFORE=$("$GIT_BIN" -C "$BASE_WAIT_ROOT" rev-parse \
            "refs/remotes/origin/${PR_BASE_BRANCH}" 2>/dev/null)
    fi

    # The base can be stale in TWO windows, and until now this guard watched
    # only one. It compares the base at the start of the check wait to the base
    # at the end, so a base that was ALREADY behind when the helper was invoked
    # passes clean - nothing moved during the window being watched.
    #
    #   stale at invocation, static during wait   -> no movement seen -> merged
    #   current at invocation, moves during wait  -> movement seen    -> exit 6
    #
    # Between them the two cases cover everything, and one was unchecked: a PR
    # was merged one commit behind its base while this printed BASE_MOVED: 0.
    # It also means a merge-queue rule of the form "your branch contains
    # origin/main" is enforced by nobody - honour-system, and breached by a
    # session with the number on their own screen.
    #
    # HEAD is the same reference the post-wait comparison below uses, so this
    # inherits that check's assumption (the helper runs from the worktree of the
    # branch being merged) rather than introducing a second, different one.
    if [[ -n "$BASE_TIP_BEFORE" && -n "$BASE_WAIT_ROOT" ]] && \
       ! "$GIT_BIN" -C "$BASE_WAIT_ROOT" merge-base --is-ancestor \
            "$BASE_TIP_BEFORE" HEAD 2>/dev/null; then
        echo "GH_PR_MERGE_BASE_STALE: $BASE_TIP_BEFORE"
        if (( ALLOW_BASE_MOVE )); then
            echo "warning: override consumed: --allow-base-move bypassed the already-stale base check for PR #$PR_NUMBER." >&2
        else
            echo "CLEAN STOP: this branch does not contain '$PR_BASE_BRANCH' - it was ALREADY behind when the merge was invoked, before any check ran (issue #810)." >&2
            # NAME WHAT WAS COMPARED (issue #1262). The comparison is against the
            # HEAD of whatever checkout this helper was invoked from; invoked from
            # the wrong one, this sentence described a different tree and named
            # neither, so "wrong directory" and "genuinely behind" read the same.
            compared_head=$("$GIT_BIN" -C "$BASE_WAIT_ROOT" rev-parse HEAD 2>/dev/null)
            echo "  Compared: HEAD ${compared_head:-unreadable} of $BASE_WAIT_ROOT" >&2
            echo "  against:  origin/$PR_BASE_BRANCH at $BASE_TIP_BEFORE" >&2
            echo "  If that directory is not PR #$PR_NUMBER's worktree, re-run from the worktree instead." >&2
            echo "  Nothing has to move for this to be wrong: the tree that would land is not the tree the base is at." >&2
            echo "  The PR is left open and untouched. Bring the branch current, re-run the quality gate, push, and re-run the merge:" >&2
            echo "        git fetch origin $PR_BASE_BRANCH" >&2
            echo "        git merge origin/$PR_BASE_BRANCH" >&2
            echo "  Conscious override: re-run this helper with --allow-base-move." >&2
            exit 6
        fi
    else
        echo "GH_PR_MERGE_BASE_STALE: 0"
    fi

    if (( _coordination_active == 0 )); then
        wait_out_woodpecker_queue
    fi
    wait_rc=0
    wait_for_required_checks || wait_rc=$?
    if (( wait_rc == 10 )); then
        exit 10
    elif (( wait_rc != 0 )); then
        exit 1
    fi

    BASE_TIP_AFTER=""
    if [[ -n "$BASE_WAIT_ROOT" && -n "$PR_BASE_BRANCH" ]] && \
       "$GIT_BIN" -C "$BASE_WAIT_ROOT" fetch origin "$PR_BASE_BRANCH" --quiet 2>/dev/null; then
        BASE_TIP_AFTER=$("$GIT_BIN" -C "$BASE_WAIT_ROOT" rev-parse \
            "refs/remotes/origin/${PR_BASE_BRANCH}" 2>/dev/null)
    fi

    if [[ -z "$BASE_TIP_BEFORE" || -z "$BASE_TIP_AFTER" ]]; then
        echo "GH_PR_MERGE_BASE_MOVED: skipped"
    elif [[ "$BASE_TIP_BEFORE" == "$BASE_TIP_AFTER" ]] || \
         "$GIT_BIN" -C "$BASE_WAIT_ROOT" merge-base --is-ancestor \
            "$BASE_TIP_AFTER" HEAD 2>/dev/null; then
        echo "GH_PR_MERGE_BASE_MOVED: 0"
    else
        echo "GH_PR_MERGE_BASE_MOVED: $BASE_TIP_BEFORE -> $BASE_TIP_AFTER"
        if (( ALLOW_BASE_MOVE )); then
            echo "warning: override consumed: --allow-base-move bypassed the issue #767 base-move clean stop for PR #$PR_NUMBER." >&2
        else
            echo "CLEAN STOP: base '$PR_BASE_BRANCH' advanced while the required checks were running - not merging PR #$PR_NUMBER (issue #767)." >&2
            echo "  The tree that was gated is not the tree that would land. The PR is left open and untouched." >&2
            _report_base_advance "$BASE_WAIT_ROOT" "$BASE_TIP_BEFORE" "$BASE_TIP_AFTER" "$PR_BASE_BRANCH"
            echo "  Re-run the quality gate, push, and re-run the merge." >&2
            echo "  Resume /flow:auto Step 6 from its sync sub-step, or re-run /flow:merge." >&2
            echo "  Conscious override: re-run this helper with --allow-base-move." >&2
            exit 6
        fi
    fi
fi

# Review gate (issue #579): a required human review is a clean stop, never an
# automated bypass. An explicit --admin skips it - the same conscious-override
# semantics as the check wait above.
if (( ADMIN_OPT_IN == 0 )); then
    review_gate
fi

# THE LAST READ OF THE BASE, AS CLOSE TO THE SQUASH AS IT CAN BE (issue #1300).
# The post-wait read above is followed by several network reads (review gate,
# squash title and body, both keyword guards, the tested-tree fetch); a merge
# landing in that window was squashed over. Returns 0 when the base is contained
# (or unreadable - the same fail-open as BASE_MOVED: skipped), 1 when it moved
# to a tip this branch does not contain. `$1` names the moment, for the marker.
base_contained_now() {
    local tip
    [[ -z "${BASE_WAIT_ROOT:-}" || -z "$PR_BASE_BRANCH" ]] && { echo "GH_PR_MERGE_BASE_AT_SQUASH: skipped"; return 0; }
    "$GIT_BIN" -C "$BASE_WAIT_ROOT" fetch origin "$PR_BASE_BRANCH" --quiet 2>/dev/null || { echo "GH_PR_MERGE_BASE_AT_SQUASH: skipped"; return 0; }
    tip=$("$GIT_BIN" -C "$BASE_WAIT_ROOT" rev-parse "refs/remotes/origin/${PR_BASE_BRANCH}" 2>/dev/null)
    [[ -z "$tip" ]] && { echo "GH_PR_MERGE_BASE_AT_SQUASH: skipped"; return 0; }
    if "$GIT_BIN" -C "$BASE_WAIT_ROOT" merge-base --is-ancestor "$tip" HEAD 2>/dev/null; then
        echo "GH_PR_MERGE_BASE_AT_SQUASH: 0"
        return 0
    fi
    echo "GH_PR_MERGE_BASE_AT_SQUASH: $tip"
    if (( ALLOW_BASE_MOVE )); then
        echo "warning: override consumed: --allow-base-move bypassed the issue #1300 base re-check $1 for PR #$PR_NUMBER." >&2
        return 0
    fi
    echo "CLEAN STOP: base '$PR_BASE_BRANCH' moved to $tip $1, and this branch does not contain it - not merging PR #$PR_NUMBER (issue #1300)." >&2
    echo "  The tree that was gated is not the tree that would land. The PR is left open and untouched." >&2
    _report_base_advance "$BASE_WAIT_ROOT" "${BASE_TIP_AFTER:-$BASE_TIP_BEFORE}" "$tip" "$PR_BASE_BRANCH"
    echo "  (the caller's CI-budget decision) re-gate, push, and re-run the merge." >&2
    return 1
}

# Attempt the squash, retrying (bounded) only when the base moved under us at
# squash time (issue #502). Sets the global merge_exit; any error other than
# "Base branch was modified" is NOT retried, and the post-merge MERGED-state
# verification below remains the final arbiter either way.
run_squash() {
    # $@: extra gh flags (--delete-branch in the primary repo)
    local retries="${GH_PR_MERGE_BASE_RETRY_ATTEMPTS:-2}"
    local delay="${GH_PR_MERGE_BASE_RETRY_DELAY:-2}"
    local errfile attempt
    errfile=$(mktemp)
    for ((attempt = 0; attempt <= retries; attempt++)); do
        if (( attempt > 0 )); then
            echo "note: base branch moved under PR #$PR_NUMBER at squash time" \
                 "(sibling merge race, issue #502) - refetching and retrying" \
                 "(${attempt}/${retries})." >&2
            "$GIT_BIN" fetch origin >/dev/null 2>&1 || true
            sleep "$delay"
            # The sibling merge may have made the PR genuinely CONFLICTING -
            # re-poll so that stops us with the clear conflict message instead
            # of a retry that can never succeed.
            if ! poll_mergeable; then
                merge_exit=1
                break
            fi
            # A RETRY MUST NOT LAND A BASE NOBODY GATED (issue #1300, R2). The
            # base moved - that is what this error means - so re-check that the
            # branch contains the new tip IMMEDIATELY before squashing again,
            # after the sleep and the re-poll (counter-model review: checked
            # before them, a sibling merge in that interval went unseen).
            # KEEP THIS ORDER: the check must read the base AFTER the sleep, or
            # it validates a tip that is already stale by the time the squash
            # runs. No stubbed test can tell the orders apart (one base read
            # either way), so this comment is the only thing holding it.
            if (( ADMIN_OPT_IN == 0 )) && ! base_contained_now "at the #502 squash retry"; then
                rm -f "$errfile"
                exit 6
            fi
        fi
        coordination_merge_request before || { rm -f "$errfile"; exit 75; }
        "$GH_BIN" pr merge "$PR_NUMBER" --squash "$@" 2>"$errfile"
        merge_exit=$?
        cat "$errfile" >&2
        LAST_MERGE_ERR=$(cat "$errfile")
        # GitHub refused the pinned squash: the head moved past the pin
        # (issue #1543). Checked HERE, after EVERY attempt - the first squash,
        # a #502 retry and the #517 admin retry alike - and before any retry
        # classification, so a head rejection is never retried, never reaches
        # the admin retry, and always ends as the exit-11 clean stop.
        if [[ $merge_exit -ne 0 ]] && grep -qi 'head branch was modified' "$errfile"; then
            rm -f "$errfile"
            echo "GH_PR_MERGE_HEAD_PIN: server-rejected"
            head_pin_stop "GitHub refused the squash because PR #$PR_NUMBER's head moved past the pinned ${MATCH_HEAD_COMMIT:-head}"
        fi
        if [[ $merge_exit -eq 0 ]] || ! grep -q "Base branch was modified" "$errfile"; then
            break
        fi
    done
    rm -f "$errfile"
}

# Assemble the squash flags once: --admin if explicitly opted in, plus
# --delete-branch unless the branch is checked out somewhere `gh` can't
# delete it from - either the invoking worktree itself (avoiding the #461
# local branch-switch failure) or a SIBLING worktree holding the same
# branch (issue #848: git refuses the local delete either way, and gh's own
# --delete-branch never gets a chance to reach the remote branch at all).
# Either case is cleaned up below via a post-merge verification instead.
BASE_FLAGS=()
(( ADMIN_OPT_IN )) && BASE_FLAGS+=(--admin)
if ! in_linked_worktree && ! branch_checked_out_in_sibling_worktree "$BRANCH"; then
    BASE_FLAGS+=(--delete-branch)
fi

# Explicit squash subject + body, derived from the PR (issue #655): with no
# --subject, GitHub may title the squash commit from the branch's FIRST commit
# message - and #635's commit-first stale-base handling makes WIP-first branches
# routine, so finished features were landing on main as "WIP: ..." with an empty
# body. Passing both explicitly makes the squash message deterministic (the same
# "<PR title> (#N)" convention as GitHub's web squash button) regardless of
# branch history or per-repo squash-message settings. Fail-open: if the title
# cannot be read (API hiccup) or comes back empty, merge exactly as before - the
# merge must never be hostage to a metadata read - and the two flags are omitted
# TOGETHER, never one without the other.
# Tested-tree trailer (issue #716): if and only if this PR's branch was up to
# date with its base at squash time, append a self-verifying
# `Woodpecker-Tested-Tree: <hash>` trailer so the consumer (poker-measure's
# push pipeline) can skip re-running the full suite by recomputing the same
# hash on what it actually checked out. Ref-scoped reads only (`git -C <root>`,
# full refs - the #657/#659 companion rule); fail-open per component, so an
# unreadable base or an ancestry check that cannot resolve simply omits the
# trailer - the safe default.
TESTED_TREE_TRAILER=""
resolve_tested_tree_trailer() {
    local root tree
    root=$("$GIT_BIN" rev-parse --show-toplevel 2>/dev/null)
    [[ -z "$root" || -z "$PR_BASE_BRANCH" ]] && return 0
    "$GIT_BIN" -C "$root" fetch origin "$PR_BASE_BRANCH" --quiet 2>/dev/null || true
    "$GIT_BIN" -C "$root" merge-base --is-ancestor \
        "origin/${PR_BASE_BRANCH}" HEAD 2>/dev/null || return 0
    tree=$("$GIT_BIN" -C "$root" rev-parse "HEAD^{tree}" 2>/dev/null)
    [[ -z "$tree" ]] && return 0
    TESTED_TREE_TRAILER="Woodpecker-Tested-Tree: ${tree}"
}
resolve_tested_tree_trailer

SQUASH_TITLE=$("$GH_BIN" pr view "$PR_NUMBER" --json title --jq '.title' 2>/dev/null)
if [[ -n "$SQUASH_TITLE" ]]; then
    SQUASH_BODY=$("$GH_BIN" pr view "$PR_NUMBER" --json body --jq '.body' 2>/dev/null) || SQUASH_BODY=""
    if [[ -n "$TESTED_TREE_TRAILER" ]]; then
        if [[ -n "$SQUASH_BODY" ]]; then
            SQUASH_BODY="${SQUASH_BODY}"$'\n\n'"${TESTED_TREE_TRAILER}"
        else
            SQUASH_BODY="$TESTED_TREE_TRAILER"
        fi
    fi
    BASE_FLAGS+=(--subject "${SQUASH_TITLE} (#${PR_NUMBER})" --body "$SQUASH_BODY")
elif [[ -n "$TESTED_TREE_TRAILER" ]]; then
    # Title read failed/empty (the #655 fail-open path omits --subject/--body
    # together), but the trailer still needs to land in the squash message -
    # pass --body alone; GitHub derives the subject as it always has here.
    BASE_FLAGS+=(--body "$TESTED_TREE_TRAILER")
fi

guard_negated_close_keywords
guard_incidental_close_keywords

if (( ADMIN_OPT_IN == 0 )) && ! base_contained_now "immediately before the squash"; then
    exit 6
fi

# Carried in BASE_FLAGS so the first squash, every #502 retry and the #517
# admin retry all pin the same head (issue #1543).
(( MATCH_HEAD_SET )) && BASE_FLAGS+=(--match-head-commit "$MATCH_HEAD_COMMIT")
head_pin_check "immediately before the squash"

run_squash ${BASE_FLAGS+"${BASE_FLAGS[@]}"}

# A head rejection never gets here: run_squash ends it as exit 11 itself
# (issue #1543), so the protection-retry chain below cannot see one.

# Branch-protection auto-retry (issue #517): if the squash was rejected by branch
# protection, the caller did not already force --admin, and the actor is a repo
# admin, retry once with --admin only with --allow-admin-retry (issue #1489).
# Any non-protection failure, or a non-admin
# actor, is left to the MERGED-state check below - never an --admin override.
#
# One protection family is deliberately EXCLUDED (issue #577): a required STATUS
# CHECK that is not green. The wait above already gave it every chance to pass, so
# a block here means CI is red or absent - and auto-overriding it would silently
# defeat the required check on every run. Only a human --admin may do that.
if [[ $merge_exit -ne 0 ]] && is_required_check_block; then
    echo "note: PR #$PR_NUMBER was blocked by a required status check - NOT retrying" \
         "with --admin (issue #577: a required check is waited for, never overridden" \
         "automatically)." >&2
elif [[ $merge_exit -ne 0 && $ADMIN_OPT_IN -eq 0 ]] && is_review_block; then
    # Belt-and-braces for the pre-squash review gate (issue #579): a review
    # block that slipped past it (empty reviewDecision, race) is the same
    # clean stop - NEVER the #517 --admin auto-retry.
    review_stop "review-blocked at squash time"
elif [[ $merge_exit -ne 0 && $ADMIN_OPT_IN -eq 0 ]] && is_protection_block && is_repo_admin; then
    if (( ALLOW_ADMIN_RETRY )); then
        echo "note: PR #$PR_NUMBER was blocked by an administrative branch-protection rule" \
             "(not a required check, not a required review) and the actor is a repo admin -" \
             "retrying the squash once with --admin (issue #517, narrowed by #577/#579/#1489)." >&2
        run_squash --admin ${BASE_FLAGS+"${BASE_FLAGS[@]}"}
    else
        echo "note: PR #$PR_NUMBER was blocked by an administrative branch-protection rule;" \
             "no admin retry was requested. Pass --admin or --allow-admin-retry to retry" \
             "with --admin, or obtain the reviews/checks branch protection requires" \
             "(issue #1489 narrowing #517)." >&2
    fi
fi

# Trust the PR state over the exit code: a non-zero from a local post-merge step
# must never mask a remote merge that actually succeeded.
state=$("$GH_BIN" pr view "$PR_NUMBER" --json state --jq '.state' 2>/dev/null)

if [[ "$state" == "MERGED" ]]; then
    finish_merged
fi

echo "error: PR #$PR_NUMBER did not merge (state: ${state:-unknown})." >&2
exit 1
