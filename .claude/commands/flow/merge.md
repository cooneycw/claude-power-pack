# Flow: Merge PR and Clean Up

Merge the current branch's PR, then clean up the worktree and branch.

Worktrees are created OUTSIDE the repo on the git lane by default (issue #627):
a visible sibling `<parent>/<repo>-<branch>`, or under `$FLOW_WORKTREE_BASE`
when set. Because an out-of-repo worktree cannot ride Claude Code's native
`EnterWorktree`/`ExitWorktree` tools (ADR 0003), cleanup is ALWAYS the git path
- `git worktree remove` / `worktree-remove.sh`, `cd` to main first. The native
`ExitWorktree` lane is retired (#440 superseded); never call it.

**Release the #597 claim before ANY removal path.** A `/flow` run stakes a real
`git worktree lock` on its checkout, and git refuses to remove a locked worktree
- including via the native tool, which knows nothing about the claim. Run this
bare first (fail-open; it releases only a claim owned by this session or an
abandoned one):

```bash
~/.claude/scripts/flow-worktree-claim.sh release /path/to/worktree
```

`worktree-remove.sh` does this itself, and **exits 4** rather than removing a
worktree another LIVE session claims - a correct refusal, not a failure. Report
it and stop instead of reaching for `--steal`.

## Instructions

When the user invokes `/flow:merge`, perform these steps:

### Step 1: Detect Context

```bash
BRANCH=$(git branch --show-current)
REPO=$(basename "$(git rev-parse --show-toplevel)")

# Extract issue number
ISSUE_NUM=$(echo "$BRANCH" | grep -oP 'issue-\K[0-9]+' || echo "")

# Detect if we're in a worktree
WORKTREE_PATH=$(pwd)
IS_WORKTREE=false
if [[ -f ".git" ]]; then
    IS_WORKTREE=true
fi
```

### Step 2: Find and Verify PR

```bash
PR_JSON=$(gh pr list --head "$BRANCH" --json number,state,mergeable,reviewDecision,statusCheckRollup --jq '.[0]')
```

- If no PR found: "No PR found for branch `$BRANCH`. Run `/flow:finish` first."
- If PR is already merged: "PR is already merged. Run cleanup only? [y/N]"
- Report PR state: checks passing, review status, mergeable

### Step 3: Sync with main, re-gate, then merge

**Stale-branch guard (issue #462):** a branch cut earlier can fall behind `main`
while the PR is open, failing squash-merge on a conflict. Sync the branch and
re-run the quality gate on the **post-merge tree** first, so the squash is
deterministic and the gate reflects what lands on `main`. (`/flow:auto` Step 6
runs the same guard; this covers standalone/resume.)

```bash
BRANCH=$(git branch --show-current)
git fetch origin main
python3 ~/.claude/scripts/counter-model-receipt.py prepare-default-ref --fetch
if [[ "$(git rev-list --count HEAD..origin/main)" -gt 0 ]]; then
    echo "Branch is behind origin/main - merging main in before the squash."
    if ! git merge --no-edit origin/main; then
        echo "STOP: merging origin/main hit conflicts:"
        git diff --name-only --diff-filter=U
        echo "Resolve them, 'git add' + 'git commit', then re-run /flow:merge."
        echo "(Do NOT 'git merge --abort' - that discards the resolution.)"
        exit 1
    fi
fi
```

**If the merge above ran** (the branch was behind), re-run the FULL quality
gate on the MERGED tree - the same audited helper `/flow:finish` uses
(deterministic runner with Makefile fallback built in, issue #613), invoked
BARE as a separate call (#581 discipline - never fold it back into a compound
block):

```bash
~/.claude/scripts/flow-finish-gate.sh
```

On `FLOW_FINISH_GATE: fail` (exit 1): **STOP** - the quality gate failed on
the post-merge tree. Fix, commit, then re-run `/flow:merge`. With no
`FLOW_FINISH_GATE:` verdict line, the gate did not run: **STOP**, whatever the
exit code - never read it as `skipped`, never merge on it (issue #1547). On `ok` (or
`skipped` / `warn`, each with a warning - `warn` means a test step exited 0
having executed no tests, issue #621: report its counts, do not call it "tests
passed"; `warn` also means a test failed on the first attempt and PASSED when
re-run against only its failed ids, issue #769: the ids are on the
`RERUN_PASSED:` line above the marker; proceed, but report them and never call
the run a clean pass), push the merge so the PR reflects the post-merge
tree before squashing:

```bash
git push origin "$BRANCH"
```

**Before merging: make the closing text agree with the accounting.** Review whatever
will actually become the merge text. `gh-pr-merge.sh` passes an explicit subject and
body derived from the PR (#655), so on that path an older commit's wording does not
reach the squash; a plain `gh pr merge --squash` can compose it from the commits, and
there a stale closing reference still closes the issue. Once the merge has run the
branch is gone and the close has already happened, so check while it can still be
changed - and check the sources in play rather than rewriting history on the
assumption that the commits always feed it:

```bash
git log origin/main..HEAD --format=%B
gh pr view "$PR_NUMBER" --json title,body --jq '.title, .body'
```

If the acceptance accounting is not complete, reword any closing reference to a plain
mention - `Refs #N`, or "part of #N" - in the commit messages, the PR title and the PR
body, so nothing in the merge text can close the promise. Do not write a closing
keyword next to an issue number even as an illustration: `gh-pr-merge.sh` refuses a
squash whose text carries a negated or incidental closing keyword beside an issue
number (exits 5 and 7), and that guard cannot tell an example from an instruction. It
is a backstop, not this decision.

**Recorded CI preflight:** before CI-dependent merge work, run:

```bash
"$CPP_DIR/scripts/cpp-python.sh" -m lib.cicd flow-host --path /path/to/worktree
```

Unknown project
providers stop with the canonical record-writer remedy. For selected providers,
a host snapshot of `missing` stops with `/cpp:init` Tier 4 as the refresh remedy;
host `unknown` warns and proceeds, including container-view. Report the as-of
status and timestamp, never current readiness. `gh-pr-merge.sh` repeats this
read-only preflight before a live merge (stop exit 13), so a bypass of the prose
cannot silently ignore a recorded missing capability. It does not probe or write
host credentials. Quality gates and enrolment-only remain host-neutral.

**When CI outlasts main's quiet window (issue #1300):** a required check takes
15-20 minutes here, longer than `main` stays still. Wait for green on the
REQUIRED lane, then merge in the same breath:

```bash
~/.claude/scripts/flow-ci-status.sh <pr-head-sha> --path "$(git rev-parse --show-toplevel)" --strict-event --wait 1800
```

Exit 2 (`unknown`) or 5 (expired): do not merge.

On `FLOW_CI_STATUS: stalled` (issue #1552) the pipeline is dead, not slow: the
server lists it `running` past the repository's timeout. Do not merge or
wait; report the `FLOW_CI_URL` and the
`FLOW_CI_STALLED_STEP` lines and stop - cancel the reported run using its provider: GitHub Actions (`gh run cancel <id>`),
or the Woodpecker server/operator. Then re-run CI.

On `FLOW_CI_STATUS: success`, run the merge below at once - or pass
`--wait-ci[=SECS]` to the helper, which turns its required-check wait into a
deadline. Updating the branch when the base moved costs a CI run, so it is the
caller's (or orchestrator's) decision; the helper never does it.

Then merge the PR:

<!-- merge-helper-resolution -->
```bash
PR_NUMBER=$(echo "$PR_JSON" | jq -r '.number')

# Squash merge (default) - keeps history clean. Run from inside a linked worktree,
# `gh pr merge --delete-branch` fails AFTER the remote squash succeeds: gh tries to
# switch this worktree off the merged branch onto the default branch, which is
# checked out in the primary worktree ("fatal: 'main' is already checked out"), and
# exits non-zero even though the merge landed (issue #461). The helper drops
# --delete-branch in a linked worktree, deletes the remote branch itself, and
# verifies the PR reached MERGED before reporting failure. Local worktree/branch
# cleanup stays in Step 5 below (git path, issue #627).
#
# There is NO raw-merge fallback (issue #1543). Resolve the helper in the usual
# order - stable path, plugin copy, CPP checkout - and REFUSE when none exists.
# The old fallback was a plain `gh pr merge --squash`, which skips every guard
# the helper runs: the close-keyword guards (#726, #794), the base checks
# (#767, #810, #1300), the review handoff (#579), local divergence (#1262) and
# the head pin. skillc#513 was closed by exactly that path, from a PR body that
# said "Refs, not Closes: #513".
PIN_SHA=<pr-head-sha>   # the SAME literal the flow-ci-status.sh wait above was given; PIN_SHA= only for an unpinned merge
GH_PR_MERGE=~/.claude/scripts/gh-pr-merge.sh
[ -x "$GH_PR_MERGE" ] || GH_PR_MERGE="${CLAUDE_PLUGIN_ROOT:-/nonexistent}/scripts/gh-pr-merge.sh"
if [ ! -x "$GH_PR_MERGE" ]; then
    for dir in ~/Projects/claude-power-pack /opt/claude-power-pack ~/.claude-power-pack; do
        if [ -x "$dir/scripts/gh-pr-merge.sh" ] && [ -f "$dir/CLAUDE.md" ]; then
            GH_PR_MERGE="$dir/scripts/gh-pr-merge.sh"
            break
        fi
    done
fi
if [ -x "$GH_PR_MERGE" ]; then
    "$GH_PR_MERGE" ${PIN_SHA:+--match-head-commit "$PIN_SHA"} "$PR_NUMBER" "$BRANCH"
    MERGE_RC=$?
else
    echo "REFUSING: gh-pr-merge.sh is not installed; not merging PR #$PR_NUMBER with a plain 'gh pr merge'." >&2
    echo "  A raw merge skips every guard the helper runs, including the close-keyword guards (issue #1543)." >&2
    echo "  Install the helper with /flow:repair, then re-run /flow:merge." >&2
    MERGE_RC=12
fi
```

- Use `--squash` by default (clean history)
- The remote branch is deleted by `--delete-branch` (primary repo) or by the
  helper's explicit `git push origin --delete` (linked worktree)
- **`MERGE_RC` = 3 is a FIRST-CLASS CLEAN STOP, not a failure (issue #579):**
  the PR awaits a required human review. Report the helper's handoff message
  (PR URL + "approve or merge on GitHub, then re-run /flow:merge"), leave the
  worktree, branch, and PR intact - skip Steps 4-6, do not retry, and never
  re-invoke with `--admin` yourself; the review override is the owner's
  explicit, human-typed call. Do not treat this stop as something to fix.
- **`MERGE_RC` = 5 is a CLEAN STOP (issue #726):** the squash title, body, or a
  commit subject on the branch has a NEGATED close/fix/resolve keyword
  ("does not close #N") that GitHub would still honor. Leave the worktree,
  branch, and PR intact - report the printed context, reword the offending
  text, and re-run `/flow:merge` (or re-run the helper with
  `--allow-negated-close` only after the user consciously confirms).
- **`MERGE_RC` = 6 is a FIRST-CLASS CLEAN STOP, not a failure (issue #767):**
  the base advanced while required checks were running, so the gated tree is
  not the tree that would land. Leave the worktree, branch, and PR intact -
  skip Steps 4-6, do not retry, and never self-escalate to `--admin`. Sync the
  branch with the base, re-run the quality gate on that merged tree, push, and
  re-run `/flow:merge`.
- **`MERGE_RC` = 7 is a CLEAN STOP (issue #794):** same shape as 5, but the
  keyword is not negated - it is merely adjacent to `#N` (not clause-initial,
  or `#N` is immediately followed by a possessive/slash-compound) and reads as
  incidental rather than a directive. Leave the worktree, branch, and PR
  intact - report the printed context, reword the clause, and re-run
  `/flow:merge` (or re-run with `--allow-incidental-close` only after the user
  consciously confirms).
- **`MERGE_RC` = 9 is a CLEAN STOP (issue #1262):** a worktree on this host
  has the PR's head branch checked out at a commit that is NOT the PR's head on
  GitHub - a session may be mid-finish there. Leave everything intact, report
  the printed path and sha; push or discard that work, then re-run
  (`--allow-local-divergence` is the user's conscious call).
- **`MERGE_RC` = 10 is a CLEAN STOP (issue #1300):** the required-check wait ran
  out - CI still running, or a required context never posted a status (the
  message names which). Not a red check; do not re-sync or re-gate. Wait for
  green and re-run `/flow:merge`. A `MERGE_RC` of 6 with
  `GH_PR_MERGE_BASE_AT_SQUASH: <sha>` means the base moved just before the
  squash - the ordinary exit-6 remedy applies.
- **`MERGE_RC` = 11 is a CLEAN STOP (issue #1543):** the merge was pinned with
  `--match-head-commit <sha>` and the PR's head on GitHub is no longer that
  sha - at the helper's own re-read or in GitHub's server-side refusal. A
  different head is a different change. Leave everything intact; never retry
  it and never escalate to `--admin`. Re-verify the current head (CI, review)
  and re-run with the new sha. Pin a merge by passing
  `--match-head-commit <the sha CI verified>` to the helper.
- **`MERGE_RC` = 12 is the MISSING-HELPER REFUSAL (issue #1543), and the helper
  never emits it:** no copy of `gh-pr-merge.sh` resolved, so nothing was merged.
  This is not a handoff like 3: run **`/flow:repair`**, then re-run
  `/flow:merge`. Never finish the merge by hand with `gh pr merge`, because that
  is the unguarded path this refusal exists to close.
- **`MERGE_RC` = 8 means the incidental-close guard's own self-check failed
  (issue #794):** this is a BROKEN CHECK, not a clean scan of the PR, and must
  never be read as "no hazard found" - report it and investigate the guard
  before re-running; there is no override.
- If the merge genuinely failed (`MERGE_RC` non-zero - conflicts, checks failing,
  PR not `MERGED`), report and stop. A non-zero `gh` exit whose PR is nonetheless
  `MERGED` is not a failure - the helper treats it as success and cleanup proceeds

### Step 4: Update Local Main

Determine the main repo path:

```bash
if [[ "$IS_WORKTREE" == true ]]; then
    # Get main repo path from worktree .git file
    MAIN_REPO=$(cat .git | sed 's/gitdir: //' | sed 's|/.git/worktrees/.*||')
else
    MAIN_REPO=$(pwd)
fi

# Pull latest main
git -C "$MAIN_REPO" checkout main
git -C "$MAIN_REPO" pull origin main
```

### Step 5: Clean Up Worktree

Worktrees are on the git lane (issue #627: outside the repo, `cd`-entered, never
`EnterWorktree`), so cleanup is ALWAYS the git path below - `ExitWorktree` is
never involved.

**CRITICAL: You MUST `cd` to the main repo BEFORE removing the worktree. NEVER remove a worktree while your working directory is inside it - this destroys your CWD and kills all subsequent bash commands. Execute these as SEPARATE Bash calls.**

If we're in a worktree (`IS_WORKTREE=true`):

**Step 5a - Return to the main repo (separate Bash call):**
```bash
cd "$MAIN_REPO"
pwd  # Verify you are in the main repo, NOT the worktree
```

**Step 5b - Remove the worktree (separate Bash call, AFTER confirming cd succeeded):**
```bash
# The marker is a FILE, not a shell variable (issue #973). Each step here is a
# separate Bash call, so a variable set in this one is gone by the time the
# closing report runs - a refusal recorded only in `$cleanup_refused` would be
# an owner item that never reaches the owner, which is the failure #965 exists
# to fix. `$MAIN_REPO/.git` survives the worktree this is removing.
#
# DERIVE the paths in THIS call rather than inheriting them. A block that works
# because an earlier call happened to export something works by accident; shell
# state does not survive between Bash calls, and this one may be re-run alone.
MAIN_REPO="$(git rev-parse --show-toplevel)"   # Step 5a already cd'd here
# WORKTREE_PATH is this step's subject and must be set in THIS call too.

# ONE MARKER PER WORKTREE, not one per repo. A single shared path meant a
# concurrent run's `rm -f` erased a sibling's pending owner item before the
# report consumed it - a shared mutable output path, which is a race rather
# than a handoff.
CLEANUP_REFUSED_DIR="$MAIN_REPO/.git/flow-cleanup-refused.d"
CLEANUP_REFUSED_MARKER="$CLEANUP_REFUSED_DIR/$(basename "$WORKTREE_PATH")"
mkdir -p "$CLEANUP_REFUSED_DIR"
rm -f "$CLEANUP_REFUSED_MARKER"   # only THIS worktree's entry; a sibling's survives
cleanup_refused=0
if [[ -x ~/.claude/scripts/worktree-remove.sh ]]; then
    ~/.claude/scripts/worktree-remove.sh "$WORKTREE_PATH" --force --delete-branch
else
    # Refuse - and make the refusal LEGIBLE (issue #973). Three echoes to
    # stderr are not a channel the closing report consumes, so a refusal that
    # only prints is an owner item nobody receives. Two things are required:
    #
    #   - a NON-ZERO status, EXPLICITLY tolerated by the `||` below. A block
    #     that continues merely because no `set -e` is in scope is one `set -e`
    #     away from silently becoming an abort, and nothing would announce it.
    #   - explicit STATE the report step reads deterministically. Without it
    #     the TO-DO entry depends on someone noticing text scroll past, which
    #     is the failure #965 exists to fix.
    {
        echo "REFUSING: worktree-remove.sh is missing; not removing $WORKTREE_PATH by hand." >&2
        echo "  Every guard this lane relies on lives in that helper (issue #899)." >&2
        echo "  Install it with /flow:repair, then re-run this step." >&2
        false
    } || cleanup_refused=1
[[ "$cleanup_refused" -eq 1 ]] && printf '%s\n' "$WORKTREE_PATH" > "$CLEANUP_REFUSED_MARKER"
fi
```

**The refusal is an OWNER ITEM, not a log line (issues #965, #973).** The
closing-report step reads the marker DIRECTORY, in its own Bash call, deriving
the location the same way rather than inheriting it:

```bash
MAIN_REPO="$(git rev-parse --show-toplevel)"
for m in "$MAIN_REPO"/.git/flow-cleanup-refused.d/*; do
    [[ -e "$m" ]] || continue          # glob with no matches: nothing refused
    echo "TO-DO: worktree $(cat "$m") was NOT removed (worktree-remove.sh missing)"
    rm -f "$m"                          # consumed - do not re-report next run
done
```

The path comes from the file's CONTENTS, so the report names the worktree even
though it never saw this call's `$WORKTREE_PATH`.
The run CONTINUES - the PR is already merged by this point, and turning a
cleanup problem into a run failure produces a guard people route around, which
is strictly worse than the exit-0 refusal it replaces: absent, and everyone
knows how. So the closing report's `## TO-DO (owner)` block carries, verbatim:

> Worktree `$WORKTREE_PATH` was NOT removed - `worktree-remove.sh` is missing,
> so every guard this lane relies on was unavailable. Install it with
> `/flow:repair` and re-run this step, or remove the worktree yourself after
> checking it holds no unpushed work.

A leftover worktree is cheap and visible. Destroyed work is neither, and a
refusal nobody is told about is a third thing: invisible and indistinguishable
from success.

**Why the fallback refuses instead of removing (issue #899).** It used to run
`git worktree remove --force` plus `git branch -D` directly - no claim check, no
occupancy check, no uncommitted-work check, no unpushed-commits check. Every
protection this series built is conditional on a file existing at a fixed path,
and a guard that is absent is indistinguishable from a guard that passed (the
#823 shape).

**And why it now carries a status and a variable (issue #973).** The first cut
of this refusal was three echoes and nothing else, so the block's exit status
was the last echo's - zero. It protected the worktree and reported success to
anything reading `$?` rather than stderr, which is the same defect one level up:
a refusal indistinguishable from a removal. The identical form now ships in
`/flow:auto`, which never had the refusal at all and still ran the raw
`--force`.

This is lower PROBABILITY, not lower SEVERITY, and the two are different axes:
the consequence is identical to removing a live worktree by hand, and unlike the
guarded path it applied unconditionally rather than only to unclaimed worktrees.

It is also not hypothetical. In a Kyle session container `~/.claude/scripts` is a
PER-ENTRY mount, so whether the helper is present depends on the host checkout
and the mount rather than on anything in this repository - a containerised
session is exactly where this branch runs.

A leftover worktree is cheap and visible; `/flow:cleanup` and the #887 sweep both
collect them. Destroyed work is neither.

**Step 5c - Verify working directory is valid:**
```bash
pwd  # MUST show main repo path, NOT the deleted worktree
git status  # MUST succeed - if this fails, your CWD was deleted
```

If we're in the main repo (not a worktree):
```bash
# Just delete the local branch
git branch -D "$BRANCH" 2>/dev/null || true
```

### Step 6: Close Issue (if linked)

Closing is a decision, not a formality: an issue closes when its promises were kept.
Account for the material acceptance items first - demonstrated, revised WITH evidence
for the revised behaviour, or deferred - per
[the issue contract](../../../docs/agents/issue-contract.md). The report itself stays
ordinary prose; nothing is parsed out of it.

Carry that judgement into the one place it has to act:

```bash
# Set this from YOUR acceptance accounting. There is no machine field in the report
# and nothing is read out of prose - a quoted example or a truncated fetch must never
# be able to authorise a close.
#
# "yes" ONLY when every material item is demonstrated, revised with evidence for the
# revised behaviour, or resolved by a transfer/withdrawal that recorded its authority
# and destination. Anything else - including "not sure" - leaves it unset, and unset
# cannot close.
# Reset for THIS issue: /flow:merge can run standalone, and an exported "yes" from
# earlier work in the same shell must not decide this one.
ACCEPTANCE_COMPLETE=""

if [[ -n "$ISSUE_NUM" ]]; then
    ISSUE_STATE=$(gh issue view "$ISSUE_NUM" --json state --jq '.state' 2>/dev/null)
    if [[ "$ACCEPTANCE_COMPLETE" == "yes" ]]; then
        if [[ "$ISSUE_STATE" == "OPEN" ]]; then
            gh issue close "$ISSUE_NUM" --comment "Closed via /flow:merge - PR #${PR_NUMBER} merged."
        fi
    else
        echo "Acceptance not recorded complete - leaving #${ISSUE_NUM} open."
        echo "Say what remains in a comment on the issue if it is not already clear."
    fi
fi
```

### Step 7: Prune Stale Branches

After merge cleanup, prune any other stale references:

```bash
# Prune stale worktree references (folders deleted but git still tracking)
git -C "$MAIN_REPO" worktree prune

# Delete local issue-* branches that are fully merged to main
MERGED=$(git -C "$MAIN_REPO" branch --merged main | grep -v '^\*' | grep -v 'main$' | grep -v 'master$' | sed 's/^[ ]*//')
# Protect branches with active worktrees
WORKTREE_BRANCHES=$(git -C "$MAIN_REPO" worktree list --porcelain | grep "^branch " | sed 's|branch refs/heads/||')
for b in $MERGED; do
    echo "$WORKTREE_BRANCHES" | grep -q "^${b}$" && continue
    git -C "$MAIN_REPO" branch -d "$b" 2>/dev/null && echo "Deleted merged branch: $b"
done

# Prune stale remote tracking branches
git -C "$MAIN_REPO" fetch --prune
```

### Step 8: Output

```
PR #78 merged (squash) ✅

Cleanup:
  ✅ Remote branch deleted: issue-42-fix-login
  ✅ Worktree removed: ../my-repo-issue-42-fix-login
  ✅ Local branch deleted: issue-42-fix-login
  ✅ Issue #42 closed
  ✅ Pruned stale worktree references
  ✅ Deleted 2 merged local branches
  ✅ Pruned stale remote tracking branches

Current directory: /home/user/Projects/my-project (main)
```

### Step 9: Post-run Friction Retro (optional, non-blocking)

Capture is always-on during a flow: whenever a step in this merge triggers a
permission prompt, a gate failure/retry, red output you worked around, or a manual
correction, record it immediately via the fail-open helper (it never blocks):

```bash
~/.claude/scripts/friction-log.sh --class <permission-prompt|gate-failure|red-output|manual-intervention> \
  --signal "<what happened>" --run "flow:merge" --step "<N/9 Name>" --outcome "<...>"
```

The helper writes to the main repo's `.claude/friction.jsonl` (resolved via
`git-common-dir`), so signals captured inside a worktree survive its removal
during cleanup (issue #471). Then, if that buffer recorded any signals, offer the
codify step (do not auto-run):

```
Friction retro: this run recorded N friction signal(s). Run /self-improvement:retro
to codify fixes? [y/N]
```

## Closing report

<!-- closing-report-surface -->

`/flow:merge` ends a run standalone, so it owes the owner a closing report just as the
lifecycle drivers do. **Follow [the closing-report contract](../../../docs/agents/closing-report-contract.md)** -
canonical there, not restated here.

Three sections, in this order:

1. `## TO-DO (owner)` - FIRST and always present. Numbered; each item names the
   DECISION, not its background. `Nothing blocking.` stated explicitly when
   there is nothing, because an omitted block reads as forgotten rather than as
   none. An FYI is not a TO-DO.
2. `## In plain language` - what was wrong, why it mattered, what is better now,
   under `/flow:eli5` Section A's existing depth floor.
3. `## Evidence` - the merge marker, CI verdict on the merge commit, branch and worktree cleanup results, and the issue's closing state. Demoted, never deleted.

This run ends at the merge, which is often the LAST thing the owner sees on an issue. A deploy or promotion the merge does not perform is a TO-DO item, not an FYI - it is an action reserved to the owner's authority.

---

## Error Handling

- **PR not found:** Direct user to `/flow:finish`
- **Merge conflicts:** Report conflict, suggest manual resolution
- **Checks failing:** Report which checks failed, ask if user wants to wait or force
- **Inside worktree being removed:** `worktree-remove.sh` handles this safely
- **Issue already closed:** Skip close step silently

## Notes

- Squash merge is the default - produces clean single-commit history
- The remote branch is deleted by `gh pr merge --delete-branch`
- Worktrees are visible siblings outside the repo on the git lane (issue #627: `<parent>/<repo>-<branch>`, or `$FLOW_WORKTREE_BASE` when set); cleanup uses `git worktree remove` / the safe `worktree-remove.sh` script. The native `ExitWorktree` lane is retired (#440 superseded)
- After merge, the user ends up in the main repo on the `main` branch
- Automatically prunes stale worktree references, merged branches, and remote tracking branches
- For a standalone cleanup (without merging), use `/flow:cleanup`
- Friction capture is always-on and this command offers `/self-improvement:retro` at the end to codify fixes (the grill-me cycle, issue #426)
