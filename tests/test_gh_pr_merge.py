"""Tests for scripts/gh-pr-merge.sh - layout-aware PR squash-merge (issue #461).

Contract:
- In a LINKED worktree (cwd's ``.git`` is a file), merge WITHOUT --delete-branch,
  so gh never attempts the local branch switch that fails with "fatal: 'main' is
  already checked out". Likewise, omit --delete-branch when the branch is
  checked out in a SIBLING worktree elsewhere in the same repo (issue #848) -
  git refuses that local delete too, and gh never gets a chance to reach the
  remote branch either. In the PRIMARY repo with no sibling holding the branch,
  keep --delete-branch.
- Verify the PR reached MERGED before returning failure, so a non-zero gh exit on
  a local post-merge step never masks a successful remote merge. Once MERGED,
  verify the remote branch is actually gone via `ls-remote --exit-code` rather
  than predicting it from which worktree invoked us (issue #848) - a definitive
  "no such ref" (exit 2) skips the cleanup push, but anything else, including an
  unreachable remote (exit 128), is treated as unknown and the push is attempted
  anyway, harmlessly, so a transient failure never reads as "already deleted."
- When the squash fails with "Base branch was modified" (a sibling PR merged in
  the poll->merge race window, issue #502), refetch + retry a bounded number of
  times; any other failure is not retried.
- Required status checks on the base branch are WAITED FOR before the squash and
  never auto-overridden (issue #577): a pending check is polled, a red one is a
  hard stop, one that never reports times out into a stop naming the --admin
  break-glass, and a required-check block is excluded from the #517 --admin
  auto-retry (a review block still triggers it). A base with no required checks
  takes the original path unchanged.
- If the base advances during that wait and its new tip is not already in HEAD,
  clean-stop before the review gate or squash (issue #767); unreadable tips fail
  open, while --allow-base-move and --admin are conscious overrides.
- Required contexts are resolved from BOTH mechanisms GitHub offers - classic
  branch protection and repository RULESETS - and only a successful response
  counts as data (issue #610). An error body is never mistaken for a context, a
  base with no protection of either kind skips the wait outright, and when
  neither source is readable the PR's own checks decide: green merges, red stops,
  pending waits then fails open (GitHub enforces the posture server-side anyway).
- Open stacked child PRs are retargeted to the resolved default branch before
  the squash can delete their base (poker-measure#405); unreadable enumeration,
  default metadata, or individual edits stay fail-open and visible by marker.
- Return non-zero only when the PR genuinely did not merge - and non-zero on
  EVERY refusal to merge, since /flow:auto Step 6 trusts the exit code.

``gh`` and ``git`` are stubbed via the GH_PR_MERGE_GH / GH_PR_MERGE_GIT env hooks;
each stub appends its argv to a call log the tests assert against.
"""

from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
from pathlib import Path
from typing import Any

import pytest

ROOT = Path(__file__).resolve().parents[1]
SCRIPT = ROOT / "scripts" / "gh-pr-merge.sh"


def _write_stub(path: Path, body: str) -> None:
    path.write_text("#!/usr/bin/env bash\n" + body)
    path.chmod(0o755)


def _make_stubs(
    tmp_path: Path,
    *,
    merge_exit: int = 0,
    pr_state: str = "MERGED",
    mergeable: str | list[str] = "MERGEABLE",
    merge_outcomes: list[tuple[int, str]] | None = None,
    viewer_permission: str = "ADMIN",
    required_contexts: list[str] | None = None,
    protection_ok: bool = True,
    ruleset_contexts: list[str] | None = None,
    ruleset_ok: bool = True,
    check_rollup: list[list[tuple[str, str]]] | None = None,
    review_decision: str = "",
    pr_title: str = "",
    pr_body: str = "",
    pr_commits: list[str] | None = None,
    commits_ok: bool = True,
    title_ok: bool = True,
    pr_deletions: list[str] | None = None,
    deletions_ok: bool = True,
    merge_commit: str = "",
    pr_files: list[str] | None = None,
    landed_paths: list[str] | None = None,
    repo_full: str = "cooneycw/claude-power-pack",
    head_sha: str = "deadfeed0000000000000000000000000000face",
    pr_up_to_date: bool = False,
    ancestors_in_head: list[str] | None = None,
    base_tips: list[str] | None = None,
    tested_tree: str = "0f00d0f00d0f00d0f00d0f00d0f00d0f00d0f00",
    woodpecker_lookup_ok: bool = True,
    woodpecker_repo_id: str = "42",
    woodpecker_pipeline_statuses: list[str] | None = None,
    stacked_children: list[int] | None = None,
    default_branch: str = "main",
    pr_list_ok: bool = True,
    default_branch_ok: bool = True,
    pr_edit_failures: list[int] | None = None,
    sibling_worktree_branch: str | None = None,
    remote_branch_after_merge: str = "absent",
    # Issue #852. The cleanup marker needs two things the old harness could not
    # say, for the same reason #811 had to widen `pr_up_to_date`: one value
    # answering every question makes the questions agree by construction.
    #   push_delete_ok         - whether `git push origin --delete` succeeds.
    #                            It always did before, so the failure path -
    #                            the only path that can report anything but
    #                            `ok` - was unreachable from a test.
    #   remote_branch_on_recheck - the SECOND `ls-remote` outcome, taken only
    #                            after a failed delete. Defaults to None,
    #                            meaning "same as the first", which is what
    #                            every pre-existing test already assumed.
    push_delete_ok: bool = True,
    remote_branch_on_recheck: str | None = None,
    #: Issue #916. What `gh pr view --json headRefName,headRefOid` answers -
    #: the PR's REMOTE head, which is the commit the MERGED block records as
    #: landed. NOT the local tip (cross-model review): the local branch can be
    #: ahead of the merged head, and recording it would mark unmerged work as
    #: landed. ``pr_head_ref_name`` defaults to the branch the #916 tests run
    #: under; a mismatch (any other branch) makes the helper write nothing,
    #: which is how every pre-#916 test keeps its byte-identical behaviour.
    pr_head_oid: str = "a1b2c3d4e5f60718293a4b5c6d7e8f9012345678",
    pr_head_ref_name: str = "issue-916-fix",
    #: Issue #1543. A SEQUENCE of PR-head oids, one per headRefOid read, the
    #: last repeating - so a head can match at one read and differ at a later
    #: one. None keeps the constant ``pr_head_oid`` every test before #1543 uses.
    pr_head_oid_seq: list[str] | None = None,
    #: What `git rev-parse --verify --quiet refs/heads/<branch>` answers: the
    #: LOCAL tip. Deliberately a different oid from ``pr_head_oid`` so that a
    #: helper recording the local tip is caught recording the WRONG commit,
    #: rather than recording nothing (which the fail-open path also does).
    local_tip: str = "10ca1710ca1710ca1710ca1710ca1710ca1710ca",
    #: Issue #1262. What the PRE-merge `gh pr view --json state,number` answers.
    #: Separate from ``pr_state`` (the POST-merge read) because every existing
    #: test scripts ``pr_state="MERGED"`` to mean "the merge we are about to do
    #: lands" - one knob for both reads would make every test an already-merged
    #: PR. Default OPEN keeps every pre-#1262 test on its original path.
    pr_state_before: str = "OPEN",
    #: Issue #1262. The REST `pulls/N/files --paginate` listing, and the PR's
    #: `changedFiles` count. None means "the same as ``pr_files``" and its length.
    api_files: list[str] | None = None,
    changed_files: int | None = None,
    #: Issue #1262. The HEAD a sibling worktree reports in `git worktree list
    #: --porcelain`. None prints no HEAD line, which is the pre-#1262 shape.
    sibling_worktree_head: str | None = None,
    #: Issue #1262 counter-model review. The sha the post-merge `ls-remote` prints
    #: when the remote branch is present (None prints nothing - the pre-#1262
    #: shape); whether the PR is from a fork; whether `git worktree list` works.
    remote_branch_tip: str | None = None,
    is_cross_repository: bool = False,
    worktree_list_ok: bool = True,
) -> dict:
    """Create fake gh/git that log their args and honour a scripted outcome.

    ``mergeable`` scripts the ``gh pr view --json mergeable`` poll (issue #485):
    pass a single value, or a sequence consumed one value per poll (staying on
    the last once exhausted) to model a transient UNKNOWN that resolves.

    ``merge_outcomes`` scripts successive ``gh pr merge`` calls (issue #502) as
    ``(exit_code, stderr_message)`` pairs consumed one per call, staying on the
    last once exhausted. Defaults to ``[(merge_exit, "")]``.

    ``viewer_permission`` scripts ``gh repo view --json viewerPermission`` - the
    repo-admin check that gates the branch-protection --admin retry (issue #517).

    ``required_contexts`` scripts the base branch's CLASSIC branch-protection
    required status checks (issue #577); empty (the default) means the branch
    requires none, so the pre-merge wait is inert and every pre-#577 test
    exercises the original path unchanged. ``ruleset_contexts`` scripts the same
    thing for the RULESETS endpoint (issue #610), the mechanism classic
    protection cannot see.

    ``protection_ok`` / ``ruleset_ok`` control whether each endpoint ANSWERS.
    Setting one False makes that ``gh api`` call behave the way the real one does
    on a 404: the error body goes to STDOUT (unfiltered by --jq) and gh exits
    non-zero - the exact shape that, pre-#610, was mapped into the required-context
    list and waited on until it timed out.

    ``check_rollup`` scripts ``gh pr view --json statusCheckRollup`` as a list of
    polls, each a list of ``(name, state)`` pairs, consumed one poll per call and
    staying on the last once exhausted.

    ``review_decision`` scripts ``gh pr view --json reviewDecision`` (issue
    #579). Empty (the default) models a repo with no review protection - the
    review gate fails open and every pre-#579 test exercises its original path
    unchanged.

    ``pr_title`` / ``pr_body`` script ``gh pr view --json title`` / ``--json
    body`` - the squash subject/body derivation (issue #655). An empty title
    (the default) rides the fail-open path (no --subject/--body added), so
    every pre-#655 test exercises its original merge argv unchanged.
    ``title_ok=False`` makes the title fetch FAIL (exit 1, no output), the API
    hiccup the fail-open exists for. Each ``gh pr merge`` call also dumps its
    exact argv (NUL-separated) to ``merge_argv_<n>`` so tests can assert arg
    BOUNDARIES - a multiline --body must arrive as one argument.

    ``pr_commits`` scripts ``gh pr view --json commits`` - the commit-subject
    close-keyword scan (issue #794): every entry becomes one commit's headline
    (a synthetic short sha is generated per entry so ``commit:<sha>`` source
    labels stay distinct). Empty (the default) means the branch has no commits
    to add to the scan, so every pre-#794 test exercises its original behavior
    unchanged. ``commits_ok=False`` makes that fetch FAIL (exit 1), the
    fail-open case where title/body are still scanned regardless.

    ``pr_deletions`` scripts the pre-squash ``git diff --diff-filter=D`` read
    (issue #657); ``deletions_ok=False`` makes that diff FAIL (exit 1), the
    unreadable-input case that must print ``skipped``. ``merge_commit`` /
    ``pr_files`` / ``landed_paths`` script the post-merge completeness read:
    the PR's merge-commit sha, its file list, and the paths the landed squash
    actually touched. The empty defaults ride the ``skipped`` fail-open path,
    so every pre-#657 test exercises its original behavior unchanged.

    ``ancestors_in_head`` lists the shas that ARE contained in HEAD, answering
    each ``--is-ancestor`` question on its own merits (issue #810). Prefer it
    over ``pr_up_to_date`` whenever a test involves both the invocation-time
    staleness check and the post-wait movement check, because those two ask
    about DIFFERENT shas and a single boolean makes them agree by construction.
    When it is None the older boolean applies unchanged, so every pre-#810 test
    keeps its original behaviour.

    ``pr_up_to_date`` scripts the ``git merge-base --is-ancestor`` ancestry
    checks behind the #767 base-move guard and #716 tested-tree trailer;
    ``tested_tree`` is what ``git rev-parse HEAD^{tree}`` answers. Default
    ``False`` is the SAFE default (no trailer), so every pre-#716 test
    exercises its original argv unchanged without needing to know this
    parameter exists.

    ``base_tips`` scripts successive ``git rev-parse
    refs/remotes/origin/main`` reads around the #767 required-check wait,
    consumed one value per read and staying on the last once exhausted. The
    default ``None`` leaves those commands unmatched, preserving the prior
    stub's successful empty output and exercising the fail-open path.

    ``repo_full`` / ``head_sha`` script ``gh repo view --json nameWithOwner``
    and ``git rev-parse HEAD`` - both consulted by the #717 Woodpecker
    queue-wait, which itself only activates when ``WOODPECKER_API_TOKEN`` is
    set via ``extra_env`` (the default test env has it popped, so the whole
    feature is a no-op unless a test opts in). ``woodpecker_lookup_ok=False``
    makes the repo-id lookup curl call FAIL (the token-set-but-unresolvable
    case). ``woodpecker_pipeline_statuses`` scripts successive
    ``.../pipelines`` polls (one status consumed per call, staying on the
    last once exhausted); the default ``None`` answers "running" so an
    opted-in test that does not care about queuing sees an instant pass-through.

    ``stacked_children`` scripts the open PR numbers returned by ``gh pr list
    --base <branch>`` (poker-measure#405). ``pr_list_ok=False`` makes that
    enumeration unreadable. ``default_branch`` / ``default_branch_ok`` script
    ``gh repo view --json defaultBranchRef``; ``pr_edit_failures`` names child
    PRs whose otherwise logged ``gh pr edit --base`` call fails. Every failure
    is advisory so the merge path remains fail-open.

    ``sibling_worktree_branch`` scripts ``git worktree list --porcelain``
    (issue #848): when set, the stub reports a worktree OTHER than the
    invoking cwd checked out on this branch name, so
    ``branch_checked_out_in_sibling_worktree`` finds it. The default ``None``
    reports only the invoking cwd itself, matching the ordinary case (no
    sibling holds the branch) that every pre-#848 test exercises unchanged -
    that test surface needs no stubbing to stay correct.

    ``remote_branch_after_merge`` scripts ``git ls-remote --exit-code --heads
    origin <branch>``, the post-merge verification that decides whether the
    manual cleanup push fires (issue #848): ``"present"`` (ref still there,
    exit 0), ``"absent"`` (git's own "no such ref" signal, exit 2 - the
    default, matching the common case where gh's own --delete-branch already
    did the work), or ``"unreachable"`` (exit 128, an unreadable remote -
    treated as unknown, never as absent, so the cleanup push still fires).
    """
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    call_log = tmp_path / "calls.log"

    # Persist the mergeability sequence + a counter the gh stub advances per poll.
    head_seq_file = tmp_path / "head_seq"
    head_ctr_file = tmp_path / "head_ctr"
    head_seq_file.write_text("\n".join(pr_head_oid_seq or [pr_head_oid]) + "\n")
    seq_file = tmp_path / "mergeable_seq"
    ctr_file = tmp_path / "mergeable_ctr"
    vals = [mergeable] if isinstance(mergeable, str) else list(mergeable)
    seq_file.write_text("\n".join(vals) + "\n")

    # Same scheme for the per-call merge outcomes (`exit_code|stderr` lines).
    merge_seq_file = tmp_path / "merge_seq"
    merge_ctr_file = tmp_path / "merge_ctr"
    outcomes = merge_outcomes if merge_outcomes is not None else [(merge_exit, "")]
    merge_seq_file.write_text("".join(f"{code}|{msg}\n" for code, msg in outcomes))

    # Issue #577: the base branch's required contexts, and the per-poll rollup.
    # Issue #610: the same, from the rulesets endpoint. Both hold the POST-jq
    # output (one context per line); the stub ignores the --jq filter, exactly as
    # the pre-existing required-contexts stub does.
    req_file = tmp_path / "required_contexts"
    req_file.write_text("".join(f"{c}\n" for c in (required_contexts or [])))
    rules_file = tmp_path / "ruleset_contexts"
    rules_file.write_text("".join(f"{c}\n" for c in (ruleset_contexts or [])))
    req_identity_file = tmp_path / "required_identities"
    req_identity_file.write_text("".join('legacy|' + json.dumps(c) + "\n" for c in (required_contexts or [])))
    rules_identity_file = tmp_path / "ruleset_identities"
    rules_identity_file.write_text("".join('legacy|' + json.dumps(c) + "\n" for c in (ruleset_contexts or [])))
    # The verbatim 404 body GitHub returns for a branch with no CLASSIC protection
    # - including one guarded by a ruleset, which this endpoint cannot see.
    not_protected = (
        '{"message":"Branch not protected","documentation_url":'
        '"https://docs.github.com/rest/branches/branch-protection'
        '#get-status-checks-protection","status":"404"}'
    )
    rollup_seq_file = tmp_path / "rollup_seq"
    rollup_ctr_file = tmp_path / "rollup_ctr"
    # One line per poll; states within a poll are comma-separated `name=state`.
    rollup_polls = check_rollup if check_rollup is not None else [[]]
    rollup_seq_file.write_text(
        "".join(",".join(f"{n}={s}" for n, s in poll) + "\n" for poll in rollup_polls)
    )

    rollup_identity_file = tmp_path / "rollup_identity_seq"
    rollup_identity_file.write_text(
        "".join(",".join('legacy|' + json.dumps(n) + '=' + s for n, s in poll) + "\n" for poll in rollup_polls)
    )

    # Issue #655: the PR title/body the squash subject derivation reads. Files,
    # not inline echo, so a multiline body (or one full of shell metacharacters)
    # round-trips byte-exact through the stub.
    title_file = tmp_path / "pr_title"
    title_file.write_text(pr_title)
    body_file = tmp_path / "pr_body"
    body_file.write_text(pr_body)

    # Issue #794: one synthetic short sha + subject per commit, separated by
    # \037 (unit separator) - the exact shape close_keyword_scan_sources()'s
    # --jq filter produces (never tab/space: issues #698/#700 forbid an
    # IFS-whitespace `read`, since a delimiter that can appear in real text
    # shifts fields silently instead of erroring).
    commits_file = tmp_path / "pr_commits"
    commits_file.write_text(
        "".join(f"c0mmit{i:02d}\x1f{subject}\n" for i, subject in enumerate(pr_commits or []))
    )

    # Issue #657: the deletion-surfacing and completeness reads.
    deletions_file = tmp_path / "pr_deletions"
    deletions_file.write_text("".join(f"{p}\n" for p in (pr_deletions or [])))
    files_file = tmp_path / "pr_files"
    # `gh pr view --json files` is capped at 100 entries by GitHub's GraphQL
    # connection, silently - which is issue #1262's whole defect, so the stub
    # reproduces the cap rather than hiding it.
    files_file.write_text("".join(f"{p}\n" for p in (pr_files or [])[:100]))
    api_files_file = tmp_path / "api_files"
    api_listing = pr_files if api_files is None else api_files
    api_files_file.write_text("".join(f"{p}\n" for p in (api_listing or [])))
    n_changed = len(pr_files or []) if changed_files is None else changed_files
    cross_repo_answer = "true" if is_cross_repository else "false"
    landed_file = tmp_path / "landed_paths"
    landed_file.write_text("".join(f"{p}\n" for p in (landed_paths or [])))

    # Issue #767: successive fetched base-tip reads around the required-check
    # wait. None deliberately leaves the rev-parse command unmatched below,
    # preserving the git stub's original successful empty-output behavior.
    base_tip_seq_file = tmp_path / "base_tip_seq"
    base_tip_ctr_file = tmp_path / "base_tip_ctr"
    if base_tips is not None:
        base_tip_seq_file.write_text("".join(f"{tip}\n" for tip in base_tips))

    # poker-measure#405: open stacked children returned after gh applies the
    # `--jq '.[].number'` filter, one PR number per line.
    stacked_file = tmp_path / "stacked_children"
    stacked_file.write_text("".join(f"{n}\n" for n in (stacked_children or [])))
    edit_failures = " ".join(str(n) for n in (pr_edit_failures or []))

    # Issue #848: a sibling worktree (any path other than the invoking cwd)
    # holding this branch, reported by `git worktree list --porcelain`. Empty
    # (the default) means no sibling holds it - the common case.
    sibling_file = tmp_path / "sibling_worktree_branch"
    sibling_file.write_text(sibling_worktree_branch or "")

    # Issue #848: the post-merge `ls-remote --exit-code` outcome. Three real
    # exit codes, not two - see the docstring above for why "unreachable"
    # must never collapse into "absent".
    _LS_EXIT = {"present": 0, "absent": 2, "unreachable": 128}
    ls_remote_exit = _LS_EXIT[remote_branch_after_merge]
    # Issue #852: the re-check after a failed delete. A file-backed counter makes
    # the two calls answerable differently - the first ls-remote decides whether
    # to attempt a delete at all, the second decides what the marker reports.
    ls_recheck_exit = _LS_EXIT[remote_branch_on_recheck or remote_branch_after_merge]
    ls_ctr_file = tmp_path / "ls_remote_ctr"

    # gh: log argv; `pr merge` honours the next scripted (exit, stderr) outcome;
    # `pr view --json mergeable` echoes the next scripted mergeable value; any
    # other `pr view` echoes pr_state.
    _write_stub(
        bin_dir / "gh",
        f'echo "gh $*" >> "{call_log}"\n'
        'if [[ "$1 $2" == "pr merge" ]]; then\n'
        f'  ctr=$(cat "{merge_ctr_file}" 2>/dev/null || echo 0)\n'
        # Exact argv capture for this merge call (issue #655): NUL-separated so
        # a multiline --body stays one recoverable argument.
        f'  printf \'%s\\0\' "$@" > "{tmp_path}/merge_argv_$ctr"\n'
        f'  mapfile -t lines < "{merge_seq_file}"\n'
        "  idx=$ctr\n"
        "  if (( idx >= ${#lines[@]} )); then idx=$(( ${#lines[@]} - 1 )); fi\n"
        f'  echo $(( ctr + 1 )) > "{merge_ctr_file}"\n'
        '  IFS="|" read -r code msg <<< "${lines[$idx]}"\n'
        '  if [[ -n "$msg" ]]; then echo "$msg" >&2; fi\n'
        '  exit "$code"\n'
        'elif [[ "$1" == "api" ]]; then\n'
        # Match on the PATH, not on "$*": the rulesets jq filter also contains the
        # string `required_status_checks`, so a naive match routes it wrongly.
        '  if [[ "$2" == *"/protection/required_status_checks" ]]; then\n'
        + (
            f'    if [[ "$*" == *"legacy|"* ]]; then cat "{req_identity_file}"; else cat "{req_file}"; fi\n'
            if protection_ok else f"    echo '{not_protected}'\n    exit 1\n"
        )
        + '  elif [[ "$2" == *"/pulls/"*"/files"* ]]; then\n'
        f'    cat "{api_files_file}"\n'
        + '  elif [[ "$2" == *"/rules/branches/"* ]]; then\n'
        + (
            f'    if [[ "$*" == *"legacy|"* ]]; then cat "{rules_identity_file}"; else cat "{rules_file}"; fi\n'
            if ruleset_ok
            else '    echo \'{"message":"Not Found","status":"404"}\'\n    exit 1\n'
        )
        + "  fi\n"
        "  exit 0\n"
        'elif [[ "$1 $2" == "pr list" ]]; then\n'
        + (f'  cat "{stacked_file}"\n' if pr_list_ok else "  exit 1\n")
        + "  exit 0\n"
        'elif [[ "$1 $2" == "pr edit" ]]; then\n'
        f'  for failed in {edit_failures or "__none__"}; do\n'
        '    [[ "$3" == "$failed" ]] && exit 1\n'
        "  done\n"
        "  exit 0\n"
        'elif [[ "$1 $2" == "pr view" ]]; then\n'
        '  if [[ "$*" == *"--json state,number"* ]]; then\n'
        f'    echo "{pr_state_before}"\n'
        '  elif [[ "$*" == *isCrossRepository* ]]; then\n'
        f'    echo "{cross_repo_answer}"\n'
        '  elif [[ "$*" == *changedFiles* ]]; then\n'
        f'    echo "{n_changed}"\n'
        '  elif [[ "$*" == *baseRefName* ]]; then\n'
        '    echo "main"\n'
        '  elif [[ "$*" == *statusCheckRollup* ]]; then\n'
        f'    ctr=$(cat "{rollup_ctr_file}" 2>/dev/null || echo 0)\n'
        f'    if [[ "$*" == *"legacy|"* ]]; then mapfile -t polls < "{rollup_identity_file}"; '
        f'else mapfile -t polls < "{rollup_seq_file}"; fi\n'
        "    idx=$ctr\n"
        "    if (( idx >= ${#polls[@]} )); then idx=$(( ${#polls[@]} - 1 )); fi\n"
        f'    echo $(( ctr + 1 )) > "{rollup_ctr_file}"\n'
        '    IFS="," read -ra entries <<< "${polls[$idx]}"\n'
        '    for e in "${entries[@]}"; do\n'
        '      [[ -z "$e" ]] && continue\n'
        '      echo "${e%%=*}|${e##*=}"\n'
        "    done\n"
        '  elif [[ "$*" == *mergeable* ]]; then\n'
        f'    ctr=$(cat "{ctr_file}" 2>/dev/null || echo 0)\n'
        f'    mapfile -t vals < "{seq_file}"\n'
        "    idx=$ctr\n"
        "    if (( idx >= ${#vals[@]} )); then idx=$(( ${#vals[@]} - 1 )); fi\n"
        '    echo "${vals[$idx]}"\n'
        f'    echo $(( ctr + 1 )) > "{ctr_file}"\n'
        '  elif [[ "$*" == *reviewDecision* ]]; then\n'
        f'    echo "{review_decision}"\n'
        '  elif [[ "$*" == *"--json title"* ]]; then\n'
        + (f'    cat "{title_file}"; echo\n' if title_ok else "    exit 1\n")
        + '  elif [[ "$*" == *"--json body"* ]]; then\n'
        f'    cat "{body_file}"; echo\n'
        '  elif [[ "$*" == *"--json commits"* ]]; then\n'
        + (f'    cat "{commits_file}"\n' if commits_ok else "    exit 1\n")
        + '  elif [[ "$*" == *headRefOid* ]]; then\n'
        # Issue #916: `.headRefName + " " + .headRefOid` as the helper's --jq
        # renders it. An empty oid models an unreadable head.
        f'    hctr=$(cat "{head_ctr_file}" 2>/dev/null || echo 0)\n'
        f'    mapfile -t heads < "{head_seq_file}"\n'
        "    hidx=$hctr\n"
        "    if (( hidx >= ${#heads[@]} )); then hidx=$(( ${#heads[@]} - 1 )); fi\n"
        f'    echo "{pr_head_ref_name} ${{heads[$hidx]}}"\n'
        f'    echo $(( hctr + 1 )) > "{head_ctr_file}"\n'
        '  elif [[ "$*" == *mergeCommit* ]]; then\n'
        f'    echo "{merge_commit}"\n'
        '  elif [[ "$*" == *"--json files"* ]]; then\n'
        f'    cat "{files_file}"\n'
        "  else\n"
        f'    echo "{pr_state}"\n'
        "  fi\n"
        "  exit 0\n"
        'elif [[ "$1 $2" == "repo view" ]]; then\n'
        '  if [[ "$*" == *defaultBranchRef* ]]; then\n'
        + (f'    echo "{default_branch}"\n' if default_branch_ok else "    exit 1\n")
        + '  elif [[ "$*" == *nameWithOwner* ]]; then\n'
        f'    echo "{repo_full}"\n'
        "  else\n"
        f'    echo "{viewer_permission}"\n'
        "  fi\n"
        "  exit 0\n"
        "fi\n"
        "exit 0\n",
    )
    # git: log argv. rev-parse --show-toplevel answers with the cwd (a real
    # root, so the #657 ref-scoped reads proceed); the deletion diff and the
    # landed-paths diff answer from their fixture files; the tree/ancestor/HEAD
    # checks (issues #716, #717, #767) answer from the scripted knobs above;
    # everything else succeeds silently.
    _write_stub(
        bin_dir / "git",
        f'echo "git $*" >> "{call_log}"\n'
        'if [[ "$*" == *"rev-parse --show-toplevel"* ]]; then\n'
        "  pwd\n"
        'elif [[ "$*" == *"rev-parse --verify --quiet refs/heads/"* ]]; then\n'
        f'  echo "{local_tip}"\n'
        'elif [[ "$*" == *"rev-parse"*"HEAD^{tree}"* ]]; then\n'
        f'  echo "{tested_tree}"\n'
        + (
            'elif [[ "$*" == *"rev-parse refs/remotes/origin/main"* ]]; then\n'
            f'  ctr=$(cat "{base_tip_ctr_file}" 2>/dev/null || echo 0)\n'
            f'  mapfile -t tips < "{base_tip_seq_file}"\n'
            '  (( ${#tips[@]} == 0 )) && exit 0\n'
            '  idx=$ctr\n'
            '  if (( idx >= ${#tips[@]} )); then idx=$(( ${#tips[@]} - 1 )); fi\n'
            f'  echo $(( ctr + 1 )) > "{base_tip_ctr_file}"\n'
            '  printf \'%s\\n\' "${tips[$idx]}"\n'
            if base_tips is not None
            else ""
        )
        + 'elif [[ "$*" == *"merge-base --is-ancestor"* ]]; then\n'
        + (
            # Per-SHA ancestry (issue #810). `pr_up_to_date` is one boolean for
            # every ancestry question, which cannot express the state a normal
            # in-flight PR is in: it CONTAINS the base it was cut from and does
            # NOT contain a base that moved after. Both guards ask
            # `--is-ancestor <sha> HEAD`, so answering them identically forces
            # a test to choose which guard it can exercise.
            '  for __a in ' + " ".join(f'"{sha}"' for sha in ancestors_in_head)
            + '; do\n'
            '    case "$*" in *"$__a"*) exit 0 ;; esac\n'
            '  done\n'
            '  exit 1\n'
            if ancestors_in_head
            else ("  exit 0\n" if pr_up_to_date else "  exit 1\n")
        )
        # `*rev-parse HEAD` (suffix), so the #1262 BASE_STALE message's
        # `git -C <root> rev-parse HEAD` is answered like the bare form.
        + 'elif [[ "$*" == *"rev-parse HEAD" ]]; then\n'
        f'  echo "{head_sha}"\n'
        'elif [[ "$*" == *"--diff-filter=D"* ]]; then\n'
        + (f'  cat "{deletions_file}"\n' if deletions_ok else "  exit 1\n")
        + 'elif [[ "$*" == *"diff --name-only"* ]]; then\n'
        f'  cat "{landed_file}"\n'
        # Issue #848: report the invoking cwd as one worktree, plus - only when
        # scripted - a SIBLING at a different path holding sibling_worktree_branch.
        # `pwd` here is the actual cwd at run time, matching the "self" the
        # script's own rev-parse --show-toplevel answers with above.
        'elif [[ "$*" == *"worktree list --porcelain"* ]]; then\n'
        + ("" if worktree_list_ok else "  exit 128\n")
        + '  printf \'worktree %s\\nbranch refs/heads/__self__\\n\\n\' "$(pwd)"\n'
        f'  sib=$(cat "{sibling_file}" 2>/dev/null || true)\n'
        '  if [[ -n "$sib" ]]; then\n'
        + (
            f'    printf \'worktree %s\\nHEAD %s\\nbranch refs/heads/%s\\n\\n\' '
            f'"{tmp_path}/sibling-wt" "{sibling_worktree_head}" "$sib"\n'
            if sibling_worktree_head
            else f'    printf \'worktree %s\\nbranch refs/heads/%s\\n\\n\' "{tmp_path}/sibling-wt" "$sib"\n'
        )
        + "  fi\n"
        'elif [[ "$*" == *"ls-remote --exit-code --heads origin"* ]]; then\n'
        f'  n=$(cat "{ls_ctr_file}" 2>/dev/null || echo 0)\n'
        f'  echo $(( n + 1 )) > "{ls_ctr_file}"\n'
        + (
            f'  [[ $n -eq 0 && {ls_remote_exit} -eq 0 ]] && printf \'%s\\trefs/heads/x\\n\' "{remote_branch_tip}"\n'
            if remote_branch_tip
            else ""
        )
        + f'  if [[ $n -eq 0 ]]; then exit {ls_remote_exit}; else exit {ls_recheck_exit}; fi\n'
        'elif [[ "$*" == *"push origin --delete"* ]]; then\n'
        + ("  exit 0\n" if push_delete_ok else "  exit 1\n")
        + "fi\n"
        "exit 0\n",
    )

    # curl: log argv. Only consulted by the #717 Woodpecker queue-wait, which
    # itself only fires when WOODPECKER_API_TOKEN is set (via extra_env) - so
    # this stub is inert for every test that does not opt in.
    wp_seq_file = tmp_path / "woodpecker_statuses"
    wp_ctr_file = tmp_path / "woodpecker_status_ctr"
    wp_statuses = woodpecker_pipeline_statuses if woodpecker_pipeline_statuses is not None else ["running"]
    wp_seq_file.write_text("\n".join(wp_statuses) + "\n")
    _write_stub(
        bin_dir / "curl",
        # Read the header gh-pr-merge.sh pipes in (`-H @-`). A stub that exits
        # without reading it can close the pipe before the writer runs; under
        # pipefail the repo-id lookup then fails, the queue wait is skipped by
        # design, and the test counts zero polls (issue #1718, `assert 0 == 3`).
        # Only where a header is piped: anywhere else stdin is not ours to read.
        'case " $* " in *" @- "*) cat >/dev/null 2>&1 || true ;; esac\n'
        f'echo "curl $*" >> "{call_log}"\n'
        'if [[ "$*" == *"/api/repos/lookup/"* ]]; then\n'
        + (
            f'  echo \'{{"id": "{woodpecker_repo_id}"}}\'\n'
            if woodpecker_lookup_ok
            else "  exit 22\n"
        )
        + 'elif [[ "$*" == *"/pipelines?per_page=5"* ]]; then\n'
        f'  ctr=$(cat "{wp_ctr_file}" 2>/dev/null || echo 0)\n'
        f'  mapfile -t statuses < "{wp_seq_file}"\n'
        "  idx=$ctr\n"
        "  if (( idx >= ${#statuses[@]} )); then idx=$(( ${#statuses[@]} - 1 )); fi\n"
        f'  echo $(( ctr + 1 )) > "{wp_ctr_file}"\n'
        f'  echo "[{{\\"commit\\": \\"{head_sha}\\", \\"status\\": \\"${{statuses[$idx]}}\\"}}]"\n'
        "fi\n"
        "exit 0\n",
    )

    return {
        "GH_PR_MERGE_GH": str(bin_dir / "gh"),
        "GH_PR_MERGE_GIT": str(bin_dir / "git"),
        "GH_PR_MERGE_CURL": str(bin_dir / "curl"),
        "_call_log": call_log,
    }


def _run(
    cwd: Path, stubs: dict, *args: str, extra_env: dict[str, str] | None = None
) -> subprocess.CompletedProcess[str]:
    # These cases exercise merge guards with a valid project record. Provider
    # refusal and host snapshot controls have their own cases.
    record = cwd / ".claude/cicd.yml"
    if not record.exists():
        record.parent.mkdir(exist_ok=True)
        record.write_text("pipeline:\n  providers: [woodpecker]\n")
    env = os.environ.copy()
    env.pop("CPP_KYLE_COORDINATION_ADMISSION", None)
    env.pop("CPP_GH_MERGE_SOCKET", None)
    env["CPP_COORDINATION_ADMISSION_FILE"] = str(cwd / "absent-coordination-flag")
    env.pop("GH_PR_MERGE_STRICT_DELETIONS", None)  # host setting must not leak in
    # A real WOODPECKER_API_TOKEN/SERVER on the host must never leak into a test -
    # it would make the #717 queue-wait code hit the real Woodpecker server
    # instead of the stub (issue #716/#717 test isolation).
    env.pop("WOODPECKER_API_TOKEN", None)
    env.pop("WOODPECKER_SERVER", None)
    # Defaults (overridable via extra_env): timing/attempt knobs a specific
    # test may want to tune.
    env["GH_PR_MERGE_POLL_DELAY"] = "0"  # keep the mergeability poll instant in tests
    env["GH_PR_MERGE_CONFLICT_SETTLE"] = "0"  # keep the CONFLICTING settle window instant in tests
    env["GH_PR_MERGE_POLL_ATTEMPTS"] = "5"  # pinned, same convention as *_ATTEMPTS below
    env["GH_PR_MERGE_BASE_RETRY_DELAY"] = "0"  # keep the base-modified retry instant too
    env["GH_PR_MERGE_CHECK_DELAY"] = "0"  # and the #577 required-check wait
    env["GH_PR_MERGE_CHECK_ATTEMPTS"] = "3"  # bounded, so the timeout path is testable
    env["GH_PR_MERGE_QUEUE_WAIT_DELAY"] = "0"  # and the #717 queue-wait budget
    env["GH_PR_MERGE_QUEUE_WAIT_ATTEMPTS"] = "3"  # bounded, so the timeout path is testable
    if extra_env:
        # Applied LAST so a caller's override always wins over the defaults
        # above - previously this ran first and was silently clobbered for
        # any key this function also sets a default for (issue #805 review:
        # this is exactly what happened to the one test that overrides
        # GH_PR_MERGE_CONFLICT_SETTLE). The three stub-path keys are NOT
        # defaults, though - see the invariants block below - so an attempt
        # to override one of those is rejected here rather than silently
        # allowed to win.
        assert not (
            set(extra_env) & {"GH_PR_MERGE_GH", "GH_PR_MERGE_GIT", "GH_PR_MERGE_CURL"}
        ), "the stub binary paths are invariants, not overridable via extra_env"
        env.update(extra_env)
        if env.get("WOODPECKER_API_TOKEN") and not env.get("WOODPECKER_SERVER"):
            env["WOODPECKER_SERVER"] = "https://wp.example.invalid"
        if "CPP_KYLE_COORDINATION_ADMISSION" in extra_env:
            value = extra_env["CPP_KYLE_COORDINATION_ADMISSION"]
            flag = cwd / "coordination-flag"
            flag.write_text("on\n" if value == "1" else value)
            env["CPP_COORDINATION_ADMISSION_FILE"] = str(flag)
            env.pop("CPP_KYLE_COORDINATION_ADMISSION", None)

    # Invariants (never overridable, not even via extra_env): the stub binary
    # paths. Set AFTER extra_env so nothing can point a test at the real
    # gh/git/curl on the host - this is what keeps the suite hermetic (issue
    # #805 review: pulling extra_env earlier for the defaults above must not
    # also loosen this).
    env["GH_PR_MERGE_GH"] = stubs["GH_PR_MERGE_GH"]
    env["GH_PR_MERGE_GIT"] = stubs["GH_PR_MERGE_GIT"]
    env["GH_PR_MERGE_CURL"] = stubs["GH_PR_MERGE_CURL"]
    # Admission cases must never reach a real authority, even on a managed host.
    if not extra_env or "CPP_KYLE_LOCK_BIN" not in extra_env:
        env["CPP_KYLE_LOCK_BIN"] = str(ROOT / "tests/fixtures/gh-pr-merge-coordination/fake-lock.py")
        env["MERGE_LOCK_LOG"] = str(stubs["_call_log"])
        env["MERGE_LOCK_SCENARIO"] = "success"
    return subprocess.run(
        ["bash", str(SCRIPT), *args],
        check=False,
        cwd=cwd,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
        env=env,
    )


def _linked_worktree(tmp_path: Path) -> Path:
    """A cwd whose .git is a FILE - what a linked/native worktree looks like."""
    wt = tmp_path / "wt"
    wt.mkdir()
    (wt / ".git").write_text("gitdir: /repo/.git/worktrees/wt\n")
    return wt


def _primary_repo(tmp_path: Path) -> Path:
    """A cwd whose .git is a DIRECTORY - the primary checkout."""
    repo = tmp_path / "repo"
    repo.mkdir()
    (repo / ".git").mkdir()
    return repo


def _calls(stubs: dict) -> list[str]:
    log = stubs["_call_log"]
    return log.read_text().splitlines() if log.exists() else []


def _merge_argvs(tmp_path: Path) -> list[list[str]]:
    """Exact argv of each `gh pr merge` call, recovered from the NUL dumps.

    Unlike the space-joined call log, these preserve argument BOUNDARIES, so a
    multiline --body can be asserted to have arrived as one argument (#655).
    """
    argvs: list[list[str]] = []
    n = 0
    while (dump := tmp_path / f"merge_argv_{n}").exists():
        argvs.append(dump.read_bytes().decode().split("\0")[:-1])
        n += 1
    return argvs


def test_script_is_executable():
    assert SCRIPT.exists()
    assert os.access(SCRIPT, os.X_OK), "gh-pr-merge.sh must be executable"


def test_usage_error_without_args(tmp_path: Path):
    stubs = _make_stubs(tmp_path)
    result = _run(_primary_repo(tmp_path), stubs, "42")  # missing branch
    assert result.returncode == 2
    assert "Usage" in result.stderr


def test_linked_worktree_omits_delete_branch_and_deletes_remote(tmp_path: Path):
    # remote_branch_after_merge="present": gh never got --delete-branch, so
    # (realistically) the branch is still on the remote for us to clean up.
    stubs = _make_stubs(
        tmp_path, merge_exit=0, pr_state="MERGED", remote_branch_after_merge="present"
    )
    result = _run(_linked_worktree(tmp_path), stubs, "42", "issue-461-fix")
    assert result.returncode == 0, result.stderr
    calls = _calls(stubs)
    merge = next(c for c in calls if c.startswith("gh pr merge"))
    assert "--delete-branch" not in merge, "linked worktree must NOT pass --delete-branch"
    assert "--squash" in merge
    # Remote branch deleted by us, not by gh.
    assert any(c == "git push origin --delete issue-461-fix" for c in calls), calls


def test_primary_repo_keeps_delete_branch(tmp_path: Path):
    # remote_branch_after_merge default ("absent"): gh's own --delete-branch
    # already did the work, so the post-merge check must find nothing to do.
    stubs = _make_stubs(tmp_path, merge_exit=0, pr_state="MERGED")
    result = _run(_primary_repo(tmp_path), stubs, "42", "issue-461-fix")
    assert result.returncode == 0, result.stderr
    calls = _calls(stubs)
    merge = next(c for c in calls if c.startswith("gh pr merge"))
    assert "--delete-branch" in merge, "primary repo must keep --delete-branch"
    # We must NOT issue a manual remote-branch delete in the primary repo.
    assert not any("push origin --delete" in c for c in calls), calls


def test_sibling_worktree_omits_delete_branch_and_cleans_up_remote(tmp_path: Path):
    # Issue #848: invoked from the PRIMARY repo (in_linked_worktree is false),
    # but a SIBLING worktree elsewhere has the branch checked out - the shape
    # neither the old guard nor gh's own --delete-branch could see. gh must
    # never be asked to delete a branch git will refuse to release, and the
    # post-merge verification must clean up the remote branch itself.
    stubs = _make_stubs(
        tmp_path,
        merge_exit=0,
        pr_state="MERGED",
        sibling_worktree_branch="issue-848-fix",
        remote_branch_after_merge="present",
    )
    result = _run(_primary_repo(tmp_path), stubs, "42", "issue-848-fix")
    assert result.returncode == 0, result.stderr
    calls = _calls(stubs)
    merge = next(c for c in calls if c.startswith("gh pr merge"))
    assert "--delete-branch" not in merge, (
        "must not ask gh to delete a branch a sibling worktree holds"
    )
    assert "--squash" in merge
    assert any(c == "git push origin --delete issue-848-fix" for c in calls), calls


def test_sibling_worktree_check_is_inert_when_unstubbed(tmp_path: Path):
    # The additive #848 check must cost nothing in the ordinary case: a linked
    # worktree with no sibling holding the branch. sibling_worktree_branch is
    # deliberately left at its default (no porcelain entry beyond "self"), so
    # this also proves branch_checked_out_in_sibling_worktree does not error
    # when the awk script finds nothing to match.
    stubs = _make_stubs(
        tmp_path, merge_exit=0, pr_state="MERGED", remote_branch_after_merge="present"
    )
    result = _run(_linked_worktree(tmp_path), stubs, "42", "issue-461-fix")
    assert result.returncode == 0, result.stderr
    calls = _calls(stubs)
    merge = next(c for c in calls if c.startswith("gh pr merge"))
    assert "--delete-branch" not in merge


def test_unreachable_remote_still_attempts_cleanup_delete(tmp_path: Path):
    # Issue #848 review (quinn): ls-remote --exit-code has THREE outcomes, not
    # two. A remote that is merely unreachable (exit 128 - a network blip, an
    # auth hiccup) must never be read as "branch already gone" (exit 2) - that
    # would silently reintroduce the orphan this fix exists to close. Only a
    # DEFINITIVE absence skips the cleanup push; "unknown" still attempts it.
    stubs = _make_stubs(
        tmp_path, merge_exit=0, pr_state="MERGED", remote_branch_after_merge="unreachable"
    )
    result = _run(_linked_worktree(tmp_path), stubs, "42", "issue-461-fix")
    assert result.returncode == 0, result.stderr
    calls = _calls(stubs)
    assert any(c == "git push origin --delete issue-461-fix" for c in calls), calls


def test_nonzero_gh_but_merged_is_success(tmp_path: Path):
    # The exact #461 trap: gh exits non-zero on the local post-merge step, but the
    # remote squash succeeded (PR is MERGED). Must be treated as success.
    stubs = _make_stubs(tmp_path, merge_exit=1, pr_state="MERGED")
    result = _run(_linked_worktree(tmp_path), stubs, "42", "issue-461-fix")
    assert result.returncode == 0, result.stderr
    assert "merged" in result.stdout


def test_genuinely_unmerged_returns_failure(tmp_path: Path):
    stubs = _make_stubs(tmp_path, merge_exit=1, pr_state="OPEN")
    result = _run(_linked_worktree(tmp_path), stubs, "42", "issue-461-fix")
    assert result.returncode == 1
    assert "did not merge" in result.stderr


def test_primary_repo_nonzero_but_merged_is_success(tmp_path: Path):
    stubs = _make_stubs(tmp_path, merge_exit=1, pr_state="MERGED")
    result = _run(_primary_repo(tmp_path), stubs, "42", "issue-461-fix")
    assert result.returncode == 0, result.stderr
    assert "merged" in result.stdout


def test_transient_unknown_then_mergeable_proceeds(tmp_path: Path):
    # Issue #485: right after a push, mergeable is UNKNOWN for a beat, then
    # resolves to MERGEABLE. The poll must wait it out and still merge.
    stubs = _make_stubs(
        tmp_path,
        merge_exit=0,
        pr_state="MERGED",
        mergeable=["UNKNOWN", "UNKNOWN", "MERGEABLE"],
    )
    result = _run(_linked_worktree(tmp_path), stubs, "42", "issue-485-fix")
    assert result.returncode == 0, result.stderr
    assert "merged" in result.stdout
    calls = _calls(stubs)
    # Polled mergeability more than once (waited out the transient) ...
    poll_calls = [c for c in calls if c.startswith("gh pr view") and "mergeable" in c]
    assert len(poll_calls) >= 2, calls
    # ... and did go on to attempt the squash-merge.
    assert any(c.startswith("gh pr merge") for c in calls), calls


def test_conflicting_stops_before_merge(tmp_path: Path):
    # A genuinely CONFLICTING PR must stop with a clear message and never attempt
    # the merge. The stub repeats "CONFLICTING" for every poll, so the decisive
    # settle-window read (issue #805) is corroborated too.
    stubs = _make_stubs(tmp_path, mergeable="CONFLICTING")
    result = _run(_linked_worktree(tmp_path), stubs, "42", "issue-485-fix")
    assert result.returncode == 1
    assert "CONFLICTING" in result.stderr
    assert "apart" in result.stderr, "must name the measured interval, not just assert staleness"
    calls = _calls(stubs)
    assert not any(c.startswith("gh pr merge") for c in calls), "must not merge a CONFLICTING PR"


def test_persistent_unknown_fails_open_and_merges(tmp_path: Path):
    # If mergeability never resolves (stays UNKNOWN through every attempt), fail
    # open: attempt the merge anyway and let the post-merge MERGED check decide.
    stubs = _make_stubs(tmp_path, merge_exit=0, pr_state="MERGED", mergeable="UNKNOWN")
    result = _run(_linked_worktree(tmp_path), stubs, "42", "issue-485-fix")
    assert result.returncode == 0, result.stderr
    assert "merged" in result.stdout
    assert "UNKNOWN" in result.stderr  # surfaced the fail-open note
    calls = _calls(stubs)
    # Exhausted the default 5 attempts, then merged anyway.
    poll_calls = [c for c in calls if c.startswith("gh pr view") and "mergeable" in c]
    assert len(poll_calls) == 5, poll_calls
    assert any(c.startswith("gh pr merge") for c in calls), calls


def test_transient_conflicting_then_mergeable_proceeds(tmp_path: Path):
    # Issue #805: a CONFLICTING read right after a push can be exactly as stale
    # as UNKNOWN - the very next read resolving to MERGEABLE must still proceed,
    # the same as the #485 UNKNOWN case.
    stubs = _make_stubs(
        tmp_path,
        merge_exit=0,
        pr_state="MERGED",
        mergeable=["CONFLICTING", "MERGEABLE"],
    )
    result = _run(_linked_worktree(tmp_path), stubs, "42", "issue-805-fix")
    assert result.returncode == 0, result.stderr
    assert "merged" in result.stdout
    calls = _calls(stubs)
    assert any(c.startswith("gh pr merge") for c in calls), calls


def test_conflicting_survives_settle_window_then_mergeable_proceeds(tmp_path: Path):
    # The regression #805 actually reports: a CONFLICTING read that is STILL
    # CONFLICTING on every read inside the normal poll budget (all landing
    # inside the same stale window) must not be trusted until a decisive read
    # taken after the full settle window has genuinely elapsed - which here
    # reveals MERGEABLE. GH_PR_MERGE_CONFLICT_SETTLE=2 (not the test-default 0,
    # and not 1) is required to make this deterministic: $SECONDS has
    # one-second granularity, so settle=1 can cross a single tick boundary from
    # the ~100ms of real work five stub spawns take and hard-stop early
    # (flaky); settle=2 needs two tick boundaries, which that work cannot
    # reach. Costs ~2s of real wall time - the price of the one test that
    # actually proves the property.
    stubs = _make_stubs(
        tmp_path,
        merge_exit=0,
        pr_state="MERGED",
        mergeable=["CONFLICTING"] * 5 + ["MERGEABLE"],
    )
    result = _run(
        _linked_worktree(tmp_path),
        stubs,
        "42",
        "issue-805-fix",
        extra_env={
            "GH_PR_MERGE_CONFLICT_SETTLE": "2",
            "GH_PR_MERGE_POLL_ATTEMPTS": "5",
        },
    )
    assert result.returncode == 0, result.stderr
    assert "merged" in result.stdout
    calls = _calls(stubs)
    poll_calls = [c for c in calls if c.startswith("gh pr view") and "mergeable" in c]
    assert len(poll_calls) == 6, calls  # 5 main-loop reads + 1 decisive settle-window read
    assert any(c.startswith("gh pr merge") for c in calls), calls


def test_conflicting_never_corroborated_fails_open(tmp_path: Path):
    # A single CONFLICTING sighting that is never corroborated - the decisive
    # settle-window read comes back UNKNOWN, not CONFLICTING - fails open and
    # still attempts the merge, same shape as the persistent-UNKNOWN case.
    stubs = _make_stubs(
        tmp_path,
        merge_exit=0,
        pr_state="MERGED",
        mergeable=["CONFLICTING", "UNKNOWN"],
    )
    result = _run(_linked_worktree(tmp_path), stubs, "42", "issue-805-fix")
    assert result.returncode == 0, result.stderr
    assert "merged" in result.stdout
    assert "did not corroborate" in result.stderr


def test_run_helper_rejects_stub_path_override_via_extra_env(tmp_path: Path):
    # GH_PR_MERGE_GH/GIT/CURL are invariants, never overridable defaults - the
    # #805 review flagged that moving extra_env to apply last (so a caller's
    # timing-knob override wins over this function's own defaults) would, if
    # left unguarded, also let a caller point a test at the REAL gh/git/curl
    # on the host. Guard it loudly rather than rely on nobody doing it.
    stubs = _make_stubs(tmp_path)
    cwd = _linked_worktree(tmp_path)  # never actually exec'd - the assert raises first
    for key in ("GH_PR_MERGE_GH", "GH_PR_MERGE_GIT", "GH_PR_MERGE_CURL"):
        with pytest.raises(AssertionError):
            _run(cwd, stubs, "42", "issue-805-fix", extra_env={key: "/usr/bin/env"})


# The exact stderr GitHub returns when a sibling PR merged in the poll->merge
# race window (issue #502).
BASE_MODIFIED = (
    "X Pull request #42 is not mergeable: "
    "Base branch was modified. Review and try the merge again."
)


def test_base_modified_retries_then_succeeds(tmp_path: Path):
    # Issue #502: the squash fails because the base moved under us; a refetch +
    # single retry succeeds (the live-observed shape). Must not report failure.
    stubs = _make_stubs(
        tmp_path,
        pr_state="MERGED",
        merge_outcomes=[(1, BASE_MODIFIED), (0, "")],
    )
    result = _run(_linked_worktree(tmp_path), stubs, "42", "issue-502-fix")
    assert result.returncode == 0, result.stderr
    assert "merged" in result.stdout
    calls = _calls(stubs)
    merge_calls = [c for c in calls if c.startswith("gh pr merge")]
    assert len(merge_calls) == 2, merge_calls
    # Refetched the base before re-attempting the squash.
    assert any(c == "git fetch origin" for c in calls), calls


def test_base_modified_bounded_retries_then_fails(tmp_path: Path):
    # A persistent base-modified error must stop after the BOUNDED retries
    # (1 initial + 2 by default), with the MERGED-state check reporting the
    # genuine failure - never an unbounded loop.
    stubs = _make_stubs(
        tmp_path,
        pr_state="OPEN",
        merge_outcomes=[(1, BASE_MODIFIED)],
    )
    result = _run(_linked_worktree(tmp_path), stubs, "42", "issue-502-fix")
    assert result.returncode == 1
    assert "did not merge" in result.stderr
    calls = _calls(stubs)
    merge_calls = [c for c in calls if c.startswith("gh pr merge")]
    assert len(merge_calls) == 3, merge_calls


def test_other_merge_failure_does_not_retry(tmp_path: Path):
    # Only the base-modified race is retried; any other merge failure keeps the
    # single-attempt behavior (the MERGED-state check remains the arbiter).
    stubs = _make_stubs(
        tmp_path,
        pr_state="OPEN",
        merge_outcomes=[(1, "GraphQL: Pull Request is not mergeable (mergePullRequest)")],
    )
    result = _run(_linked_worktree(tmp_path), stubs, "42", "issue-502-fix")
    assert result.returncode == 1
    calls = _calls(stubs)
    merge_calls = [c for c in calls if c.startswith("gh pr merge")]
    assert len(merge_calls) == 1, merge_calls


#: Every surface that documents the merge step, Claude sources and their
#: generated Codex mirrors alike (issue #1543): a mirror that kept the old
#: fallback would be the same silent close in a Codex lane.
MERGE_SURFACES = (
    ".claude/commands/flow/auto.md",
    ".claude/commands/flow/merge.md",
    "codex/skills/flow-auto/reference.md",
    "codex/skills/flow-merge/reference.md",
)

#: The MERGE_RC a surface sets when no copy of the helper resolves (#1543).
#: Distinct from every exit code the helper itself emits - see
#: test_missing_helper_refusal_code_is_not_a_helper_exit_code.
MISSING_HELPER_RC = 12

FALLBACK_MARKER = "<!-- merge-helper-resolution -->"


def _merge_block(rel: str) -> str:
    """The bash fence that follows the merge-helper resolution marker."""
    text = (ROOT / rel).read_text(encoding="utf-8")
    assert FALLBACK_MARKER in text, f"{rel} has no {FALLBACK_MARKER} merge block"
    after = text.split(FALLBACK_MARKER, 1)[1]
    match = re.search(r"```bash\n(.*?)\n\s*```", after, re.S)
    assert match, f"{rel}: no bash fence after {FALLBACK_MARKER}"
    return match.group(1)


def test_flow_commands_wire_the_helper():
    # Both merge surfaces, and both generated mirrors, must merge ONLY through
    # the helper. Before #1543 the missing-helper branch was a plain
    # `gh pr merge --squash`, which skips every close-keyword guard (#726,
    # #794) and every base, review and head guard with them: skillc#513 was
    # closed by a PR body that said "Refs, not Closes: #513".
    for rel in MERGE_SURFACES:
        text = (ROOT / rel).read_text(encoding="utf-8")
        assert "gh-pr-merge.sh" in text, f"{rel} must reference the merge helper"
        block = _merge_block(rel)
        raw = [ln for ln in block.splitlines()
               if re.match(r"\s*gh\s+pr\s+merge\b", ln)]
        assert raw == [], f"{rel}: the merge block still runs a raw merge: {raw}"
        assert re.search(r"/flow[:-]repair", block), f"{rel}: refusal must name /flow:repair"
        assert f"MERGE_RC={MISSING_HELPER_RC}" in block, (
            f"{rel}: a missing helper must set MERGE_RC={MISSING_HELPER_RC}"
        )
        assert "--match-head-commit" in text, f"{rel} must document the head pin"
        # The pin is the CALLER's literal - the same <pr-head-sha> the CI wait
        # was given - never a value the block assigns itself: a block that set
        # PIN_SHA="" would drop every pin while the forwarding test, which
        # substitutes this placeholder, still passed (counter-model review).
        pins = re.findall(r"^\s*PIN_SHA=(.*?)(?:\s+#.*)?$", block, re.M)
        assert pins == ["<pr-head-sha>"], f"{rel}: PIN_SHA must be the caller's literal: {pins}"
        if "flow-auto" in rel or "flow/auto" in rel:
            # #1848: /flow:auto relays the helper's own CLEAN STOP line (whose
            # remedy is asserted by the exit tests) instead of restating each
            # exit; it must still name the pin's stop marker and forbid an
            # override the stop names.
            assert "GH_PR_MERGE_HEAD_PIN:" in text, f"{rel} must name the head-pin stop marker"
            assert "A `CLEAN STOP:` line leaves the PR open and untouched." in text, rel
            assert "Never pass an override it names" in text, f"{rel} must forbid self-override"
        else:
            assert re.search(r"\b11\b.*CLEAN STOP|exit 11", text), f"{rel} must document exit 11"


#: Candidate helper locations the merge block probes that a test cannot
#: redirect: absolute paths outside the fixture. Every other candidate resolves
#: under the fixture's HOME or cwd.
UNCONTROLLED_HELPER_PATHS = (Path("/opt/claude-power-pack/scripts/gh-pr-merge.sh"),)


def _run_merge_block(tmp_path: Path, rel: str, pr_body: str, *,
                     helper_rc: int | None = None, pin: str = "",
                     skill_dir_set: bool = True, cwd_decoy: bool = False):
    """Execute a surface's REAL merge block.

    With ``helper_rc`` None no helper is installed anywhere: HOME is empty,
    CLAUDE_PLUGIN_ROOT is unset and the cwd is a scratch dir, so every
    resolution step misses. With an int, a stub helper exiting that code is
    planted at the block's STABLE path - `~/.claude/scripts/` in a Claude
    source, `$CPP_SKILL_DIR/scripts/` in a generated mirror (#1542) - and logs
    its argv. ``skill_dir_set`` False leaves CPP_SKILL_DIR unset in a mirror;
    ``cwd_decoy`` plants a logging DECOY `scripts/gh-pr-merge.sh` in the cwd,
    the target project's own file a cwd-relative path would have run. `gh` and `jq` are stubs on PATH;
    `gh` answers a PR whose body is ``pr_body`` and whose state stays OPEN, so
    the old fallback's MERGED check cannot pass either.
    """
    home = tmp_path / "home"
    home.mkdir()
    work = tmp_path / "work"
    work.mkdir()
    block = _merge_block(rel)
    helper_log = tmp_path / "helper-argv.log"
    if helper_rc is not None:
        if "~/.claude/scripts/gh-pr-merge.sh" in block:
            stable = home / ".claude" / "scripts"
        else:
            stable = tmp_path / "skill" / "scripts"
        stable.mkdir(parents=True)
        _write_stub(stable / "gh-pr-merge.sh",
                    f'printf "%s\\n" "$*" >> "{helper_log}"\nexit {helper_rc}\n')
    else:
        # The NEGATIVE condition this fixture constructs - no helper anywhere -
        # must hold before it is exercised: a real install at a path the
        # fixture cannot redirect would turn the refusal case into a run of
        # the real helper (counter-model review, #1543).
        live = [str(c) for c in UNCONTROLLED_HELPER_PATHS if os.access(c, os.X_OK)]
        assert live == [], f"precondition: a real helper is installed at {live}"
    bindir = tmp_path / "bin"
    bindir.mkdir()
    log = tmp_path / "gh-calls.log"
    (tmp_path / "body.txt").write_text(pr_body)
    _write_stub(
        bindir / "gh",
        f'echo "gh $*" >> "{log}"\n'
        'if [[ "$1 $2" == "pr view" && "$*" == *body* ]]; then cat "'
        + str(tmp_path / "body.txt") + '"; exit 0; fi\n'
        'if [[ "$1 $2" == "pr view" ]]; then echo OPEN; exit 0; fi\n'
        "exit 0\n",
    )
    _write_stub(bindir / "jq", "echo 42\n")
    block = (block.replace("PR_NUMBER=<literal>", "PR_NUMBER=42")
             .replace("BRANCH=<literal>", "BRANCH=issue-1543-fix")).replace("PIN_SHA=<pr-head-sha>", f'PIN_SHA="{pin}"')
    script = (
        'PR_JSON=\'{"number": 42}\'\n'
        "BRANCH=issue-1543-fix\n"
        + block
        + '\necho "MERGE_RC=${MERGE_RC:-$?}"\n'
    )
    env = {
        "HOME": str(home),
        "PATH": f"{bindir}:/usr/bin:/bin",
    }
    if skill_dir_set and "CPP_SKILL_DIR" in block:
        env["CPP_SKILL_DIR"] = str(tmp_path / "skill")
    decoy_log = tmp_path / "decoy.log"
    if cwd_decoy:
        (work / "scripts").mkdir()
        _write_stub(work / "scripts" / "gh-pr-merge.sh",
                    f'echo DECOY >> "{decoy_log}"\nexit 0\n')
    # PATH is REPLACED so the host's real gh cannot answer: assert the block's
    # `gh` is the logging stub, or a "zero merge calls" result proves nothing.
    assert shutil.which("gh", path=env["PATH"]) == str(bindir / "gh"), "fixture must resolve gh to the stub"
    result = subprocess.run(
        ["bash", "-c", script], cwd=work, env=env, text=True,
        stdout=subprocess.PIPE, stderr=subprocess.PIPE, check=False,
    )
    calls = log.read_text().splitlines() if log.exists() else []
    helper_calls = helper_log.read_text().splitlines() if helper_log.exists() else []
    if cwd_decoy:
        helper_calls.append(f"DECOY-RAN={decoy_log.exists()}")
    return result, calls, helper_calls


@pytest.mark.parametrize("rel", MERGE_SURFACES)
def test_missing_helper_refuses_skillc_515_body_before_any_squash(tmp_path: Path, rel: str):
    # The skillc#515 shape: GitHub read "Closes: #513" inside a disclaimer and
    # closed #513 two seconds after the squash (#1543). With no helper
    # resolvable the merge block must REFUSE - zero `gh pr merge` calls - and
    # say so with the distinct refusal code, never merge unguarded.
    body = "That is why this says Refs, not Closes: #513 stays open."
    result, calls, _ = _run_merge_block(tmp_path, rel, body)
    merges = [c for c in calls if c.startswith("gh pr merge")]
    assert merges == [], f"{rel}: merged with no helper: {merges}\n{result.stderr}"
    assert f"MERGE_RC={MISSING_HELPER_RC}" in result.stdout, result.stdout + result.stderr
    assert re.search(r"/flow[:-]repair", result.stderr), result.stderr


@pytest.mark.parametrize("rel", MERGE_SURFACES)
def test_merge_block_runs_the_resolved_helper_with_the_pin(tmp_path: Path, rel: str):
    # The positive control for the refusal above: the SAME block, with a helper
    # at its stable path, invokes that helper - and forwards the pinned sha the
    # CI wait verified, so resolving through this block never drops the pin
    # (counter-model review, #1543). The stub exits 5, so MERGE_RC must carry
    # the helper's own verdict, never the refusal code.
    pin = "0123456789abcdef0123456789abcdef01234567"
    result, calls, helper_calls = _run_merge_block(
        tmp_path, rel, "Closes #513", helper_rc=5, pin=pin)
    assert helper_calls == [f"--match-head-commit {pin} 42 issue-1543-fix"], (
        helper_calls, result.stderr)
    assert "MERGE_RC=5" in result.stdout, result.stdout + result.stderr
    assert [c for c in calls if c.startswith("gh pr merge")] == []


@pytest.mark.parametrize("rel", MERGE_SURFACES)
def test_merge_block_unpinned_passes_no_pin_flag(tmp_path: Path, rel: str):
    result, _, helper_calls = _run_merge_block(tmp_path, rel, "Closes #513", helper_rc=0)
    assert helper_calls == ["42 issue-1543-fix"], (helper_calls, result.stderr)
    assert "MERGE_RC=0" in result.stdout


MIRROR_SURFACES = tuple(s for s in MERGE_SURFACES if s.startswith("codex/skills/"))


@pytest.mark.parametrize("rel", MIRROR_SURFACES)
def test_mirror_merge_block_never_runs_the_targets_own_helper(tmp_path: Path, rel: str):
    # #1542: before it, a mirror resolved the helper as cwd-relative
    # `scripts/gh-pr-merge.sh`, so a target project shipping its own file of
    # that name had IT run as the merge helper. With CPP_SKILL_DIR unset the
    # skill-anchored path is ENOTDIR, the chain falls through, and the block
    # refuses (MERGE_RC 12) - the decoy never runs.
    result, calls, helper_calls = _run_merge_block(
        tmp_path, rel, "Closes #513", skill_dir_set=False, cwd_decoy=True)
    assert helper_calls == ["DECOY-RAN=False"], (helper_calls, result.stderr)
    assert f"MERGE_RC={MISSING_HELPER_RC}" in result.stdout, result.stdout + result.stderr
    assert [c for c in calls if c.startswith("gh pr merge")] == []


def test_missing_helper_refusal_code_is_not_a_helper_exit_code():
    # The refusal must never read as one of the helper's own verdicts - above
    # all not as exit 3, the review HANDOFF (orchestrator condition, #1543).
    text = SCRIPT.read_text(encoding="utf-8")
    helper_codes = {int(c) for c in re.findall(r"\bexit (\d+)\b", text)}
    assert 3 in helper_codes and 11 in helper_codes, helper_codes  # the scan reads real codes
    assert MISSING_HELPER_RC not in helper_codes, helper_codes
    assert MISSING_HELPER_RC != 127


def test_skillc_515_body_through_the_helper_is_a_clean_stop(tmp_path: Path):
    # The other half of #1543's evidence: the helper itself refuses that body.
    stubs = _make_stubs(
        tmp_path,
        pr_state="OPEN",
        pr_title="feat: calibration preflight (Refs #513)",
        pr_body="That is why this says Refs, not Closes: #513 stays open.",
    )
    result = _run(_linked_worktree(tmp_path), stubs, "42", "issue-1543-fix")
    assert result.returncode == 5, result.stderr
    # #1848: flow/auto.md relays this line instead of restating the exit; the
    # remedy must be in the helper's own output.
    assert "Reword without the literal trigger pattern" in result.stderr
    assert [c for c in _calls(stubs) if c.startswith("gh pr merge")] == []


PINNED = "a1b2c3d4e5f60718293a4b5c6d7e8f9012345678"  # the stub's default PR head


def test_match_head_commit_is_passed_to_the_squash(tmp_path: Path):
    stubs = _make_stubs(tmp_path, merge_exit=0, pr_state="MERGED")
    result = _run(_linked_worktree(tmp_path), stubs,
                  "--match-head-commit", PINNED, "42", "issue-1543-fix")
    assert result.returncode == 0, result.stderr
    merges = [c for c in _calls(stubs) if c.startswith("gh pr merge")]
    assert len(merges) == 1, merges
    assert f"--match-head-commit {PINNED}" in merges[0]
    assert "GH_PR_MERGE_HEAD_PIN: 0" in result.stdout


def test_match_head_commit_equals_form_and_admin_retry_carry_the_pin(tmp_path: Path):
    # Every `gh pr merge` the helper makes carries the pin - including the
    # #517 admin retry, which goes through the same BASE_FLAGS.
    stubs = _make_stubs(
        tmp_path,
        pr_state="OPEN",
        viewer_permission="ADMIN",
        merge_outcomes=[(1, "failed: protected branch rule"), (0, "")],
    )
    result = _run(_linked_worktree(tmp_path), stubs, "--allow-admin-retry",
                  f"--match-head-commit={PINNED}", "42", "issue-1543-fix")
    merges = [c for c in _calls(stubs) if c.startswith("gh pr merge")]
    assert len(merges) == 2, (merges, result.stderr)
    assert "--admin" in merges[1]
    assert all(f"--match-head-commit {PINNED}" in m for m in merges), merges


def test_head_moved_after_ci_refuses_the_squash(tmp_path: Path):
    # The #1543 comment's red: the PR head is no longer the commit CI verified.
    # Before the pin existed this merged; now it is CLEAN STOP exit 11, with no
    # squash attempted.
    stubs = _make_stubs(tmp_path, merge_exit=0, pr_state="MERGED")
    verified = "0123456789abcdef0123456789abcdef01234567"
    result = _run(_linked_worktree(tmp_path), stubs,
                  "--match-head-commit", verified, "42", "issue-1543-fix")
    assert result.returncode == 11, result.stderr
    assert "CLEAN STOP" in result.stderr
    assert f"GH_PR_MERGE_HEAD_PIN: {verified} -> {PINNED}" in result.stdout
    # #1848: flow/auto.md relays this line instead of restating the exit; the
    # remedy must be in the helper's own output.
    assert "Re-verify the current head (CI, review)" in result.stderr
    assert [c for c in _calls(stubs) if c.startswith("gh pr merge")] == []


def test_server_side_head_rejection_is_never_retried_or_escalated(tmp_path: Path):
    # The head moved in the last instant, after the helper's own re-read:
    # GitHub refuses the pinned squash. One attempt, no #502 retry, and no
    # #517 --admin retry even for an admin who allowed one.
    stubs = _make_stubs(
        tmp_path,
        pr_state="OPEN",
        viewer_permission="ADMIN",
        merge_outcomes=[(1, "GraphQL: Head branch was modified. Review and try the merge again. (mergePullRequest)")],
    )
    result = _run(_linked_worktree(tmp_path), stubs, "--allow-admin-retry",
                  "--match-head-commit", PINNED, "42", "issue-1543-fix")
    merges = [c for c in _calls(stubs) if c.startswith("gh pr merge")]
    assert len(merges) == 1, merges
    assert "--admin" not in merges[0]
    assert result.returncode == 11, result.stderr


def test_head_rejection_on_the_admin_retry_is_exit_11(tmp_path: Path):
    # The first squash hits an administrative protection rule, the allowed
    # admin retry then meets a moved head. That must still end as the exit-11
    # clean stop, not a generic exit 1 (counter-model review, #1543).
    stubs = _make_stubs(
        tmp_path,
        pr_state="OPEN",
        viewer_permission="ADMIN",
        merge_outcomes=[
            (1, "failed: protected branch rule"),
            (1, "GraphQL: Head branch was modified. Review and try the merge again. (mergePullRequest)"),
        ],
    )
    result = _run(_linked_worktree(tmp_path), stubs, "--allow-admin-retry",
                  "--match-head-commit", PINNED, "42", "issue-1543-fix")
    merges = [c for c in _calls(stubs) if c.startswith("gh pr merge")]
    assert len(merges) == 2 and "--admin" in merges[1], merges
    assert result.returncode == 11, result.stderr
    assert "GH_PR_MERGE_HEAD_PIN: server-rejected" in result.stdout


def test_head_matching_at_the_wait_but_moved_before_the_squash_refuses(tmp_path: Path):
    # The pre-squash read is a SECOND, independent check: the head is the
    # pinned sha when the check wait starts and has moved by the squash.
    moved = "fedcba9876543210fedcba9876543210fedcba98"
    # Three reads before the move: the #1262 local-divergence check reads the
    # head first, then the pre-wait pin check. If that count ever changes,
    # the marker assertion below fails loudly - it cannot pass by accident.
    stubs = _make_stubs(tmp_path, merge_exit=0, pr_state="MERGED",
                        pr_head_oid_seq=[PINNED, PINNED, moved])
    result = _run(_linked_worktree(tmp_path), stubs,
                  "--match-head-commit", PINNED, "42", "issue-1543-fix")
    pins = [ln for ln in result.stdout.splitlines() if ln.startswith("GH_PR_MERGE_HEAD_PIN:")]
    assert pins == ["GH_PR_MERGE_HEAD_PIN: 0", f"GH_PR_MERGE_HEAD_PIN: {PINNED} -> {moved}"], (
        pins, result.stderr)
    assert result.returncode == 11, result.stderr
    assert [c for c in _calls(stubs) if c.startswith("gh pr merge")] == []


def test_unreadable_head_is_skipped_never_matched(tmp_path: Path):
    # An unreadable head fails open to the server-side pin, and says so: the
    # marker is `skipped`, never `0`, and the flag still reaches the squash.
    stubs = _make_stubs(tmp_path, merge_exit=0, pr_state="MERGED", pr_head_oid="")
    result = _run(_linked_worktree(tmp_path), stubs,
                  "--match-head-commit", PINNED, "42", "issue-1543-fix")
    assert "GH_PR_MERGE_HEAD_PIN: 0" not in result.stdout
    assert "GH_PR_MERGE_HEAD_PIN: skipped" in result.stdout
    merges = [c for c in _calls(stubs) if c.startswith("gh pr merge")]
    assert len(merges) == 1 and f"--match-head-commit {PINNED}" in merges[0], merges


@pytest.mark.parametrize("bad", ["", "abc123", "Z" * 40, PINNED + "0"])
def test_match_head_commit_rejects_a_malformed_sha(tmp_path: Path, bad: str):
    stubs = _make_stubs(tmp_path, merge_exit=0, pr_state="MERGED")
    result = _run(_linked_worktree(tmp_path), stubs,
                  f"--match-head-commit={bad}", "42", "issue-1543-fix")
    assert result.returncode == 2, result.stderr
    assert [c for c in _calls(stubs) if c.startswith("gh pr merge")] == []


# The stderr GitHub returns when branch protection blocks a merge (issue #517):
# the sole-owner case is a required review that cannot be satisfied.
PROTECTION_BLOCKED = (
    "failed to merge pull request: GraphQL: At least 1 approving review is "
    "required by reviewers with write access. (mergePullRequest)"
)


def test_admin_flag_passthrough_primary_repo(tmp_path: Path):
    # Issue #517: --admin opt-in forces the override from the first attempt; the
    # primary repo still keeps --delete-branch. One merge call, no auto-retry.
    stubs = _make_stubs(tmp_path, merge_exit=0, pr_state="MERGED")
    result = _run(_primary_repo(tmp_path), stubs, "--admin", "42", "issue-517-fix")
    assert result.returncode == 0, result.stderr
    merge_calls = [c for c in _calls(stubs) if c.startswith("gh pr merge")]
    assert len(merge_calls) == 1, merge_calls
    assert "--admin" in merge_calls[0]
    assert "--delete-branch" in merge_calls[0]


def test_admin_flag_passthrough_linked_worktree(tmp_path: Path):
    # --admin in a linked worktree carries --admin but NOT --delete-branch (the
    # #461 guard still applies); the remote branch is deleted by us.
    stubs = _make_stubs(
        tmp_path, merge_exit=0, pr_state="MERGED", remote_branch_after_merge="present"
    )
    result = _run(_linked_worktree(tmp_path), stubs, "--admin", "42", "issue-517-fix")
    assert result.returncode == 0, result.stderr
    calls = _calls(stubs)
    merge_calls = [c for c in calls if c.startswith("gh pr merge")]
    assert len(merge_calls) == 1, merge_calls
    assert "--admin" in merge_calls[0]
    assert "--delete-branch" not in merge_calls[0]
    assert any(c == "git push origin --delete issue-517-fix" for c in calls), calls


def test_review_block_at_squash_clean_stops_never_admin(tmp_path: Path):
    # Issue #579 (rewrite of the old #517 pin, whose stub message IS the
    # review-required message): a review-blocked squash is a CLEAN STOP (exit 3),
    # never an automatic --admin bypass - even for a repo admin. Exactly one
    # merge attempt, zero --admin retries.
    stubs = _make_stubs(
        tmp_path,
        pr_state="OPEN",
        viewer_permission="ADMIN",
        merge_outcomes=[(1, PROTECTION_BLOCKED)],
    )
    result = _run(_linked_worktree(tmp_path), stubs, "42", "issue-579-fix")
    assert result.returncode == 3, result.stderr
    assert "CLEAN STOP" in result.stderr
    assert "/flow:merge" in result.stderr
    # #1848: flow/auto.md relays this line instead of restating the exit; the
    # remedy must be in the helper's own output.
    assert "Next: approve or merge the PR on GitHub" in result.stderr
    merge_calls = [c for c in _calls(stubs) if c.startswith("gh pr merge")]
    assert len(merge_calls) == 1, merge_calls
    assert not any("--admin" in c for c in merge_calls)


def test_review_block_non_admin_same_clean_stop(tmp_path: Path):
    # The clean stop does not depend on actor permission: a non-admin hits the
    # identical handoff (previously this was a bare exit-1 "failure").
    stubs = _make_stubs(
        tmp_path,
        pr_state="OPEN",
        viewer_permission="WRITE",
        merge_outcomes=[(1, PROTECTION_BLOCKED)],
    )
    result = _run(_linked_worktree(tmp_path), stubs, "42", "issue-579-fix")
    assert result.returncode == 3
    assert "CLEAN STOP" in result.stderr
    merge_calls = [c for c in _calls(stubs) if c.startswith("gh pr merge")]
    assert len(merge_calls) == 1, merge_calls
    assert not any("--admin" in c for c in merge_calls)


ADMIN_PROTECTION_BLOCKED = (
    "failed to merge pull request: GraphQL: You're not authorized to push to "
    "this branch. (mergePullRequest)"
)


def test_administrative_block_retries_with_admin_when_opted_in(tmp_path: Path):
    # The #517 residual survives #579's narrowing: an ADMINISTRATIVE protection
    # block (no review, no required check being bypassed) still gets the single
    # admin-gated --admin retry when explicitly opted in (#1489).
    stubs = _make_stubs(
        tmp_path,
        pr_state="MERGED",
        viewer_permission="ADMIN",
        merge_outcomes=[(1, ADMIN_PROTECTION_BLOCKED), (0, "")],
    )
    result = _run(_linked_worktree(tmp_path), stubs, "--allow-admin-retry", "42", "issue-517-fix")
    assert result.returncode == 0, result.stderr
    assert "merged" in result.stdout
    merge_calls = [c for c in _calls(stubs) if c.startswith("gh pr merge")]
    assert len(merge_calls) == 2, merge_calls
    assert "--admin" not in merge_calls[0], "first attempt must not force --admin"
    assert "--admin" in merge_calls[1], "administrative-block retry must add --admin"


def test_administrative_block_without_opt_in_does_not_retry(tmp_path: Path):
    # Issue #1489: administrative protection never grants implicit admin opt-in.
    stubs = _make_stubs(
        tmp_path,
        pr_state="OPEN",
        viewer_permission="ADMIN",
        merge_outcomes=[(1, ADMIN_PROTECTION_BLOCKED)],
    )
    result = _run(_linked_worktree(tmp_path), stubs, "42", "issue-517-fix")
    assert result.returncode != 0
    assert "did not merge" in result.stderr
    assert "merged" not in result.stdout
    calls = _calls(stubs)
    merge_calls = [c for c in calls if c.startswith("gh pr merge")]
    assert len(merge_calls) == 1, merge_calls
    assert all("--admin" not in c for c in calls), calls


def test_administrative_block_non_admin_does_not_retry(tmp_path: Path):
    # A non-admin actor cannot use --admin, so the administrative block is left
    # to the MERGED-state check (genuine failure). No --admin retry is attempted.
    stubs = _make_stubs(
        tmp_path,
        pr_state="OPEN",
        viewer_permission="WRITE",
        merge_outcomes=[(1, ADMIN_PROTECTION_BLOCKED)],
    )
    result = _run(_linked_worktree(tmp_path), stubs, "42", "issue-517-fix")
    assert result.returncode == 1
    assert "did not merge" in result.stderr
    merge_calls = [c for c in _calls(stubs) if c.startswith("gh pr merge")]
    assert len(merge_calls) == 1, merge_calls
    assert not any("--admin" in c for c in merge_calls)


def test_review_required_pre_gate_stops_before_any_merge(tmp_path: Path):
    # Issue #579, the primary path: reviewDecision REVIEW_REQUIRED is detected
    # BEFORE the squash - clean stop, ZERO merge attempts, actionable handoff.
    stubs = _make_stubs(
        tmp_path,
        pr_state="OPEN",
        review_decision="REVIEW_REQUIRED",
    )
    result = _run(_linked_worktree(tmp_path), stubs, "42", "issue-579-fix")
    assert result.returncode == 3
    assert "CLEAN STOP" in result.stderr
    assert "REVIEW_REQUIRED" in result.stderr
    assert "/flow:merge" in result.stderr
    merge_calls = [c for c in _calls(stubs) if c.startswith("gh pr merge")]
    assert merge_calls == [], "the review gate must stop before any merge attempt"


def test_changes_requested_pre_gate_stops(tmp_path: Path):
    # CHANGES_REQUESTED is the same handoff family as REVIEW_REQUIRED.
    stubs = _make_stubs(
        tmp_path,
        pr_state="OPEN",
        review_decision="CHANGES_REQUESTED",
    )
    result = _run(_linked_worktree(tmp_path), stubs, "42", "issue-579-fix")
    assert result.returncode == 3
    assert "CHANGES_REQUESTED" in result.stderr
    assert not [c for c in _calls(stubs) if c.startswith("gh pr merge")]


def test_admin_flag_skips_review_gate(tmp_path: Path):
    # An explicit, human-typed --admin is the conscious override (issue #579):
    # it skips the review gate and the merge proceeds.
    stubs = _make_stubs(
        tmp_path,
        pr_state="MERGED",
        review_decision="REVIEW_REQUIRED",
    )
    result = _run(_linked_worktree(tmp_path), stubs, "--admin", "42", "issue-579-fix")
    assert result.returncode == 0, result.stderr
    assert "merged" in result.stdout
    merge_calls = [c for c in _calls(stubs) if c.startswith("gh pr merge")]
    assert merge_calls, "explicit --admin must proceed to the merge"
    assert "--admin" in merge_calls[0]


def test_empty_review_decision_fails_open_and_merges(tmp_path: Path):
    # A repo without review protection returns an empty reviewDecision - the
    # gate fails open and the merge proceeds (GitHub enforces server-side).
    stubs = _make_stubs(
        tmp_path,
        pr_state="MERGED",
        review_decision="",
    )
    result = _run(_linked_worktree(tmp_path), stubs, "42", "issue-579-fix")
    assert result.returncode == 0, result.stderr
    assert [c for c in _calls(stubs) if c.startswith("gh pr merge")]


def test_non_protection_failure_no_admin_retry(tmp_path: Path):
    # Only a branch-protection block triggers the --admin override. A different
    # merge failure must not, even when the actor is a repo admin.
    stubs = _make_stubs(
        tmp_path,
        pr_state="OPEN",
        viewer_permission="ADMIN",
        merge_outcomes=[(1, "GraphQL: Pull Request is not mergeable (mergePullRequest)")],
    )
    result = _run(_linked_worktree(tmp_path), stubs, "42", "issue-517-fix")
    assert result.returncode == 1
    merge_calls = [c for c in _calls(stubs) if c.startswith("gh pr merge")]
    assert len(merge_calls) == 1, merge_calls
    assert not any("--admin" in c for c in merge_calls)


# --- Required status checks are waited for, never overridden (issue #577) -----

WOODPECKER = "ci/woodpecker/pr/woodpecker"

# The stderr GitHub returns when the block is a required STATUS CHECK rather than
# a review - the family that must NOT trigger the #517 --admin auto-retry.
CHECK_BLOCKED = (
    "failed to merge pull request: GraphQL: Required status check "
    '"ci/woodpecker/pr/woodpecker" is expected. (mergePullRequest)'
)


def test_no_required_contexts_skips_the_wait(tmp_path: Path):
    # An unprotected base branch (or one with no required checks) must behave
    # exactly as before #577: no rollup polling, straight to the squash.
    stubs = _make_stubs(tmp_path, merge_exit=0, pr_state="MERGED", required_contexts=[])
    result = _run(_linked_worktree(tmp_path), stubs, "42", "issue-577-fix")
    assert result.returncode == 0, result.stderr
    assert not any("statusCheckRollup" in c for c in _calls(stubs)), "must not poll checks"


def test_waits_for_pending_required_check_then_merges(tmp_path: Path):
    # The core #577 case: the squash is attempted the instant after a push, so the
    # required check is still PENDING. Wait for it, then merge - do not --admin
    # past it.
    stubs = _make_stubs(
        tmp_path,
        merge_exit=0,
        pr_state="MERGED",
        required_contexts=[WOODPECKER],
        check_rollup=[
            [(WOODPECKER, "PENDING")],
            [(WOODPECKER, "PENDING")],
            [(WOODPECKER, "SUCCESS")],
        ],
    )
    result = _run(_linked_worktree(tmp_path), stubs, "42", "issue-577-fix")
    assert result.returncode == 0, result.stderr
    assert "waiting for required status check" in result.stderr
    merge_calls = [c for c in _calls(stubs) if c.startswith("gh pr merge")]
    assert len(merge_calls) == 1, merge_calls
    assert "--admin" not in merge_calls[0]


def test_red_required_check_stops_without_merging(tmp_path: Path):
    # A genuinely failing required check is a hard stop: never attempt the merge,
    # never reach for --admin.
    stubs = _make_stubs(
        tmp_path,
        pr_state="OPEN",
        viewer_permission="ADMIN",
        required_contexts=[WOODPECKER],
        check_rollup=[[(WOODPECKER, "FAILURE")]],
    )
    result = _run(_linked_worktree(tmp_path), stubs, "42", "issue-577-fix")
    assert result.returncode == 1
    assert "RED" in result.stderr
    assert not any(c.startswith("gh pr merge") for c in _calls(stubs)), "must not merge"


def test_required_check_that_never_reports_times_out_without_merging(tmp_path: Path):
    # A required context missing from the rollup entirely (skipped pipeline,
    # renamed context) must time out into a stop that names the break-glass -
    # not into a silent --admin merge.
    stubs = _make_stubs(
        tmp_path,
        pr_state="OPEN",
        viewer_permission="ADMIN",
        required_contexts=[WOODPECKER],
        check_rollup=[[]],
    )
    result = _run(_linked_worktree(tmp_path), stubs, "42", "issue-577-fix")
    # #1300 (ruling R1): an expired wait is its own verdict, exit 10 - it was 1,
    # the same code as a red check. A context absent from the rollup is named as
    # one that never posted a status.
    assert result.returncode == 10
    assert "never posted a status" in result.stderr
    assert "--admin" in result.stderr, "the stop must name the documented break-glass"
    # #1848: flow/auto.md relays this line instead of restating the exit; the
    # remedy must be in the helper's own output.
    assert "Do NOT re-gate or re-sync for this" in result.stderr
    assert not any(c.startswith("gh pr merge") for c in _calls(stubs)), "must not merge"


def test_explicit_admin_skips_the_check_wait(tmp_path: Path):
    # An explicit --admin is a conscious owner override, so it bypasses the wait -
    # otherwise the break-glass would be blocked by the very check it overrides.
    stubs = _make_stubs(
        tmp_path,
        merge_exit=0,
        pr_state="MERGED",
        required_contexts=[WOODPECKER],
        check_rollup=[[(WOODPECKER, "FAILURE")]],
    )
    result = _run(_linked_worktree(tmp_path), stubs, "--admin", "42", "issue-577-fix")
    assert result.returncode == 0, result.stderr
    assert not any("statusCheckRollup" in c for c in _calls(stubs))


# --- Base movement across the required-check wait (issue #767) -------------

BASE_TIP_OLD = "1111111111111111111111111111111111111111"
BASE_TIP_NEW = "2222222222222222222222222222222222222222"


def test_unchanged_base_across_check_wait_merges(tmp_path: Path):
    stubs = _make_stubs(
        tmp_path,
        merge_exit=0,
        pr_state="MERGED",
        required_contexts=[WOODPECKER],
        check_rollup=[[(WOODPECKER, "PENDING")], [(WOODPECKER, "SUCCESS")]],
        base_tips=[BASE_TIP_OLD, BASE_TIP_OLD],
        # The branch contains the base it was cut from - the normal state, and
        # now asserted rather than implied, because the #810 invocation-time
        # check reads it (previously nothing did).
        ancestors_in_head=[BASE_TIP_OLD],
    )
    result = _run(_linked_worktree(tmp_path), stubs, "42", "issue-767-fix")
    assert result.returncode == 0, result.stderr
    assert "GH_PR_MERGE_BASE_STALE: 0" in result.stdout
    assert "GH_PR_MERGE_BASE_MOVED: 0" in result.stdout
    calls = _calls(stubs)
    assert any(c.startswith("gh pr merge") for c in calls), calls
    assert len([c for c in calls if "baseRefName" in c]) == 1, calls
    # Three reads since #1300: invocation, after the wait, and immediately before
    # the squash - the last one closes the window the pre-squash reads left open.
    assert len(
        [c for c in calls if "rev-parse refs/remotes/origin/main" in c]
    ) == 3, calls


def test_base_move_during_check_wait_clean_stops_before_merge(tmp_path: Path):
    stubs = _make_stubs(
        tmp_path,
        pr_state="OPEN",
        required_contexts=[WOODPECKER],
        check_rollup=[[(WOODPECKER, "PENDING")], [(WOODPECKER, "SUCCESS")]],
        base_tips=[BASE_TIP_OLD, BASE_TIP_NEW],
        # Current at invocation, stale only afterwards - which is the whole
        # point of this test, and is exactly the state one boolean could not
        # express: it contains OLD and not NEW.
        ancestors_in_head=[BASE_TIP_OLD],
    )
    result = _run(_linked_worktree(tmp_path), stubs, "42", "issue-767-fix")
    assert result.returncode == 6, result.stderr
    assert "GH_PR_MERGE_BASE_STALE: 0" in result.stdout, (
        "the branch was current when invoked; this must be the post-wait guard "
        "firing, not the #810 invocation-time one"
    )
    assert f"GH_PR_MERGE_BASE_MOVED: {BASE_TIP_OLD} -> {BASE_TIP_NEW}" in result.stdout
    assert "CLEAN STOP" in result.stderr
    # #1848: flow/auto.md relays this line instead of restating the exit; the
    # remedy must be in the helper's own output.
    assert "Re-run the quality gate, push, and re-run the merge." in result.stderr
    assert "Resume /flow:auto Step 6 from its sync sub-step" in result.stderr
    assert "git fetch origin main" in result.stderr
    assert "git merge origin/main" in result.stderr
    assert "--allow-base-move" in result.stderr
    calls = _calls(stubs)
    assert not any(c.startswith("gh pr merge") for c in calls), "PR must be untouched"
    assert not any("reviewDecision" in c or "--json title" in c for c in calls), calls
    assert not any("HEAD^{tree}" in c for c in calls), calls


def test_moved_base_already_in_head_merges(tmp_path: Path):
    stubs = _make_stubs(
        tmp_path,
        merge_exit=0,
        pr_state="MERGED",
        required_contexts=[WOODPECKER],
        check_rollup=[[(WOODPECKER, "PENDING")], [(WOODPECKER, "SUCCESS")]],
        base_tips=[BASE_TIP_OLD, BASE_TIP_NEW],
        pr_up_to_date=True,
    )
    result = _run(_linked_worktree(tmp_path), stubs, "42", "issue-767-fix")
    assert result.returncode == 0, result.stderr
    assert "GH_PR_MERGE_BASE_MOVED: 0" in result.stdout
    assert any(c.startswith("gh pr merge") for c in _calls(stubs))


def test_unreadable_base_tip_fails_open_and_merges(tmp_path: Path):
    stubs = _make_stubs(
        tmp_path,
        merge_exit=0,
        pr_state="MERGED",
        required_contexts=[WOODPECKER],
        check_rollup=[[(WOODPECKER, "SUCCESS")]],
    )
    result = _run(_linked_worktree(tmp_path), stubs, "42", "issue-767-fix")
    assert result.returncode == 0, result.stderr
    assert "GH_PR_MERGE_BASE_MOVED: skipped" in result.stdout
    assert any(c.startswith("gh pr merge") for c in _calls(stubs))


def test_allow_base_move_flag_proceeds_after_detected_move(tmp_path: Path):
    stubs = _make_stubs(
        tmp_path,
        merge_exit=0,
        pr_state="MERGED",
        required_contexts=[WOODPECKER],
        check_rollup=[[(WOODPECKER, "PENDING")], [(WOODPECKER, "SUCCESS")]],
        base_tips=[BASE_TIP_OLD, BASE_TIP_NEW],
    )
    result = _run(
        _linked_worktree(tmp_path),
        stubs,
        "--allow-base-move",
        "42",
        "issue-767-fix",
    )
    assert result.returncode == 0, result.stderr
    assert f"GH_PR_MERGE_BASE_MOVED: {BASE_TIP_OLD} -> {BASE_TIP_NEW}" in result.stdout
    assert "override consumed: --allow-base-move" in result.stderr
    assert any(c.startswith("gh pr merge") for c in _calls(stubs))


def test_admin_skips_base_move_guard_with_check_wait(tmp_path: Path):
    stubs = _make_stubs(
        tmp_path,
        merge_exit=0,
        pr_state="MERGED",
        required_contexts=[WOODPECKER],
        check_rollup=[[(WOODPECKER, "FAILURE")]],
        base_tips=[BASE_TIP_OLD, BASE_TIP_NEW],
    )
    result = _run(
        _linked_worktree(tmp_path), stubs, "--admin", "42", "issue-767-fix"
    )
    assert result.returncode == 0, result.stderr
    assert "GH_PR_MERGE_BASE_MOVED:" not in result.stdout
    calls = _calls(stubs)
    assert not any("rev-parse refs/remotes/origin/main" in c for c in calls), calls
    assert any(c.startswith("gh pr merge") for c in calls)


def test_required_check_block_does_not_trigger_admin_retry(tmp_path: Path):
    # The #577 narrowing of the #517 auto-retry: when the squash is rejected by a
    # required STATUS CHECK, an admin actor must NOT be auto-escalated to --admin -
    # that would defeat the required check on every run. (A review block still is;
    # see test_protection_block_admin_retries_with_admin above.)
    stubs = _make_stubs(
        tmp_path,
        pr_state="OPEN",
        viewer_permission="ADMIN",
        required_contexts=[WOODPECKER],
        check_rollup=[[(WOODPECKER, "SUCCESS")]],
        merge_outcomes=[(1, CHECK_BLOCKED)],
    )
    result = _run(_linked_worktree(tmp_path), stubs, "42", "issue-577-fix")
    assert result.returncode == 1
    merge_calls = [c for c in _calls(stubs) if c.startswith("gh pr merge")]
    assert len(merge_calls) == 1, merge_calls
    assert not any("--admin" in c for c in merge_calls)
    assert "NOT retrying" in result.stderr


def test_check_run_conclusion_shape_is_understood(tmp_path: Path):
    # The rollup mixes commit STATUSes (context/state) with CHECK RUNs
    # (name/conclusion). A green check run must satisfy the required context, or
    # a GitHub-Actions-style required check would wait forever.
    stubs = _make_stubs(
        tmp_path,
        merge_exit=0,
        pr_state="MERGED",
        required_contexts=["build"],
        check_rollup=[[("build", "SUCCESS")]],
    )
    result = _run(_linked_worktree(tmp_path), stubs, "42", "issue-577-fix")
    assert result.returncode == 0, result.stderr


def test_neutral_and_skipped_states_count_as_green(tmp_path: Path):
    # GitHub treats NEUTRAL/SKIPPED as satisfying a required check; mirroring that
    # keeps a conditionally-skipped pipeline from deadlocking every PR.
    stubs = _make_stubs(
        tmp_path,
        merge_exit=0,
        pr_state="MERGED",
        required_contexts=[WOODPECKER],
        check_rollup=[[(WOODPECKER, "SKIPPED")]],
    )
    result = _run(_linked_worktree(tmp_path), stubs, "42", "issue-577-fix")
    assert result.returncode == 0, result.stderr


# --- Contexts that cannot be enumerated never become a hard stop (issue #610) --
#
# The #577 resolver read ONE endpoint (classic branch protection) and discarded
# its exit code. `gh api` prints an error body on STDOUT with --jq unapplied, so a
# 404 became a "required context" named after the JSON itself - unreportable by
# construction - and the wait timed out into a refusal. It fired two ways: on a
# repo with no protection at all, and on one guarded by a RULESET, which the
# legacy endpoint cannot see. 25 flow:auto runs, ~4h of wall-clock, every one
# ending in a manual `gh pr merge --squash`.


def test_unprotected_base_skips_the_wait_entirely(tmp_path: Path):
    # No protection of EITHER kind: classic 404s, the rulesets endpoint answers
    # with an empty list. That is a definitive "nothing is required", so the wait
    # must be skipped outright - not merely survived. Zero rollup polls.
    stubs = _make_stubs(
        tmp_path,
        merge_exit=0,
        pr_state="MERGED",
        protection_ok=False,
        ruleset_contexts=[],
    )
    result = _run(_linked_worktree(tmp_path), stubs, "42", "issue-610-fix")
    assert result.returncode == 0, result.stderr
    assert not any("statusCheckRollup" in c for c in _calls(stubs)), "must not poll checks"
    assert "never reported" not in result.stderr


def test_error_body_is_never_treated_as_a_required_context(tmp_path: Path):
    # The regression itself: with BOTH endpoints erroring, the 404 payload must
    # not surface as a context to wait for. Pre-#610 this produced
    #   waiting for required status check(s): {"message":"Branch not protected"...}
    # followed by a timeout refusal.
    stubs = _make_stubs(
        tmp_path,
        merge_exit=0,
        pr_state="MERGED",
        protection_ok=False,
        ruleset_ok=False,
        check_rollup=[[]],
    )
    result = _run(_linked_worktree(tmp_path), stubs, "42", "issue-610-fix")
    assert result.returncode == 0, result.stderr
    assert "Branch not protected" not in result.stderr, "an error body is not a context"
    assert "never reported" not in result.stderr


def test_ruleset_required_context_is_resolved_and_waited_for(tmp_path: Path):
    # The now-dominant shape: classic protection 404s because the branch is
    # guarded by a RULESET. The context must still be found - and waited on - via
    # the rulesets endpoint, or the posture would be silently skipped.
    stubs = _make_stubs(
        tmp_path,
        merge_exit=0,
        pr_state="MERGED",
        protection_ok=False,
        ruleset_contexts=[WOODPECKER],
        check_rollup=[[(WOODPECKER, "PENDING")], [(WOODPECKER, "SUCCESS")]],
    )
    result = _run(_linked_worktree(tmp_path), stubs, "42", "issue-610-fix")
    assert result.returncode == 0, result.stderr
    assert "waiting for required status check" in result.stderr
    assert WOODPECKER in result.stderr
    assert any("/rules/branches/" in c for c in _calls(stubs)), "must consult the rulesets API"


def test_ruleset_required_context_that_is_red_stops(tmp_path: Path):
    # A ruleset-declared context is exactly as binding as a classic one.
    stubs = _make_stubs(
        tmp_path,
        pr_state="OPEN",
        protection_ok=False,
        ruleset_contexts=[WOODPECKER],
        check_rollup=[[(WOODPECKER, "FAILURE")]],
    )
    result = _run(_linked_worktree(tmp_path), stubs, "42", "issue-610-fix")
    assert result.returncode == 1
    assert "RED" in result.stderr
    assert not any(c.startswith("gh pr merge") for c in _calls(stubs)), "must not merge"


def test_classic_protection_survives_an_unreadable_rulesets_endpoint(tmp_path: Path):
    # Older GHES, or a token without the scope: the rulesets call fails. Classic
    # protection answered, so its contexts still bind - the new source is additive,
    # never a precondition.
    stubs = _make_stubs(
        tmp_path,
        pr_state="OPEN",
        required_contexts=[WOODPECKER],
        ruleset_ok=False,
        check_rollup=[[(WOODPECKER, "FAILURE")]],
    )
    result = _run(_linked_worktree(tmp_path), stubs, "42", "issue-610-fix")
    assert result.returncode == 1
    assert "RED" in result.stderr


def test_contexts_from_both_mechanisms_are_unioned(tmp_path: Path):
    # A repo can carry classic protection AND a ruleset. Every declared context
    # binds, so greening only one of them must not release the merge.
    stubs = _make_stubs(
        tmp_path,
        pr_state="OPEN",
        required_contexts=["build"],
        ruleset_contexts=[WOODPECKER],
        check_rollup=[[("build", "SUCCESS")]],
    )
    result = _run(_linked_worktree(tmp_path), stubs, "42", "issue-610-fix")
    assert result.returncode == 10  # #1300 R1: an expired wait, not a red check
    assert "never posted a status" in result.stderr
    assert WOODPECKER in result.stderr
    assert not any(c.startswith("gh pr merge") for c in _calls(stubs)), "must not merge"


def test_context_declared_by_both_mechanisms_is_waited_on_once(tmp_path: Path):
    # The same context from both sources must dedupe, not double.
    stubs = _make_stubs(
        tmp_path,
        merge_exit=0,
        pr_state="MERGED",
        required_contexts=[WOODPECKER],
        ruleset_contexts=[WOODPECKER],
        check_rollup=[[(WOODPECKER, "PENDING")], [(WOODPECKER, "SUCCESS")]],
    )
    result = _run(_linked_worktree(tmp_path), stubs, "42", "issue-610-fix")
    assert result.returncode == 0, result.stderr
    waiting = next(ln for ln in result.stderr.splitlines() if "waiting for required" in ln)
    assert waiting.count(WOODPECKER) == 1, waiting


def test_unresolvable_contexts_with_green_checks_merges(tmp_path: Path):
    # Neither mechanism readable, but the PR itself reports a terminal green
    # check. Observed reality outranks a failed enumeration: merge.
    stubs = _make_stubs(
        tmp_path,
        merge_exit=0,
        pr_state="MERGED",
        protection_ok=False,
        ruleset_ok=False,
        check_rollup=[[(WOODPECKER, "SUCCESS")]],
    )
    result = _run(_linked_worktree(tmp_path), stubs, "42", "issue-610-fix")
    assert result.returncode == 0, result.stderr
    assert "never reported" not in result.stderr


def test_unresolvable_contexts_with_red_check_stops(tmp_path: Path):
    # The one case that still stops when nothing could be enumerated: a check the
    # PR reports as genuinely red is authoritative on its own.
    stubs = _make_stubs(
        tmp_path,
        pr_state="OPEN",
        protection_ok=False,
        ruleset_ok=False,
        check_rollup=[[(WOODPECKER, "FAILURE")]],
    )
    result = _run(_linked_worktree(tmp_path), stubs, "42", "issue-610-fix")
    assert result.returncode == 1
    assert "RED" in result.stderr
    assert not any(c.startswith("gh pr merge") for c in _calls(stubs)), "must not merge"


def test_unresolvable_contexts_with_pending_checks_fails_open(tmp_path: Path):
    # Pending forever, with the posture never enumerable: wait out the budget,
    # then ATTEMPT the merge. GitHub enforces any ruleset server-side at squash
    # time, so a client-side guess must not be what blocks the PR.
    stubs = _make_stubs(
        tmp_path,
        merge_exit=0,
        pr_state="MERGED",
        protection_ok=False,
        ruleset_ok=False,
        check_rollup=[[(WOODPECKER, "PENDING")]],
    )
    result = _run(_linked_worktree(tmp_path), stubs, "42", "issue-610-fix")
    assert result.returncode == 0, result.stderr
    assert "still pending" in result.stderr
    assert any(c.startswith("gh pr merge") for c in _calls(stubs)), "must attempt the merge"


def test_every_refusal_to_merge_exits_non_zero(tmp_path: Path):
    # A refusal that exits 0 is worse than a false STOP: /flow:auto Step 6 trusts
    # the exit code, so a phantom success carries the run into Step 7a against an
    # unmerged PR. Pin every path that declines to merge.
    refusals = {
        "conflicting": {"mergeable": "CONFLICTING", "pr_state": "OPEN"},
        "red required check": {
            "pr_state": "OPEN",
            "required_contexts": [WOODPECKER],
            "check_rollup": [[(WOODPECKER, "FAILURE")]],
        },
        "required check never reports": {
            "pr_state": "OPEN",
            "required_contexts": [WOODPECKER],
            "check_rollup": [[]],
        },
        "red check, contexts unresolvable": {
            "pr_state": "OPEN",
            "protection_ok": False,
            "ruleset_ok": False,
            "check_rollup": [[(WOODPECKER, "FAILURE")]],
        },
        "base moved during check wait": {
            "pr_state": "OPEN",
            "required_contexts": [WOODPECKER],
            "check_rollup": [[(WOODPECKER, "SUCCESS")]],
            "base_tips": [BASE_TIP_OLD, BASE_TIP_NEW],
        },
        "squash failed, PR not merged": {"merge_exit": 1, "pr_state": "OPEN"},
    }
    for label, kwargs in refusals.items():
        case_dir = tmp_path / label.replace(" ", "_").replace(",", "")
        case_dir.mkdir()
        stubs = _make_stubs(case_dir, **kwargs)  # type: ignore[arg-type]
        result = _run(_linked_worktree(case_dir), stubs, "42", "issue-610-fix")
        assert result.returncode != 0, f"{label}: refused to merge but exited 0"


# The shape GitHub's rulesets API actually returns, so the jq filter in the script
# is pinned against real data rather than against the stub's post-jq shortcut.
REAL_RULESET_PAYLOAD = """[
  {"type": "deletion", "ruleset_source_type": "Repository", "ruleset_id": 1},
  {"type": "non_fast_forward", "ruleset_source_type": "Repository", "ruleset_id": 1},
  {"type": "pull_request", "ruleset_id": 1,
   "parameters": {"required_approving_review_count": 0, "dismiss_stale_reviews_on_push": false}},
  {"type": "required_status_checks", "ruleset_id": 1,
   "parameters": {"do_not_enforce_on_create": false,
                  "strict_required_status_checks_policy": false,
                  "required_status_checks": [
                    {"context": "ci/woodpecker/pr/woodpecker", "integration_id": null}]}}
]"""


def _ruleset_jq_filter() -> str:
    """The rulesets jq filter, read out of the script so the test cannot drift."""
    import re

    match = re.search(
        r"\[\.\[\] \| select\(\.type == \"required_status_checks\"\).*?\| unique \| \.\[\]",
        SCRIPT.read_text(),
        re.DOTALL,
    )
    assert match, "could not locate the rulesets jq filter in gh-pr-merge.sh"
    return match.group(0)


@pytest.mark.skipif(shutil.which("jq") is None, reason="jq not installed")
def test_ruleset_jq_filter_extracts_contexts_from_the_real_shape():
    result = subprocess.run(
        ["jq", "-r", _ruleset_jq_filter()],
        input=REAL_RULESET_PAYLOAD,
        check=False,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
    )
    assert result.returncode == 0, result.stderr
    assert result.stdout.split() == ['legacy|"ci/woodpecker/pr/woodpecker"']


@pytest.mark.skipif(shutil.which("jq") is None, reason="jq not installed")
def test_ruleset_jq_filter_is_empty_when_no_rule_requires_checks():
    # A branch with rules but no required-checks rule, and a branch with no rules
    # at all, must both yield nothing - and, crucially, exit 0 so the lookup counts
    # as ANSWERED (that is what separates "nothing required" from "unreadable").
    for payload in ("[]", '[{"type": "pull_request", "parameters": {}}]'):
        result = subprocess.run(
            ["jq", "-r", _ruleset_jq_filter()],
            input=payload,
            check=False,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
        )
        assert result.returncode == 0, f"{payload}: {result.stderr}"
        assert result.stdout.strip() == "", payload


# Explicit squash subject/body (issue #655): with no --subject, GitHub may title
# the squash commit from the branch's FIRST commit - and #635's commit-first
# stale-base handling makes WIP-first branches routine, so finished features
# landed on main as "WIP: ...". The helper now derives --subject/--body from the
# PR itself; on a failed or empty title read it fails OPEN, omitting BOTH flags
# together (never one without the other) and merging exactly as before.

# Deliberately multiline WITH a line starting with "-": pins that the body is
# passed as ONE quoted argument, never re-parsed as flags (gate condition 2).
MULTILINE_BODY = (
    "Summary of the fix.\n"
    "\n"
    "- WIP-first branches are routine since #635\n"
    "- the squash subject now comes from the PR title\n"
    "\n"
    "Closes #655"
)


def test_squash_passes_pr_title_and_body_explicitly(tmp_path: Path):
    # The default path: subject is "<PR title> (#N)" (the web squash-button
    # convention) and the body is the PR body, byte-exact, as single arguments.
    stubs = _make_stubs(
        tmp_path,
        merge_exit=0,
        pr_state="MERGED",
        pr_title="fix(flow): stop WIP squash subjects",
        pr_body=MULTILINE_BODY,
    )
    result = _run(_linked_worktree(tmp_path), stubs, "42", "issue-655-fix")
    assert result.returncode == 0, result.stderr
    argvs = _merge_argvs(tmp_path)
    assert len(argvs) == 1, argvs
    argv = argvs[0]
    assert argv[argv.index("--subject") + 1] == "fix(flow): stop WIP squash subjects (#42)"
    assert argv[argv.index("--body") + 1] == MULTILINE_BODY


def test_empty_title_omits_subject_and_body_together(tmp_path: Path):
    # An empty title read fails open: BOTH flags are omitted (never --body
    # alone) and the merge proceeds exactly as pre-#655.
    stubs = _make_stubs(
        tmp_path, merge_exit=0, pr_state="MERGED", pr_body=MULTILINE_BODY
    )
    result = _run(_linked_worktree(tmp_path), stubs, "42", "issue-655-fix")
    assert result.returncode == 0, result.stderr
    argvs = _merge_argvs(tmp_path)
    assert len(argvs) == 1, argvs
    assert "--subject" not in argvs[0]
    assert "--body" not in argvs[0]


def test_title_fetch_failure_fails_open_and_merges(tmp_path: Path):
    # A FAILED title read (API hiccup) is the same fail-open: no flags, and the
    # merge is never blocked by the metadata read.
    stubs = _make_stubs(
        tmp_path,
        merge_exit=0,
        pr_state="MERGED",
        pr_title="fix(flow): never used",
        pr_body=MULTILINE_BODY,
        title_ok=False,
    )
    result = _run(_linked_worktree(tmp_path), stubs, "42", "issue-655-fix")
    assert result.returncode == 0, result.stderr
    argvs = _merge_argvs(tmp_path)
    assert len(argvs) == 1, argvs
    assert "--subject" not in argvs[0]
    assert "--body" not in argvs[0]


# Deletion surfacing + post-merge completeness (issue #657): a collapse onto a
# moved base silently records deletions of a sibling's merged work, and every
# downstream check passes because the damaged tree is internally CONSISTENT -
# nothing verified it was COMPLETE. The helper now surfaces the PR's deletions
# BEFORE the squash (greppable marker, opt-in strict clean stop, exit 4) and
# verifies AFTER a confirmed merge that the landed squash touched only paths in
# the PR's file list (loud on violation, never exit-code-changing). Both are
# fail-open per component: unreadable input prints `skipped`, never silence.


def test_deletions_surfaced_and_merge_proceeds(tmp_path: Path):
    stubs = _make_stubs(
        tmp_path,
        merge_exit=0,
        pr_state="MERGED",
        pr_deletions=["retired/old.py", "docs/gone.md"],
    )
    result = _run(_linked_worktree(tmp_path), stubs, "42", "issue-657-fix")
    assert result.returncode == 0, result.stderr
    assert "GH_PR_MERGE_DELETIONS: 2 retired/old.py docs/gone.md" in result.stdout
    assert "confirm they are" in result.stderr
    merge_calls = [c for c in _calls(stubs) if c.startswith("gh pr merge")]
    assert len(merge_calls) == 1, "surfacing alone must never block the merge"


def test_no_deletions_prints_zero_marker(tmp_path: Path):
    stubs = _make_stubs(tmp_path, merge_exit=0, pr_state="MERGED")
    result = _run(_linked_worktree(tmp_path), stubs, "42", "issue-657-fix")
    assert result.returncode == 0, result.stderr
    assert "GH_PR_MERGE_DELETIONS: 0" in result.stdout


def test_strict_deletions_is_clean_pre_squash_stop(tmp_path: Path):
    # Exit 4: a documented CLEAN STOP - the PR is left open and UNTOUCHED
    # (no merge attempt at all), mirroring the #579 exit-3 handoff semantics.
    stubs = _make_stubs(
        tmp_path,
        pr_state="OPEN",
        pr_deletions=["lib/feature.py"],
    )
    result = _run(
        _linked_worktree(tmp_path),
        stubs,
        "42",
        "issue-657-fix",
        extra_env={"GH_PR_MERGE_STRICT_DELETIONS": "1"},
    )
    assert result.returncode == 4, result.stderr
    assert "GH_PR_MERGE_DELETIONS: 1 lib/feature.py" in result.stdout
    assert "CLEAN STOP" in result.stderr
    # #1848: flow/auto.md relays this line instead of restating the exit; the
    # remedy must be in the helper's own output.
    assert "re-run without strict mode" in result.stderr
    merge_calls = [c for c in _calls(stubs) if c.startswith("gh pr merge")]
    assert merge_calls == [], "strict stop must leave the PR untouched"


def test_negated_close_keyword_refuses_before_squash(tmp_path: Path):
    # Exit 5: a documented CLEAN STOP - the PR is left open and UNTOUCHED.
    # Zero merge calls pins the #726 guard ahead of both run_squash call sites.
    stubs = _make_stubs(
        tmp_path,
        pr_state="OPEN",
        pr_title="docs: clarify follow-up scope",
        pr_body="Does not close #99",
    )
    result = _run(_linked_worktree(tmp_path), stubs, "42", "issue-726-fix")
    assert result.returncode == 5, result.stderr
    assert "CLEAN STOP" in result.stderr
    assert "#99" in result.stderr
    assert "Does not close #99" in result.stderr
    merge_calls = [c for c in _calls(stubs) if c.startswith("gh pr merge")]
    assert merge_calls == [], "negated-close stop must leave the PR untouched"


def test_plain_close_keyword_passes(tmp_path: Path):
    stubs = _make_stubs(
        tmp_path,
        merge_exit=0,
        pr_state="MERGED",
        pr_title="fix: complete issue work",
        pr_body="Closes #99",
    )
    result = _run(_linked_worktree(tmp_path), stubs, "42", "issue-726-fix")
    assert result.returncode == 0, result.stderr
    assert "merged" in result.stdout
    assert any(c.startswith("gh pr merge") for c in _calls(stubs))


def test_distant_not_in_issue_771_title_does_not_block_merge(tmp_path: Path):
    title = "feat(flow): resolve Step 8 CI status by commit SHA, not list position (Closes #766)"
    assert "not list position (Closes #766)" in title
    assert "not closes" not in title.lower()
    stubs = _make_stubs(
        tmp_path,
        merge_exit=0,
        pr_state="MERGED",
        pr_title=title,
    )
    result = _run(_linked_worktree(tmp_path), stubs, "42", "issue-772-fix")
    assert result.returncode == 0, result.stderr
    assert "merged" in result.stdout
    assert any(c.startswith("gh pr merge") for c in _calls(stubs))


def test_distant_no_in_summary_clause_does_not_block_merge(tmp_path: Path):
    title = "fix(flow): no longer polls the list for CI status (Closes #99)"
    assert "no longer polls the list for CI status (Closes #99)" in title
    assert "no longer closes" not in title.lower()
    stubs = _make_stubs(
        tmp_path,
        merge_exit=0,
        pr_state="MERGED",
        pr_title=title,
    )
    result = _run(_linked_worktree(tmp_path), stubs, "42", "issue-772-fix")
    assert result.returncode == 0, result.stderr
    assert "merged" in result.stdout
    assert any(c.startswith("gh pr merge") for c in _calls(stubs))


def test_contracted_negated_close_keyword_refuses(tmp_path: Path):
    body = "doesn't fix #99"
    assert body.startswith("doesn't fix ")
    stubs = _make_stubs(
        tmp_path,
        pr_state="OPEN",
        pr_title="docs: clarify follow-up scope",
        pr_body=body,
    )
    result = _run(_linked_worktree(tmp_path), stubs, "42", "issue-772-fix")
    assert result.returncode == 5, result.stderr
    merge_calls = [c for c in _calls(stubs) if c.startswith("gh pr merge")]
    assert merge_calls == [], "contracted negated-close stop must leave the PR untouched"


def test_typographic_contracted_negated_close_keyword_refuses(tmp_path: Path):
    body = "doesn’t fix #99"
    assert body.startswith("doesn’t fix ")
    stubs = _make_stubs(
        tmp_path,
        pr_state="OPEN",
        pr_title="docs: clarify follow-up scope",
        pr_body=body,
    )
    result = _run(_linked_worktree(tmp_path), stubs, "42", "issue-772-fix")
    assert result.returncode == 5, result.stderr
    merge_calls = [c for c in _calls(stubs) if c.startswith("gh pr merge")]
    assert merge_calls == [], "contracted negated-close stop must leave the PR untouched"


def test_auxiliary_negated_close_keyword_refuses(tmp_path: Path):
    body = "will not resolve #99"
    assert body.startswith("will not resolve ")
    stubs = _make_stubs(
        tmp_path,
        pr_state="OPEN",
        pr_title="docs: clarify follow-up scope",
        pr_body=body,
    )
    result = _run(_linked_worktree(tmp_path), stubs, "42", "issue-772-fix")
    assert result.returncode == 5, result.stderr
    merge_calls = [c for c in _calls(stubs) if c.startswith("gh pr merge")]
    assert merge_calls == [], "auxiliary negated-close stop must leave the PR untouched"


def test_never_negated_close_keyword_refuses(tmp_path: Path):
    body = "never closes #99"
    assert body.startswith("never closes ")
    stubs = _make_stubs(
        tmp_path,
        pr_state="OPEN",
        pr_title="docs: clarify follow-up scope",
        pr_body=body,
    )
    result = _run(_linked_worktree(tmp_path), stubs, "42", "issue-772-fix")
    assert result.returncode == 5, result.stderr
    merge_calls = [c for c in _calls(stubs) if c.startswith("gh pr merge")]
    assert merge_calls == [], "never negated-close stop must leave the PR untouched"


def test_no_with_intervening_word_negated_close_keyword_refuses(tmp_path: Path):
    body = "no longer closes #99"
    assert body.startswith("no longer closes ")
    stubs = _make_stubs(
        tmp_path,
        pr_state="OPEN",
        pr_title="docs: clarify follow-up scope",
        pr_body=body,
    )
    result = _run(_linked_worktree(tmp_path), stubs, "42", "issue-772-fix")
    assert result.returncode == 5, result.stderr
    merge_calls = [c for c in _calls(stubs) if c.startswith("gh pr merge")]
    assert merge_calls == [], "adjacent no negated-close stop must leave the PR untouched"


def test_negated_close_override_flag_bypasses_guard(tmp_path: Path):
    # The per-merge override proceeds, but detection and consumption stay loud
    # so the exceptional decision remains visible in the merge transcript. Also
    # pins issue #794's negation-exclusion: "Does not close #99" is not
    # clause-initial ("Does not " precedes the keyword), which would otherwise
    # ALSO trip the incidental guard right after the negated guard is bypassed
    # - two refusals, under two different codes, for what a human experiences
    # as one decision. The incidental guard must recognize the adjacent
    # negation as #726's hazard, not its own, and stay out of the way.
    stubs = _make_stubs(
        tmp_path,
        merge_exit=0,
        pr_state="MERGED",
        pr_title="docs: clarify follow-up scope",
        pr_body="Does not close #99",
    )
    result = _run(
        _linked_worktree(tmp_path),
        stubs,
        "--allow-negated-close",
        "42",
        "issue-726-fix",
    )
    assert result.returncode == 0, result.stderr
    assert "merged" in result.stdout
    assert "#99" in result.stderr
    assert "Does not close #99" in result.stderr
    assert "override consumed: --allow-negated-close bypassed" in result.stderr
    assert "GH_PR_MERGE_INCIDENTAL_CLOSE" not in result.stderr, (
        "the incidental guard must not also flag a negation the sibling guard already owns"
    )
    assert any(c.startswith("gh pr merge") for c in _calls(stubs))


def test_negated_close_colon_form_refuses(tmp_path: Path):
    # GitHub's own matcher accepts the colon form ("Fixes: #123" auto-closes),
    # so the guard's `:?` tolerance must catch a negated colon-form match too -
    # a gate condition on #726, pinned here rather than left implicit in the regex.
    stubs = _make_stubs(
        tmp_path,
        pr_state="OPEN",
        pr_title="docs: clarify follow-up scope",
        pr_body="does not close: #42",
    )
    result = _run(_linked_worktree(tmp_path), stubs, "42", "issue-726-fix")
    assert result.returncode == 5, result.stderr
    assert "CLEAN STOP" in result.stderr
    assert "#42" in result.stderr
    merge_calls = [c for c in _calls(stubs) if c.startswith("gh pr merge")]
    assert merge_calls == [], "negated colon-form stop must leave the PR untouched"


def test_plain_close_colon_form_passes(tmp_path: Path):
    # Companion to the refusal above: a non-negated colon-form close keyword
    # ("Fixes: #123", GitHub's own documented syntax) must merge normally.
    stubs = _make_stubs(
        tmp_path,
        merge_exit=0,
        pr_state="MERGED",
        pr_title="fix: complete issue work",
        pr_body="Fixes: #42",
    )
    result = _run(_linked_worktree(tmp_path), stubs, "42", "issue-726-fix")
    assert result.returncode == 0, result.stderr
    assert "merged" in result.stdout
    assert any(c.startswith("gh pr merge") for c in _calls(stubs))


# --- incidental close-keyword guard (issue #794) ----------------------------
#
# GitHub matches close/fix/resolve + #N by proximity, ignoring grammar, so a
# keyword that is not negated but also is not a directive - an adjective, or
# one governing a different noun - still closes the issue on squash. These pin
# the two real near-misses verbatim, the plain-directive companions that must
# NOT be refused, and that every source (title, body, commit subject) is
# scanned.


def test_incidental_close_keyword_refuses_adjective_in_commit_subject(tmp_path: Path):
    # Real near-miss #1: "resolved" is an adjective modifying "finding", not a
    # directive - and it originated in a COMMIT SUBJECT, never the PR body.
    subject = "Amend section 4 with the resolved #509/terms-risk finding"
    stubs = _make_stubs(
        tmp_path,
        pr_state="OPEN",
        pr_title="docs: amend terms",
        pr_body="Summary.",
        pr_commits=[subject],
    )
    result = _run(_linked_worktree(tmp_path), stubs, "42", "issue-794-fix")
    assert result.returncode == 7, result.stderr
    assert "CLEAN STOP" in result.stderr
    assert "#509" in result.stderr
    assert "resolved" in result.stderr
    merge_calls = [c for c in _calls(stubs) if c.startswith("gh pr merge")]
    assert merge_calls == [], "incidental-close stop must leave the PR untouched"
    # #1848: flow/auto.md relays this line instead of restating the exit; the
    # remedy must be in the helper's own output.
    assert "reword the clause" in result.stderr


def test_incidental_close_keyword_refuses_governs_different_noun_in_body(tmp_path: Path):
    # Real near-miss #2: "closes" governs "investigation", not the issue - and
    # it is clause-initial, so only the possessive-suffix check catches it.
    body = "...closes #643's investigation against something it does not reproduce"
    stubs = _make_stubs(
        tmp_path,
        pr_state="OPEN",
        pr_title="docs: clarify follow-up scope",
        pr_body=body,
    )
    result = _run(_linked_worktree(tmp_path), stubs, "42", "issue-794-fix")
    assert result.returncode == 7, result.stderr
    assert "CLEAN STOP" in result.stderr
    assert "#643" in result.stderr
    merge_calls = [c for c in _calls(stubs) if c.startswith("gh pr merge")]
    assert merge_calls == [], "incidental-close stop must leave the PR untouched"


def test_plain_close_keyword_in_commit_subject_passes(tmp_path: Path):
    # Acceptance: a plain directive in a COMMIT SUBJECT (not the body) merges
    # normally - the scan must not over-trigger on the shape it exists to allow.
    stubs = _make_stubs(
        tmp_path,
        merge_exit=0,
        pr_state="MERGED",
        pr_title="fix: complete issue work",
        pr_body="Summary.",
        pr_commits=["fix: tighten validation", "Closes #99"],
    )
    result = _run(_linked_worktree(tmp_path), stubs, "42", "issue-794-fix")
    assert result.returncode == 0, result.stderr
    assert "merged" in result.stdout
    assert any(c.startswith("gh pr merge") for c in _calls(stubs))


def test_plain_close_keyword_in_body_passes_incidental_guard(tmp_path: Path):
    # Companion in the PR body: "Closes #99" alone, clause-initial, with
    # nothing but end-of-string after the digits, is not incidental.
    stubs = _make_stubs(
        tmp_path,
        merge_exit=0,
        pr_state="MERGED",
        pr_title="fix: complete issue work",
        pr_body="Closes #99",
    )
    result = _run(_linked_worktree(tmp_path), stubs, "42", "issue-794-fix")
    assert result.returncode == 0, result.stderr
    assert "merged" in result.stdout


def test_close_keyword_in_parenthetical_title_suffix_passes(tmp_path: Path):
    # This repo's own PR-title convention: "<summary> (Closes #N)". The "("
    # immediately preceding the keyword is a clause boundary and ")" right
    # after the digits is not a possessive/slash suffix - must not be flagged.
    title = "fix(gate): tighten the binary guard (Closes #789)"
    stubs = _make_stubs(
        tmp_path,
        merge_exit=0,
        pr_state="MERGED",
        pr_title=title,
    )
    result = _run(_linked_worktree(tmp_path), stubs, "42", "issue-794-fix")
    assert result.returncode == 0, result.stderr
    assert "merged" in result.stdout


def test_negated_close_keyword_in_commit_subject_refuses(tmp_path: Path):
    # The #726 guard now shares the same source list (issue #794): a negated
    # close keyword hidden only in a commit subject must not sail through.
    stubs = _make_stubs(
        tmp_path,
        pr_state="OPEN",
        pr_title="docs: clarify follow-up scope",
        pr_body="Summary.",
        pr_commits=["does not close #99, still WIP"],
    )
    result = _run(_linked_worktree(tmp_path), stubs, "42", "issue-794-fix")
    assert result.returncode == 5, result.stderr
    assert "#99" in result.stderr
    merge_calls = [c for c in _calls(stubs) if c.startswith("gh pr merge")]
    assert merge_calls == [], "negated-close stop must leave the PR untouched"


def test_incidental_close_override_flag_bypasses_guard(tmp_path: Path):
    stubs = _make_stubs(
        tmp_path,
        merge_exit=0,
        pr_state="MERGED",
        pr_title="docs: amend terms",
        pr_body="Summary.",
        pr_commits=["Amend section 4 with the resolved #509/terms-risk finding"],
    )
    result = _run(
        _linked_worktree(tmp_path),
        stubs,
        "--allow-incidental-close",
        "42",
        "issue-794-fix",
    )
    assert result.returncode == 0, result.stderr
    assert "merged" in result.stdout
    assert "#509" in result.stderr
    assert "override consumed: --allow-incidental-close bypassed" in result.stderr
    assert any(c.startswith("gh pr merge") for c in _calls(stubs))


def test_unreadable_commit_list_fails_open_to_title_and_body_scan(tmp_path: Path):
    # commits_ok=False models an unreadable `gh pr view --json commits` (network
    # hiccup, PR closed mid-run): title/body are still scanned regardless, and
    # the run must not hard-error just because the commit list was unreadable.
    stubs = _make_stubs(
        tmp_path,
        pr_state="OPEN",
        pr_title="docs: clarify follow-up scope",
        pr_body="Does not close #99",
        commits_ok=False,
    )
    result = _run(_linked_worktree(tmp_path), stubs, "42", "issue-794-fix")
    assert result.returncode == 5, result.stderr
    assert "#99" in result.stderr


def test_commit_list_fetched_once_for_both_guards(tmp_path: Path):
    # close_keyword_scan_sources() is called by BOTH guards; it must memoize
    # the commit-list fetch rather than making the same gh API round trip
    # twice on every single merge.
    stubs = _make_stubs(
        tmp_path,
        merge_exit=0,
        pr_state="MERGED",
        pr_title="fix: complete issue work",
        pr_body="Closes #99",
        pr_commits=["fix: tighten validation"],
    )
    result = _run(_linked_worktree(tmp_path), stubs, "42", "issue-794-fix")
    assert result.returncode == 0, result.stderr
    commit_fetch_calls = [c for c in _calls(stubs) if "--json commits" in c]
    assert len(commit_fetch_calls) == 1, commit_fetch_calls


def test_unreadable_deletion_diff_fails_open_as_skipped(tmp_path: Path):
    stubs = _make_stubs(
        tmp_path,
        merge_exit=0,
        pr_state="MERGED",
        pr_deletions=["never-read.py"],
        deletions_ok=False,
    )
    result = _run(_linked_worktree(tmp_path), stubs, "42", "issue-657-fix")
    assert result.returncode == 0, result.stderr
    assert "GH_PR_MERGE_DELETIONS: skipped" in result.stdout
    assert "merged" in result.stdout


def test_completeness_ok_when_landed_paths_match_file_list(tmp_path: Path):
    stubs = _make_stubs(
        tmp_path,
        merge_exit=0,
        pr_state="MERGED",
        merge_commit="abc1234def",
        pr_files=["lib/x.py", "tests/test_x.py"],
        landed_paths=["lib/x.py", "tests/test_x.py"],
    )
    result = _run(_linked_worktree(tmp_path), stubs, "42", "issue-657-fix")
    assert result.returncode == 0, result.stderr
    assert "GH_PR_MERGE_COMPLETENESS: ok" in result.stdout


def test_completeness_violation_is_loud_but_exit_zero(tmp_path: Path):
    # Condition pin: the merge already landed, so a violation NEVER flips the
    # exit code - loud, never obstructive.
    stubs = _make_stubs(
        tmp_path,
        merge_exit=0,
        pr_state="MERGED",
        merge_commit="abc1234def",
        pr_files=["lib/x.py"],
        landed_paths=["lib/x.py", "ui/rogue.js"],
    )
    result = _run(_linked_worktree(tmp_path), stubs, "42", "issue-657-fix")
    assert result.returncode == 0, result.stderr
    assert "GH_PR_MERGE_COMPLETENESS: violation" in result.stdout
    assert "ui/rogue.js" in result.stderr
    assert "merged" in result.stdout


def test_completeness_unreadable_inputs_fail_open_as_skipped(tmp_path: Path):
    # No mergeCommit resolvable (and no file list): each is independently a
    # skipped, never silence and never a failure.
    stubs = _make_stubs(tmp_path, merge_exit=0, pr_state="MERGED")
    result = _run(_linked_worktree(tmp_path), stubs, "42", "issue-657-fix")
    assert result.returncode == 0, result.stderr
    assert "GH_PR_MERGE_COMPLETENESS: skipped" in result.stdout


# --- Tested-tree trailer (issue #716) ------------------------------------
#
# When the PR branch was up to date with its base at squash time, a
# self-verifying `Woodpecker-Tested-Tree: <hash>` trailer is appended so the
# consumer (poker-measure's push pipeline) can skip the full suite by
# recomputing the same hash on what it actually checked out. Default
# (`pr_up_to_date=False`, exercised by every prior test in this file) is the
# safe no-trailer path - proven by the full pre-#716 suite passing unchanged.


def test_tested_tree_trailer_appended_when_up_to_date(tmp_path: Path):
    stubs = _make_stubs(
        tmp_path,
        merge_exit=0,
        pr_state="MERGED",
        pr_up_to_date=True,
        tested_tree="cafef00dcafef00dcafef00dcafef00dcafef00d",
        pr_title="fix(flow): add tested-tree trailer",
        pr_body="Summary.",
    )
    result = _run(_linked_worktree(tmp_path), stubs, "42", "issue-716-fix")
    assert result.returncode == 0, result.stderr
    argvs = _merge_argvs(tmp_path)
    assert len(argvs) == 1, argvs
    body = argvs[0][argvs[0].index("--body") + 1]
    assert body == "Summary.\n\nWoodpecker-Tested-Tree: cafef00dcafef00dcafef00dcafef00dcafef00d"


def test_tested_tree_trailer_omitted_when_behind_base(tmp_path: Path):
    stubs = _make_stubs(
        tmp_path,
        merge_exit=0,
        pr_state="MERGED",
        pr_up_to_date=False,
        pr_title="fix(flow): add tested-tree trailer",
        pr_body="Summary.",
    )
    result = _run(_linked_worktree(tmp_path), stubs, "42", "issue-716-fix")
    assert result.returncode == 0, result.stderr
    argvs = _merge_argvs(tmp_path)
    body = argvs[0][argvs[0].index("--body") + 1]
    assert body == "Summary."
    assert "Woodpecker-Tested-Tree" not in body


def test_tested_tree_trailer_alone_when_title_empty(tmp_path: Path):
    # The #655 fail-open path (no PR title) normally omits --subject/--body
    # TOGETHER - but when the tree is provably tested, the trailer still must
    # reach the squash message, so --body is passed alone.
    stubs = _make_stubs(
        tmp_path,
        merge_exit=0,
        pr_state="MERGED",
        pr_up_to_date=True,
        tested_tree="beadedbeadedbeadedbeadedbeadedbeadedbead",
    )
    result = _run(_linked_worktree(tmp_path), stubs, "42", "issue-716-fix")
    assert result.returncode == 0, result.stderr
    argvs = _merge_argvs(tmp_path)
    assert "--subject" not in argvs[0]
    assert argvs[0][argvs[0].index("--body") + 1] == "Woodpecker-Tested-Tree: beadedbeadedbeadedbeadedbeadedbeadedbead"


def test_tested_tree_trailer_omitted_with_empty_pr_body(tmp_path: Path):
    stubs = _make_stubs(
        tmp_path,
        merge_exit=0,
        pr_state="MERGED",
        pr_up_to_date=True,
        tested_tree="0000feed0000feed0000feed0000feed0000feed",
        pr_title="fix(flow): add tested-tree trailer",
        pr_body="",
    )
    result = _run(_linked_worktree(tmp_path), stubs, "42", "issue-716-fix")
    assert result.returncode == 0, result.stderr
    argvs = _merge_argvs(tmp_path)
    assert argvs[0][argvs[0].index("--body") + 1] == "Woodpecker-Tested-Tree: 0000feed0000feed0000feed0000feed0000feed"


def test_tested_tree_trailer_survives_admin_retry(tmp_path: Path):
    # The trailer rides BASE_FLAGS, so the #517 --admin retry carries it too.
    stubs = _make_stubs(
        tmp_path,
        pr_state="MERGED",
        viewer_permission="ADMIN",
        merge_outcomes=[(1, ADMIN_PROTECTION_BLOCKED), (0, "")],
        pr_up_to_date=True,
        tested_tree="1111feed1111feed1111feed1111feed1111feed",
        pr_title="fix(flow): add tested-tree trailer",
        pr_body="Summary.",
    )
    result = _run(_linked_worktree(tmp_path), stubs, "--allow-admin-retry", "42", "issue-716-fix")
    assert result.returncode == 0, result.stderr
    argvs = _merge_argvs(tmp_path)
    assert len(argvs) == 2, argvs
    for argv in argvs:
        body = argv[argv.index("--body") + 1]
        assert "Woodpecker-Tested-Tree: 1111feed1111feed1111feed1111feed1111feed" in body


# --- Woodpecker queue wait (issue #717) -----------------------------------
#
# WOODPECKER_API_TOKEN must be popped from the host env by `_run` and only
# reintroduced via `extra_env`, so every test in the rest of this file (which
# never sets it) exercises this feature's default no-op path implicitly - the
# full pre-#717 suite passing unchanged above is the proof.


def test_queue_wait_skipped_without_token(tmp_path: Path):
    stubs = _make_stubs(tmp_path, merge_exit=0, pr_state="MERGED")
    result = _run(_linked_worktree(tmp_path), stubs, "42", "issue-717-fix")
    assert result.returncode == 0, result.stderr
    assert not any(c.startswith("curl") for c in _calls(stubs)), "must not call curl without a token"
    assert "queued" not in result.stderr


@pytest.mark.skipif(shutil.which("jq") is None, reason="jq not installed")
def test_queue_wait_polls_until_running_then_proceeds(tmp_path: Path):
    # woodpecker_repo_id()/woodpecker_pipeline_status() shell out to a real,
    # unstubbed `jq` (gh/git/curl are stubbed, but jq is not - see the module
    # docstring's `pr_up_to_date`/`woodpecker_*` note); the CI `validate` image
    # (uv:python3.11-bookworm-slim) ships none of git/docker/gitleaks/curl/jq,
    # so this must guard exactly like test_ruleset_jq_filter_* below (#716/#717
    # is what surfaced this: this dev box HAS jq, so it passed locally and only
    # went red in CI - the precise failure mode the binary-guard gate exists
    # for, #602).
    stubs = _make_stubs(
        tmp_path,
        merge_exit=0,
        pr_state="MERGED",
        woodpecker_pipeline_statuses=["pending", "pending", "running"],
    )
    result = _run(
        _linked_worktree(tmp_path),
        stubs,
        "42",
        "issue-717-fix",
        extra_env={"WOODPECKER_API_TOKEN": "test-token"},
    )
    assert result.returncode == 0, result.stderr
    assert "is queued" in result.stderr
    calls = _calls(stubs)
    pipeline_polls = [c for c in calls if "/pipelines?per_page=5" in c]
    assert len(pipeline_polls) == 3, calls
    # And the merge still proceeds after the queue clears.
    assert any(c.startswith("gh pr merge") for c in calls), calls


@pytest.mark.skipif(shutil.which("jq") is None, reason="jq not installed")
def test_queue_wait_never_reports_running_still_proceeds(tmp_path: Path):
    # Bounded budget (GH_PR_MERGE_QUEUE_WAIT_ATTEMPTS=3 in tests): even if the
    # pipeline is STILL pending when the budget runs out, this is advisory -
    # fall through to the unchanged required-check poll rather than blocking.
    # Guarded for the same reason as the test above: without jq this would
    # pass VACUOUSLY (woodpecker_repo_id fails at the jq check, so the
    # exhaustion path it means to exercise never runs) rather than actually
    # proving the intended behavior - the CLAUDE.md "assert the precondition"
    # spirit, applied to a real binary instead of a constructed fixture.
    stubs = _make_stubs(
        tmp_path,
        merge_exit=0,
        pr_state="MERGED",
        woodpecker_pipeline_statuses=["pending"],
    )
    result = _run(
        _linked_worktree(tmp_path),
        stubs,
        "42",
        "issue-717-fix",
        extra_env={"WOODPECKER_API_TOKEN": "test-token"},
    )
    assert result.returncode == 0, result.stderr
    assert any(c.startswith("gh pr merge") for c in _calls(stubs))


def test_queue_wait_fails_open_on_unresolvable_repo(tmp_path: Path):
    stubs = _make_stubs(
        tmp_path,
        merge_exit=0,
        pr_state="MERGED",
        woodpecker_lookup_ok=False,
    )
    result = _run(
        _linked_worktree(tmp_path),
        stubs,
        "42",
        "issue-717-fix",
        extra_env={"WOODPECKER_API_TOKEN": "test-token"},
    )
    assert result.returncode == 0, result.stderr
    assert "is queued" not in result.stderr
    calls = _calls(stubs)
    assert not any("/pipelines?per_page=5" in c for c in calls), "must not poll pipelines on a failed lookup"
    assert any(c.startswith("gh pr merge") for c in calls)


def test_queue_wait_skipped_with_admin_flag(tmp_path: Path):
    # --admin skips the required-check wait AND the queue wait that precedes
    # it (issue #579's existing precedent, extended by #717).
    stubs = _make_stubs(
        tmp_path,
        merge_exit=0,
        pr_state="MERGED",
        woodpecker_pipeline_statuses=["pending"],
    )
    result = _run(
        _linked_worktree(tmp_path),
        stubs,
        "--admin",
        "42",
        "issue-717-fix",
        extra_env={"WOODPECKER_API_TOKEN": "test-token"},
    )
    assert result.returncode == 0, result.stderr
    assert not any(c.startswith("curl") for c in _calls(stubs)), "admin must skip the queue wait entirely"


def test_admin_retry_keeps_subject_and_body(tmp_path: Path):
    # The #517 administrative --admin retry routes through the same BASE_FLAGS,
    # so the retry carries the identical subject/body (gate condition 1c).
    stubs = _make_stubs(
        tmp_path,
        pr_state="MERGED",
        viewer_permission="ADMIN",
        merge_outcomes=[(1, ADMIN_PROTECTION_BLOCKED), (0, "")],
        pr_title="feat(flow): explicit squash subject",
        pr_body=MULTILINE_BODY,
    )
    result = _run(_linked_worktree(tmp_path), stubs, "--allow-admin-retry", "42", "issue-655-fix")
    assert result.returncode == 0, result.stderr
    argvs = _merge_argvs(tmp_path)
    assert len(argvs) == 2, argvs
    for argv in argvs:
        assert argv[argv.index("--subject") + 1] == "feat(flow): explicit squash subject (#42)"
        assert argv[argv.index("--body") + 1] == MULTILINE_BODY
    assert "--admin" not in argvs[0]
    assert "--admin" in argvs[1]


# --- Stacked children are retargeted before branch deletion (poker-measure#405) -


def test_no_stacked_children_prints_zero_without_edit(tmp_path: Path):
    stubs = _make_stubs(tmp_path, merge_exit=0, pr_state="MERGED")
    result = _run(_primary_repo(tmp_path), stubs, "42", "stacked-parent")
    assert result.returncode == 0, result.stderr
    assert "GH_PR_MERGE_STACKED_RETARGET: 0" in result.stdout
    assert not any(c.startswith("gh pr edit") and " --base " in c for c in _calls(stubs))


def test_one_stacked_child_retargets_before_merge(tmp_path: Path):
    stubs = _make_stubs(
        tmp_path,
        merge_exit=0,
        pr_state="MERGED",
        stacked_children=[382],
        default_branch="trunk",
    )
    result = _run(_primary_repo(tmp_path), stubs, "42", "stacked-parent")
    assert result.returncode == 0, result.stderr
    assert "GH_PR_MERGE_STACKED_RETARGET: 1 382" in result.stdout
    assert "poker-measure#405" in result.stderr
    calls = _calls(stubs)
    edit_calls = [c for c in calls if c.startswith("gh pr edit")]
    assert edit_calls == ["gh pr edit 382 --base trunk"]
    assert calls.index(edit_calls[0]) < next(
        i for i, call in enumerate(calls) if call.startswith("gh pr merge")
    ), calls


def test_multiple_stacked_children_all_retarget(tmp_path: Path):
    stubs = _make_stubs(
        tmp_path,
        merge_exit=0,
        pr_state="MERGED",
        stacked_children=[390, 392],
    )
    result = _run(_linked_worktree(tmp_path), stubs, "42", "stacked-parent")
    assert result.returncode == 0, result.stderr
    assert "GH_PR_MERGE_STACKED_RETARGET: 2 390 392" in result.stdout
    assert [c for c in _calls(stubs) if c.startswith("gh pr edit")] == [
        "gh pr edit 390 --base main",
        "gh pr edit 392 --base main",
    ]


def test_stacked_child_enumeration_failure_fails_open(tmp_path: Path):
    stubs = _make_stubs(
        tmp_path,
        merge_exit=0,
        pr_state="MERGED",
        stacked_children=[382],
        pr_list_ok=False,
    )
    result = _run(_primary_repo(tmp_path), stubs, "42", "stacked-parent")
    assert result.returncode == 0, result.stderr
    assert "GH_PR_MERGE_STACKED_RETARGET: skipped" in result.stdout
    calls = _calls(stubs)
    assert not any(c.startswith("gh pr edit") for c in calls)
    assert any(c.startswith("gh pr merge") for c in calls), "enumeration failure must not block"


def test_default_branch_failure_skips_all_stacked_edits(tmp_path: Path):
    stubs = _make_stubs(
        tmp_path,
        merge_exit=0,
        pr_state="MERGED",
        stacked_children=[382],
        default_branch_ok=False,
    )
    result = _run(_primary_repo(tmp_path), stubs, "42", "stacked-parent")
    assert result.returncode == 0, result.stderr
    assert "GH_PR_MERGE_STACKED_RETARGET: skipped" in result.stdout
    calls = _calls(stubs)
    assert not any(c.startswith("gh pr edit") for c in calls)
    assert any(c.startswith("gh pr merge") for c in calls), "metadata failure must not block"


def test_child_already_based_on_default_branch_skips_redundant_edit(tmp_path: Path):
    # The list is filtered to children based on BRANCH. If BRANCH is the resolved
    # default already, every listed child is a no-op and must not consume an edit.
    stubs = _make_stubs(
        tmp_path,
        merge_exit=0,
        pr_state="MERGED",
        stacked_children=[382],
        default_branch="stacked-parent",
    )
    result = _run(_primary_repo(tmp_path), stubs, "42", "stacked-parent")
    assert result.returncode == 0, result.stderr
    assert "GH_PR_MERGE_STACKED_RETARGET: 0" in result.stdout
    assert not any(c.startswith("gh pr edit") for c in _calls(stubs))


def test_one_stacked_edit_failure_warns_and_continues(tmp_path: Path):
    stubs = _make_stubs(
        tmp_path,
        merge_exit=0,
        pr_state="MERGED",
        stacked_children=[382, 390],
        pr_edit_failures=[382],
    )
    result = _run(_primary_repo(tmp_path), stubs, "42", "stacked-parent")
    assert result.returncode == 0, result.stderr
    assert "warning: failed to retarget stacked child PR #382" in result.stderr
    assert "GH_PR_MERGE_STACKED_RETARGET: 1 390" in result.stdout
    assert [c for c in _calls(stubs) if c.startswith("gh pr edit")] == [
        "gh pr edit 382 --base main",
        "gh pr edit 390 --base main",
    ]


# --- Already stale at invocation (issue #810) -------------------------------
#
# The #767 guard above compares the base at the START of the required-check
# wait to the base at the END. A base that was ALREADY behind when the helper
# was invoked passes it clean, because nothing moves during the window being
# watched:
#
#   stale at invocation, static during wait   -> no movement seen -> merged
#   current at invocation, moves during wait  -> movement seen    -> exit 6
#
# Between them the two cases cover everything, and only the second was checked.
# Observed live: a PR merged one commit behind its base while the helper
# printed GH_PR_MERGE_BASE_MOVED: 0.


def test_already_stale_base_clean_stops_before_any_wait(tmp_path: Path):
    """The mirror of #767, and it stops BEFORE the check wait.

    Refusing early matters beyond correctness: the whole cost of this class is
    the wait, so a branch that cannot legally merge should not spend nine
    minutes discovering that.
    """
    stubs = _make_stubs(
        tmp_path,
        pr_state="OPEN",
        required_contexts=[WOODPECKER],
        check_rollup=[[(WOODPECKER, "SUCCESS")]],
        base_tips=[BASE_TIP_OLD, BASE_TIP_OLD],
        ancestors_in_head=[],  # HEAD contains neither base tip: already behind
    )
    result = _run(_linked_worktree(tmp_path), stubs, "42", "issue-810-fix")
    assert result.returncode == 6, result.stderr
    assert f"GH_PR_MERGE_BASE_STALE: {BASE_TIP_OLD}" in result.stdout
    assert "ALREADY behind" in result.stderr
    assert "git merge origin/main" in result.stderr
    assert "--allow-base-move" in result.stderr
    calls = _calls(stubs)
    assert not any(c.startswith("gh pr merge") for c in calls), "PR must be untouched"
    assert not any("statusCheckRollup" in c for c in calls), (
        "the refusal must precede the required-check wait - the wait is the "
        "expensive part and this branch cannot merge regardless of its result"
    )


def test_already_stale_base_is_overridable_like_a_base_move(tmp_path: Path):
    """Same override as #767's, deliberately: it is the same judgement call,
    and a second flag for the same decision is a second thing to remember."""
    stubs = _make_stubs(
        tmp_path,
        merge_exit=0,
        pr_state="MERGED",
        required_contexts=[WOODPECKER],
        check_rollup=[[(WOODPECKER, "SUCCESS")]],
        base_tips=[BASE_TIP_OLD, BASE_TIP_OLD],
        ancestors_in_head=[],
    )
    result = _run(
        _linked_worktree(tmp_path), stubs, "--allow-base-move", "42", "issue-810-fix"
    )
    assert result.returncode == 0, result.stderr
    assert "override consumed" in result.stderr
    assert any(c.startswith("gh pr merge") for c in _calls(stubs))


def test_admin_still_bypasses_the_stale_check(tmp_path: Path):
    """--admin is a conscious owner override of protection and already skips
    the wait and the movement guard; it must skip this one too, or the
    break-glass would be blocked by a check it is meant to override."""
    stubs = _make_stubs(
        tmp_path,
        merge_exit=0,
        pr_state="MERGED",
        required_contexts=[WOODPECKER],
        check_rollup=[[(WOODPECKER, "FAILURE")]],
        base_tips=[BASE_TIP_OLD, BASE_TIP_OLD],
        ancestors_in_head=[],
    )
    result = _run(_linked_worktree(tmp_path), stubs, "--admin", "42", "issue-810-fix")
    assert result.returncode == 0, result.stderr
    assert "GH_PR_MERGE_BASE_STALE" not in result.stdout


def test_unreadable_base_tip_still_fails_open(tmp_path: Path):
    """Fail-open is the standing posture for this guard family: a merge tool
    that refuses because it could not READ something is worse than the race it
    is guarding. `base_tips=None` leaves the rev-parse unmatched, so the tip is
    empty and the check must not fire on an absence."""
    stubs = _make_stubs(
        tmp_path,
        merge_exit=0,
        pr_state="MERGED",
        required_contexts=[WOODPECKER],
        check_rollup=[[(WOODPECKER, "SUCCESS")]],
        ancestors_in_head=[],
    )
    result = _run(_linked_worktree(tmp_path), stubs, "42", "issue-810-fix")
    assert result.returncode == 0, result.stderr
    assert "GH_PR_MERGE_BASE_STALE: 0" in result.stdout
    assert any(c.startswith("gh pr merge") for c in _calls(stubs))


# --------------------------------------------------------------------------
# Issue #852: cleanup completeness is reported as its own marker.
#
# `MERGE_EXIT=0` answers "did the merge happen", never "did the merge
# complete". #851 closed the one KNOWN cause of an incomplete cleanup; it gave
# nobody a way to notice a different one. Until this marker the delete's result
# was discarded by `|| true` and printed nothing, so a second cause would have
# been found the way the first was - by accident.
#
# These pin the marker's VALUES and, separately, that it never moves the exit
# code. The second is the load-bearing half: `/flow:auto` Step 6 trusts the
# exit code alone, so a cleanup warning that flipped it would turn every
# successful merge with a leftover branch into a failed run.
# --------------------------------------------------------------------------


def test_cleanup_marker_reports_ok_when_the_delete_succeeds(tmp_path: Path):
    stubs = _make_stubs(
        tmp_path, merge_exit=0, pr_state="MERGED", remote_branch_after_merge="present"
    )
    result = _run(_linked_worktree(tmp_path), stubs, "42", "issue-852-fix")
    assert result.returncode == 0, result.stderr
    assert "GH_PR_MERGE_CLEANUP: ok" in result.stdout


def test_cleanup_marker_reports_ok_when_the_branch_was_already_gone(tmp_path: Path):
    """Definitive absence needs no delete, and is not an incomplete cleanup.

    Guards the `rc == 2` short-circuit: reporting anything but `ok` here would
    make the ordinary primary-repo path (where `--delete-branch` already
    removed the branch) look permanently broken.
    """
    stubs = _make_stubs(
        tmp_path, merge_exit=0, pr_state="MERGED", remote_branch_after_merge="absent"
    )
    result = _run(_linked_worktree(tmp_path), stubs, "42", "issue-852-fix")
    assert result.returncode == 0, result.stderr
    assert "GH_PR_MERGE_CLEANUP: ok" in result.stdout
    calls = _calls(stubs)
    assert not any("push origin --delete" in c for c in calls), calls


def test_cleanup_marker_reports_incomplete_when_the_branch_survives(tmp_path: Path):
    """The case #852 exists for: merged, cleanup did not finish, exit still 0."""
    stubs = _make_stubs(
        tmp_path,
        merge_exit=0,
        pr_state="MERGED",
        remote_branch_after_merge="present",
        push_delete_ok=False,
        remote_branch_on_recheck="present",
    )
    result = _run(_linked_worktree(tmp_path), stubs, "42", "issue-852-fix")
    assert result.returncode == 0, (
        "a leftover branch must NOT fail the run - the merge landed, and "
        "/flow:auto Step 6 reads this exit code alone"
    )
    assert "GH_PR_MERGE_CLEANUP: incomplete" in result.stdout
    assert "STILL" in result.stderr and "issue-852-fix" in result.stderr


def test_a_delete_that_lost_a_race_is_ok_not_incomplete(tmp_path: Path):
    """A failed push whose branch is definitively GONE is a completed cleanup.

    One of the ways `push --delete` fails is racing something that deleted the
    branch first. Reading the push's exit code as the answer would report that
    as `incomplete` and send someone to delete a branch that is not there -
    which is why the failure path re-asks the remote instead of inferring.
    """
    stubs = _make_stubs(
        tmp_path,
        merge_exit=0,
        pr_state="MERGED",
        remote_branch_after_merge="present",
        push_delete_ok=False,
        remote_branch_on_recheck="absent",
    )
    result = _run(_linked_worktree(tmp_path), stubs, "42", "issue-852-fix")
    assert result.returncode == 0, result.stderr
    assert "GH_PR_MERGE_CLEANUP: ok" in result.stdout
    assert "GH_PR_MERGE_CLEANUP: incomplete" not in result.stdout


def test_cleanup_marker_reports_unknown_when_the_remote_cannot_be_read(tmp_path: Path):
    """Third outcome, kept separate from both others for the #848 reason.

    `unknown` is not `incomplete` (we did not observe a leftover branch) and it
    is emphatically not `ok` (we did not observe an absent one). Collapsing it
    either way is the mistake the surrounding code's own comment forbids.
    """
    stubs = _make_stubs(
        tmp_path,
        merge_exit=0,
        pr_state="MERGED",
        remote_branch_after_merge="present",
        push_delete_ok=False,
        remote_branch_on_recheck="unreachable",
    )
    result = _run(_linked_worktree(tmp_path), stubs, "42", "issue-852-fix")
    assert result.returncode == 0, result.stderr
    assert "GH_PR_MERGE_CLEANUP: unknown" in result.stdout
    assert "could NOT be established" in result.stderr


def test_the_cleanup_marker_never_collides_with_the_completeness_marker(tmp_path: Path):
    """Two different questions, two different marker names.

    `GH_PR_MERGE_COMPLETENESS` already means "did the landed squash touch only
    paths in the PR's file list". A caller grepping for one must not match the
    other, so this pins that both appear and that neither name is a prefix
    match for the other's line.
    """
    stubs = _make_stubs(
        tmp_path, merge_exit=0, pr_state="MERGED", remote_branch_after_merge="present"
    )
    result = _run(_linked_worktree(tmp_path), stubs, "42", "issue-852-fix")
    assert result.returncode == 0, result.stderr
    lines = result.stdout.splitlines()
    cleanup = [ln for ln in lines if ln.startswith("GH_PR_MERGE_CLEANUP:")]
    completeness = [ln for ln in lines if ln.startswith("GH_PR_MERGE_COMPLETENESS:")]
    assert len(cleanup) == 1, lines
    assert len(completeness) == 1, lines


# --------------------------------------------------------------------------
# Issue #916: record the landed commit BEFORE destroying the evidence.
# --------------------------------------------------------------------------

#: The stub's answer for `rev-parse --verify --quiet refs/heads/<branch>`.
BRANCH_HEAD = "a1b2c3d4e5f60718293a4b5c6d7e8f9012345678"


def test_the_landed_commit_is_recorded_before_the_remote_ref_is_deleted(
    tmp_path: Path,
):
    """Ordering IS the property, so it is asserted as ordering.

    `worktree-remove.sh`'s unpushed check asks `git log HEAD --not --remotes`.
    A squash rewrites the branch onto main under a different sha, so its commits
    are ancestors of nothing and the verdict rests entirely on
    `refs/remotes/origin/<branch>` surviving - which the delete below removes.
    Offline git then holds no evidence at all, which is why the record has to be
    written by the one caller that both knows the branch landed and destroys the
    proof, and why it has to happen FIRST.

    A record written after the delete would still be correct, but a merge that
    died between the two would leave the ref gone and no record - the exact
    state #916 is about.
    """
    stubs = _make_stubs(
        tmp_path, merge_exit=0, pr_state="MERGED", remote_branch_after_merge="present"
    )
    result = _run(_linked_worktree(tmp_path), stubs, "42", "issue-916-fix")
    assert result.returncode == 0, result.stderr

    calls = _calls(stubs)
    record = next(
        (i for i, c in enumerate(calls) if "cpp-merged-head" in c), None
    )
    delete = next(
        (i for i, c in enumerate(calls) if c == "git push origin --delete issue-916-fix"),
        None,
    )
    assert record is not None, f"the landed commit was never recorded:\n{calls}"
    assert delete is not None, f"the remote ref was never deleted:\n{calls}"
    assert record < delete, (
        "the record must be written BEFORE the delete - after it, a merge that "
        f"dies between the two leaves neither ref nor record:\n{calls}"
    )
    assert BRANCH_HEAD in calls[record], (
        f"the record must name the branch tip, not a placeholder:\n{calls[record]}"
    )


def test_no_record_is_written_when_the_pr_head_cannot_be_read(tmp_path: Path):
    """Fails open: an unreadable PR head writes nothing and never fails the merge.

    A missing record is not a hazard - the reader falls through to today's
    refusal, which is the safe direction. A WRONG record would be, which is why
    nothing is written rather than something approximate.
    """
    stubs = _make_stubs(
        tmp_path,
        merge_exit=0,
        pr_state="MERGED",
        remote_branch_after_merge="present",
        pr_head_oid="",
    )
    result = _run(_linked_worktree(tmp_path), stubs, "42", "issue-916-fix")
    assert result.returncode == 0, result.stderr
    assert not any("cpp-merged-head" in c for c in _calls(stubs)), (
        "a record was written from an unreadable PR head"
    )


def test_the_record_names_the_pr_head_not_the_local_tip(tmp_path: Path):
    """Cross-model review on #916, HIGH: the first cut recorded the LOCAL tip.

    `MERGED` proves the PR's remote head landed. The local branch can be ahead
    of it - a commit made after the push, or one landing while the merge waited
    on checks. Recording the local tip marks that unmerged commit as landed;
    `worktree-remove.sh` then finds an exact HEAD match, says `landed`, and
    deletes the worktree holding the only copy of that work - the #899
    data-loss path, reopened by the fix for its false refusal.

    The stub answers the PR head with a DIFFERENT oid from anything a local
    `rev-parse` would say; the record must carry that one.
    """
    pr_head = "feedfacefeedfacefeedfacefeedfacefeedface"
    stubs = _make_stubs(
        tmp_path,
        merge_exit=0,
        pr_state="MERGED",
        remote_branch_after_merge="present",
        pr_head_oid=pr_head,
    )
    result = _run(_linked_worktree(tmp_path), stubs, "42", "issue-916-fix")
    assert result.returncode == 0, result.stderr
    record = [c for c in _calls(stubs) if "cpp-merged-head" in c]
    assert record, "the landed commit was never recorded"
    assert pr_head in record[0], (
        f"the record must name the PR's merged head, not the local tip:\n{record[0]}"
    )
    assert "10ca1710ca1710ca1710ca1710ca1710ca1710ca" not in record[0], (
        f"the LOCAL tip was recorded - an unpushed commit would read as landed:\n{record[0]}"
    )


def test_no_record_is_written_when_the_pr_head_is_another_branch(tmp_path: Path):
    """Identity: a wrong PR number must record nothing, not a foreign oid.

    The record is keyed under THIS branch's name. If the PR's head branch is
    some other branch, its oid says nothing about this one, and writing it here
    would let a same-named local commit read as landed.
    """
    stubs = _make_stubs(
        tmp_path,
        merge_exit=0,
        pr_state="MERGED",
        remote_branch_after_merge="present",
        pr_head_ref_name="some-other-branch",
    )
    result = _run(_linked_worktree(tmp_path), stubs, "42", "issue-916-fix")
    assert result.returncode == 0, result.stderr
    assert not any("cpp-merged-head" in c for c in _calls(stubs)), (
        "a record was written for a PR whose head is a different branch"
    )


# --------------------------------------------------------------------------- #
# A keyword in a markdown HEADING, with the reference opening the paragraph
# below it (issue #1191).
#
# The pattern always tolerated a newline between the keyword and the reference;
# the scan handed it one LINE at a time, so it could never see both halves.
# Measured on the real body from cooneycw/kyle PR #1313: line-by-line scanning
# yields ZERO matches, the identical pattern over the whole text matches.
#
# This shape is the highest-risk one precisely because it is the most idiomatic
# way to write a disclaimer - and the disclaiming sentence is what performed the
# closure.
# --------------------------------------------------------------------------- #
def test_keyword_in_markdown_heading_with_reference_below_refuses(tmp_path: Path):
    # Reconstructed from the real cooneycw/kyle PR #1313 body rather than
    # invented: nobody designed this text to be caught, which is the point.
    body = (
        "Refs #99. This PR uses a non-closing reference throughout.\n"
        "\n"
        "## What this does NOT close\n"
        "\n"
        "#99's remaining criteria are **observations**, and they are\n"
        "consolidated as a follow-up.\n"
    )
    stubs = _make_stubs(
        tmp_path,
        pr_state="OPEN",
        pr_title="docs: consolidate the remaining criteria",
        pr_body=body,
    )
    result = _run(_linked_worktree(tmp_path), stubs, "42", "issue-1191-heading")
    assert result.returncode == 5, result.stderr
    assert "CLEAN STOP" in result.stderr
    assert "#99" in result.stderr
    merge_calls = [c for c in _calls(stubs) if c.startswith("gh pr merge")]
    assert merge_calls == [], "the heading stop must leave the PR untouched"


def test_keyword_in_heading_stops_ONCE_not_twice(tmp_path: Path):
    """One construction, one CLEAN STOP, ONE override - verified through BOTH.

    This text is negated AND its reference carries a possessive, so before issue
    #1191 made it visible neither guard could see it, and with the possessive
    tested first BOTH would fire: refused at 5, operator consciously passes
    --allow-negated-close, refused again at 7 for the same sentence. The file's
    own header forbids that, and test_negated_close_override_flag_bypasses_guard
    already pins the single-line form of the same invariant.

    The first half alone would NOT establish the claim in this test's name - it
    only shows the first refusal. The override half is what proves there is one
    decision and not two (counter-model review).
    """
    body = "## What this does NOT close\n\n#99's criteria are observations.\n"
    # Two independent stub roots: the refusal half and the override half must not
    # share call logs, or the second assertion could read the first run's output.
    (tmp_path / "a").mkdir()
    (tmp_path / "b").mkdir()

    refusing = _make_stubs(
        tmp_path / "a",
        pr_state="OPEN",
        pr_title="docs: consolidate the remaining criteria",
        pr_body=body,
    )
    first = _run(_linked_worktree(tmp_path / "a"), refusing, "42", "issue-1191-order")
    assert first.returncode == 5, (
        f"expected the negated guard (5), not the incidental guard (7): {first.stderr}"
    )
    assert "issue #726" in first.stderr

    merging = _make_stubs(
        tmp_path / "b",
        merge_exit=0,
        pr_state="MERGED",
        pr_title="docs: consolidate the remaining criteria",
        pr_body=body,
    )
    second = _run(
        _linked_worktree(tmp_path / "b"),
        merging,
        "--allow-negated-close",
        "42",
        "issue-1191-order",
    )
    assert second.returncode == 0, (
        f"one override must carry the whole decision, not just the first guard: {second.stderr}"
    )
    assert "override consumed: --allow-negated-close bypassed" in second.stderr
    assert "GH_PR_MERGE_INCIDENTAL_CLOSE" not in second.stderr, (
        "the incidental guard must not re-refuse a negation the sibling guard owns"
    )
    assert any(c.startswith("gh pr merge") for c in _calls(merging))


def test_a_directive_followed_by_an_unrelated_slash_paragraph_still_merges(tmp_path: Path):
    """The classifier's window must stay IMMEDIATE (counter-model review, #1191).

    Once the match span could cross a newline the suffix window could too, and
    `_is_incidental_close_match` tests it with a line-oriented grep anchored on
    `^`. Measured: a legitimate directive followed by a paragraph opening
    "/api ..." was read as a slash-compound modifier and refused at exit 7 -
    a merge blocked by a neighbouring paragraph the match does not own.
    """
    body = "Closes #99\n\n/api now returns the consolidated payload.\n"
    stubs = _make_stubs(
        tmp_path,
        merge_exit=0,
        pr_state="MERGED",
        pr_title="feat: consolidate the payload",
        pr_body=body,
    )
    result = _run(_linked_worktree(tmp_path), stubs, "42", "issue-1191-suffix")
    assert result.returncode == 0, result.stderr
    assert "GH_PR_MERGE_INCIDENTAL_CLOSE" not in result.stderr
    assert any(c.startswith("gh pr merge") for c in _calls(stubs))


def test_a_keyword_separated_from_the_reference_by_WORDS_still_merges(tmp_path: Path):
    """THE BOUND on the widening, and the case that keeps issue #772 honest.

    The span now crosses WHITESPACE, not prose. A keyword in a heading whose
    paragraph mentions the reference several words later is not the proximity
    shape GitHub acts on, and must still merge - otherwise this fix would be
    re-introducing the over-broad guard #772 was filed to narrow.
    """
    body = (
        "Refs #99.\n"
        "\n"
        "## What this does not close\n"
        "\n"
        "The remaining criteria for #99 are tracked separately.\n"
    )
    stubs = _make_stubs(
        tmp_path,
        merge_exit=0,
        pr_state="MERGED",
        pr_title="docs: consolidate the remaining criteria",
        pr_body=body,
    )
    result = _run(_linked_worktree(tmp_path), stubs, "42", "issue-1191-bound")
    assert result.returncode == 0, result.stderr
    assert any(c.startswith("gh pr merge") for c in _calls(stubs))


# --- Issue #1262 --------------------------------------------------------------
# Each test below was run against 47ddc6c (pre-fix) and FAILED there; the PR
# body records every red and green result.

_MANY = [f"src/f{i:03d}.py" for i in range(150)]


def test_completeness_reads_EVERY_file_of_a_PR_over_100_files(tmp_path: Path):
    """Item 4: `gh pr view --json files` stops at 100, so a 150-file PR's
    landed paths 101-150 read as OUTSIDE its own file list - a false violation."""
    stubs = _make_stubs(
        tmp_path, merge_exit=0, pr_state="MERGED", merge_commit="abc1234def",
        pr_files=_MANY, landed_paths=_MANY,
    )
    result = _run(_linked_worktree(tmp_path), stubs, "42", "issue-1262-fix")
    assert result.returncode == 0, result.stderr
    assert "GH_PR_MERGE_COMPLETENESS: ok" in result.stdout, result.stdout + result.stderr


def test_a_SHORT_file_listing_is_skipped_never_a_violation(tmp_path: Path):
    """The other verdict: a listing shorter than changedFiles is an incomplete
    population, and an incomplete population cannot convict a landed path."""
    stubs = _make_stubs(
        tmp_path, merge_exit=0, pr_state="MERGED", merge_commit="abc1234def",
        pr_files=_MANY, api_files=_MANY[:90], changed_files=150, landed_paths=_MANY,
    )
    result = _run(_linked_worktree(tmp_path), stubs, "42", "issue-1262-fix")
    assert result.returncode == 0, result.stderr
    assert "GH_PR_MERGE_COMPLETENESS: skipped (file list incomplete: 90 of 150)" in result.stdout


def test_a_real_violation_on_a_large_PR_is_still_reported(tmp_path: Path):
    stubs = _make_stubs(
        tmp_path, merge_exit=0, pr_state="MERGED", merge_commit="abc1234def",
        pr_files=_MANY, landed_paths=[*_MANY, "ui/rogue.js"],
    )
    result = _run(_linked_worktree(tmp_path), stubs, "42", "issue-1262-fix")
    assert "GH_PR_MERGE_COMPLETENESS: violation" in result.stdout
    assert "ui/rogue.js" in result.stderr
    assert "src/f149.py" not in result.stderr


def test_an_ALREADY_MERGED_PR_is_reported_not_sent_round_the_stale_loop(tmp_path: Path):
    """Item 5: a squash guarantees the branch never contains the commit that
    carries its own work, so BASE_STALE fired forever on a merged PR and told
    the caller to merge main and re-gate."""
    stubs = _make_stubs(
        tmp_path, pr_state="MERGED", pr_state_before="MERGED",
        required_contexts=[WOODPECKER], check_rollup=[[(WOODPECKER, "SUCCESS")]],
        base_tips=[BASE_TIP_OLD, BASE_TIP_OLD], ancestors_in_head=[],
    )
    result = _run(_linked_worktree(tmp_path), stubs, "42", "issue-1262-fix")
    assert result.returncode == 0, result.stdout + result.stderr
    assert "GH_PR_MERGE_ALREADY_MERGED: 42" in result.stdout
    assert "GH_PR_MERGE_BASE_STALE" not in result.stdout
    assert "git merge origin/main" not in result.stderr
    calls = _calls(stubs)
    assert not any(c.startswith("gh pr merge") for c in calls)
    assert "merged" in result.stdout


def test_an_OPEN_stale_PR_still_clean_stops(tmp_path: Path):
    """The other verdict of item 5: only a MERGED state short-circuits."""
    stubs = _make_stubs(
        tmp_path, pr_state="OPEN", pr_state_before="OPEN",
        required_contexts=[WOODPECKER], check_rollup=[[(WOODPECKER, "SUCCESS")]],
        base_tips=[BASE_TIP_OLD, BASE_TIP_OLD], ancestors_in_head=[],
    )
    result = _run(_linked_worktree(tmp_path), stubs, "42", "issue-1262-fix")
    assert result.returncode == 6
    assert "GH_PR_MERGE_ALREADY_MERGED" not in result.stdout


def test_BASE_STALE_names_the_directory_and_both_shas_it_compared(tmp_path: Path):
    """Item 9: invoked from the wrong checkout, the refusal described that
    checkout's HEAD as if it were the PR branch's, and named neither."""
    stubs = _make_stubs(
        tmp_path, pr_state="OPEN",
        required_contexts=[WOODPECKER], check_rollup=[[(WOODPECKER, "SUCCESS")]],
        base_tips=[BASE_TIP_OLD, BASE_TIP_OLD], ancestors_in_head=[],
        head_sha="c0ffee0000000000000000000000000000c0ffee",
    )
    wt = _linked_worktree(tmp_path)
    result = _run(wt, stubs, "42", "issue-1262-fix")
    assert result.returncode == 6
    assert str(wt) in result.stderr
    assert "c0ffee0000000000000000000000000000c0ffee" in result.stderr
    assert BASE_TIP_OLD in result.stderr


def test_a_worktree_holding_the_PR_branch_at_ANOTHER_sha_stops_the_merge(tmp_path: Path):
    """Item 6: BEHIND + green read as abandoned while a session held the branch
    one merge ahead, mid-finish. Merging lands the stale head."""
    stubs = _make_stubs(
        tmp_path, pr_state="MERGED",
        pr_head_ref_name="issue-1262-fix",
        pr_head_oid="a1b2c3d4e5f60718293a4b5c6d7e8f9012345678",
        sibling_worktree_branch="issue-1262-fix",
        sibling_worktree_head="45d2c88000000000000000000000000000000000",
    )
    result = _run(_linked_worktree(tmp_path), stubs, "42", "issue-1262-fix")
    assert result.returncode == 9, result.stdout + result.stderr
    assert "GH_PR_MERGE_LOCAL_DIVERGENCE:" in result.stdout
    assert "45d2c88000000000000000000000000000000000" in result.stderr
    assert f"{tmp_path}/sibling-wt" in result.stderr
    assert "--allow-local-divergence" in result.stderr
    assert not any(c.startswith("gh pr merge") for c in _calls(stubs))
    # #1848: flow/auto.md relays this line instead of restating the exit; the
    # remedy must be in the helper's own output.
    assert "Push it, or discard it, then re-run the merge." in result.stderr


def test_a_worktree_AT_the_PR_head_does_not_stop_it(tmp_path: Path):
    stubs = _make_stubs(
        tmp_path, pr_state="MERGED",
        pr_head_ref_name="issue-1262-fix",
        pr_head_oid="a1b2c3d4e5f60718293a4b5c6d7e8f9012345678",
        sibling_worktree_branch="issue-1262-fix",
        sibling_worktree_head="a1b2c3d4e5f60718293a4b5c6d7e8f9012345678",
    )
    result = _run(_linked_worktree(tmp_path), stubs, "42", "issue-1262-fix")
    assert result.returncode == 0, result.stderr
    assert "GH_PR_MERGE_LOCAL_DIVERGENCE: 0" in result.stdout


def test_local_divergence_is_overridable(tmp_path: Path):
    stubs = _make_stubs(
        tmp_path, pr_state="MERGED",
        pr_head_ref_name="issue-1262-fix",
        pr_head_oid="a1b2c3d4e5f60718293a4b5c6d7e8f9012345678",
        sibling_worktree_branch="issue-1262-fix",
        sibling_worktree_head="45d2c88000000000000000000000000000000000",
    )
    result = _run(_linked_worktree(tmp_path), stubs, "42", "issue-1262-fix",
                  "--allow-local-divergence")
    assert result.returncode == 0, result.stderr
    assert "override consumed: --allow-local-divergence" in result.stderr


# --- Issue #1262, counter-model review findings -------------------------------

_MERGED_HEAD = "a1b2c3d4e5f60718293a4b5c6d7e8f9012345678"


def test_an_already_merged_PR_never_deletes_a_branch_that_MOVED_since(tmp_path: Path):
    """HIGH: the already-merged path can run long after the merge; a branch
    pushed to or recreated since then is someone's newer work."""
    stubs = _make_stubs(
        tmp_path, pr_state="MERGED", pr_state_before="MERGED",
        pr_head_ref_name="issue-1262-fix", pr_head_oid=_MERGED_HEAD,
        remote_branch_after_merge="present",
        remote_branch_tip="f00df00df00df00df00df00df00df00df00df00d",
    )
    result = _run(_linked_worktree(tmp_path), stubs, "42", "issue-1262-fix")
    assert result.returncode == 0, result.stderr
    assert "GH_PR_MERGE_CLEANUP: preserved" in result.stdout
    assert not any("push origin --delete" in c for c in _calls(stubs))


def test_an_already_merged_PR_deletes_its_branch_AT_the_merged_head_under_a_lease(tmp_path: Path):
    stubs = _make_stubs(
        tmp_path, pr_state="MERGED", pr_state_before="MERGED",
        pr_head_ref_name="issue-1262-fix", pr_head_oid=_MERGED_HEAD,
        remote_branch_after_merge="present", remote_branch_tip=_MERGED_HEAD,
    )
    result = _run(_linked_worktree(tmp_path), stubs, "42", "issue-1262-fix")
    assert "GH_PR_MERGE_CLEANUP: ok" in result.stdout, result.stdout + result.stderr
    deletes = [c for c in _calls(stubs) if "push origin --delete" in c]
    assert deletes and f"--force-with-lease=refs/heads/issue-1262-fix:{_MERGED_HEAD}" in deletes[0]


def test_an_already_merged_PR_with_an_UNREADABLE_tip_deletes_nothing(tmp_path: Path):
    stubs = _make_stubs(
        tmp_path, pr_state="MERGED", pr_state_before="MERGED",
        pr_head_ref_name="issue-1262-fix", pr_head_oid=_MERGED_HEAD,
        remote_branch_after_merge="unreachable",
    )
    result = _run(_linked_worktree(tmp_path), stubs, "42", "issue-1262-fix")
    assert "GH_PR_MERGE_CLEANUP: unknown" in result.stdout
    assert not any("push origin --delete" in c for c in _calls(stubs))


def test_an_UNREADABLE_worktree_list_is_skipped_never_a_clean_zero(tmp_path: Path):
    stubs = _make_stubs(tmp_path, pr_state="MERGED", worktree_list_ok=False)
    result = _run(_linked_worktree(tmp_path), stubs, "42", "issue-1262-fix")
    assert "GH_PR_MERGE_LOCAL_DIVERGENCE: skipped (worktree list unreadable)" in result.stdout
    assert "GH_PR_MERGE_LOCAL_DIVERGENCE: 0" not in result.stdout


def test_a_FORK_PRs_same_named_local_branch_is_not_divergence(tmp_path: Path):
    stubs = _make_stubs(
        tmp_path, pr_state="MERGED", is_cross_repository=True,
        pr_head_ref_name="feature", pr_head_oid=_MERGED_HEAD,
        sibling_worktree_branch="feature",
        sibling_worktree_head="45d2c88000000000000000000000000000000000",
    )
    result = _run(_linked_worktree(tmp_path), stubs, "42", "feature")
    assert result.returncode == 0, result.stderr
    assert "GH_PR_MERGE_LOCAL_DIVERGENCE: skipped (fork PR" in result.stdout


def test_an_already_merged_PR_never_deletes_a_DIFFERENT_branch_at_the_same_commit(tmp_path: Path):
    """Counter-model review pass 2: a matching tip is not a matching identity."""
    stubs = _make_stubs(
        tmp_path, pr_state="MERGED", pr_state_before="MERGED",
        pr_head_ref_name="issue-1262-fix", pr_head_oid=_MERGED_HEAD,
        remote_branch_after_merge="present", remote_branch_tip=_MERGED_HEAD,
    )
    result = _run(_linked_worktree(tmp_path), stubs, "42", "someone-elses-branch")
    assert "GH_PR_MERGE_CLEANUP: unknown" in result.stdout, result.stdout + result.stderr
    assert not any("push origin --delete" in c for c in _calls(stubs))


def test_UNREADABLE_fork_metadata_skips_the_divergence_check(tmp_path: Path):
    stubs = _make_stubs(
        tmp_path, pr_state="MERGED",
        pr_head_ref_name="feature", pr_head_oid=_MERGED_HEAD,
        sibling_worktree_branch="feature",
        sibling_worktree_head="45d2c88000000000000000000000000000000000",
    )
    # Break only the isCrossRepository answer: rewrite the stub's line for it.
    gh = Path(stubs["GH_PR_MERGE_GH"])
    gh.write_text(gh.read_text().replace('echo "false"', 'exit 1'))
    result = _run(_linked_worktree(tmp_path), stubs, "42", "feature")
    assert result.returncode == 0, result.stderr
    assert "GH_PR_MERGE_LOCAL_DIVERGENCE: skipped (isCrossRepository unreadable)" in result.stdout


# --- Issue #1300: waits that can say "still running", and a base re-read at squash ---
# Each test below was run against 830ef9d (pre-fix) and FAILED there; the PR body
# records every red and green result. Deadline tests use a stub CLOCK that advances
# a fixed step per read - never wall-clock sleeps (#1311).


def _stub_clock(tmp_path: Path, step: int = 100) -> str:
    """A clock that starts at 1000 and advances `step` seconds on every read."""
    ctr = tmp_path / "clock_ctr"
    clock = tmp_path / "bin" / "clock"
    _write_stub(
        clock,
        f'n=$(cat "{ctr}" 2>/dev/null || echo 0); echo $(( n + 1 )) > "{ctr}"\n'
        f"echo $(( 1000 + n * {step} ))\n",
    )
    return str(clock)


def test_an_EXPIRED_required_wait_is_exit_10_and_says_still_running(tmp_path: Path):
    """Pre-fix: exit 1, the same code as a red check, and "never reported" for a
    pipeline that was visibly running."""
    stubs = _make_stubs(
        tmp_path, pr_state="OPEN", required_contexts=[WOODPECKER],
        check_rollup=[[(WOODPECKER, "PENDING")]],
    )
    result = _run(_linked_worktree(tmp_path), stubs, "42", "issue-1300-fix")
    assert result.returncode == 10, result.stdout + result.stderr
    assert "GH_PR_MERGE_CI_WAIT: expired" in result.stdout
    assert "still running" in result.stderr and WOODPECKER in result.stderr
    assert "never reported" not in result.stderr
    assert not any(c.startswith("gh pr merge") for c in _calls(stubs))


def test_an_expired_wait_names_a_NEVER_POSTED_context_apart_from_a_running_one(tmp_path: Path):
    other = "ci/other/required"
    stubs = _make_stubs(
        tmp_path, pr_state="OPEN", required_contexts=[WOODPECKER, other],
        check_rollup=[[(WOODPECKER, "PENDING")]],
    )
    result = _run(_linked_worktree(tmp_path), stubs, "42", "issue-1300-fix")
    assert result.returncode == 10
    lines = result.stderr.splitlines()
    assert any("never posted" in ln and other in ln for ln in lines), result.stderr
    assert any("still running" in ln and WOODPECKER in ln for ln in lines), result.stderr


def test_WAIT_CI_is_a_deadline_on_the_stub_clock(tmp_path: Path):
    """--wait-ci 250 with a clock stepping 100s per read: the wait ends on the
    deadline, not on the 3-attempt budget the harness pins."""
    stubs = _make_stubs(
        tmp_path, pr_state="OPEN", required_contexts=[WOODPECKER],
        check_rollup=[[(WOODPECKER, "PENDING")]],
    )
    clock = _stub_clock(tmp_path)
    result = _run(_linked_worktree(tmp_path), stubs, "42", "issue-1300-fix", "--wait-ci=250",
                  extra_env={"GH_PR_MERGE_CLOCK": clock, "GH_PR_MERGE_CHECK_ATTEMPTS": "1"})
    assert result.returncode == 10, result.stdout + result.stderr
    assert "GH_PR_MERGE_CI_WAIT: expired (250s)" in result.stdout
    polls = sum("statusCheckRollup" in c for c in _calls(stubs))
    assert polls >= 3, f"a 250s deadline at 100s per read should poll more than once: {polls}"


def test_WAIT_CI_green_before_the_deadline_merges(tmp_path: Path):
    stubs = _make_stubs(
        tmp_path, pr_state="MERGED", required_contexts=[WOODPECKER],
        check_rollup=[[(WOODPECKER, "PENDING")], [(WOODPECKER, "SUCCESS")]],
    )
    clock = _stub_clock(tmp_path, step=10)
    result = _run(_linked_worktree(tmp_path), stubs, "42", "issue-1300-fix", "--wait-ci=600",
                  extra_env={"GH_PR_MERGE_CLOCK": clock})
    assert result.returncode == 0, result.stderr
    assert "GH_PR_MERGE_CI_WAIT: green" in result.stdout
    assert any(c.startswith("gh pr merge") for c in _calls(stubs))


def test_a_RED_required_check_is_still_exit_1_not_10(tmp_path: Path):
    stubs = _make_stubs(
        tmp_path, pr_state="OPEN", required_contexts=[WOODPECKER],
        check_rollup=[[(WOODPECKER, "FAILURE")]],
    )
    result = _run(_linked_worktree(tmp_path), stubs, "42", "issue-1300-fix")
    assert result.returncode == 1
    assert "GH_PR_MERGE_CI_WAIT: red" in result.stdout


def test_the_OBSERVED_path_still_fails_open_and_now_says_so(tmp_path: Path):
    """#610's deliberate fail-open is unchanged; it only gains a marker."""
    stubs = _make_stubs(
        tmp_path, protection_ok=False, ruleset_ok=False,
        check_rollup=[[("ci/something", "PENDING")]],
    )
    result = _run(_linked_worktree(tmp_path), stubs, "42", "issue-1300-fix")
    assert result.returncode == 0, result.stderr
    assert "GH_PR_MERGE_CI_WAIT: observed-fail-open" in result.stdout


def test_a_base_that_moves_AFTER_the_wait_and_BEFORE_the_squash_stops_it(tmp_path: Path):
    """Pre-fix: the post-wait read was the last one; a merge landing during the
    pre-squash reads was squashed over."""
    stubs = _make_stubs(
        tmp_path, pr_state="OPEN", required_contexts=[WOODPECKER],
        check_rollup=[[(WOODPECKER, "SUCCESS")]],
        base_tips=[BASE_TIP_OLD, BASE_TIP_OLD, BASE_TIP_NEW],
        ancestors_in_head=[BASE_TIP_OLD],
    )
    result = _run(_linked_worktree(tmp_path), stubs, "42", "issue-1300-fix")
    assert result.returncode == 6, result.stdout + result.stderr
    assert f"GH_PR_MERGE_BASE_AT_SQUASH: {BASE_TIP_NEW}" in result.stdout
    assert not any(c.startswith("gh pr merge") for c in _calls(stubs))


def test_an_unmoved_base_at_squash_merges(tmp_path: Path):
    stubs = _make_stubs(
        tmp_path, pr_state="MERGED", required_contexts=[WOODPECKER],
        check_rollup=[[(WOODPECKER, "SUCCESS")]],
        base_tips=[BASE_TIP_OLD], ancestors_in_head=[BASE_TIP_OLD],
    )
    result = _run(_linked_worktree(tmp_path), stubs, "42", "issue-1300-fix")
    assert result.returncode == 0, result.stderr
    assert "GH_PR_MERGE_BASE_AT_SQUASH: 0" in result.stdout


def test_the_502_retry_never_lands_a_base_the_branch_does_not_contain(tmp_path: Path):
    """R2: "Base branch was modified" used to be retried after a refetch alone,
    landing a tree nobody gated. Exactly ONE squash attempt, then exit 6."""
    stubs = _make_stubs(
        tmp_path, pr_state="OPEN", required_contexts=[WOODPECKER],
        check_rollup=[[(WOODPECKER, "SUCCESS")]],
        merge_outcomes=[(1, "GraphQL: Base branch was modified. Review and try the merge again."),
                        (0, "")],
        base_tips=[BASE_TIP_OLD, BASE_TIP_OLD, BASE_TIP_OLD, BASE_TIP_NEW],
        ancestors_in_head=[BASE_TIP_OLD],
    )
    result = _run(_linked_worktree(tmp_path), stubs, "42", "issue-1300-fix")
    assert result.returncode == 6, result.stdout + result.stderr
    merges = [c for c in _calls(stubs) if c.startswith("gh pr merge")]
    assert len(merges) == 1, merges


def test_the_502_retry_still_retries_when_the_new_base_IS_contained(tmp_path: Path):
    stubs = _make_stubs(
        tmp_path, pr_state="MERGED", required_contexts=[WOODPECKER],
        check_rollup=[[(WOODPECKER, "SUCCESS")]],
        merge_outcomes=[(1, "GraphQL: Base branch was modified. Review and try the merge again."),
                        (0, "")],
        base_tips=[BASE_TIP_OLD, BASE_TIP_OLD, BASE_TIP_OLD, BASE_TIP_NEW],
        ancestors_in_head=[BASE_TIP_OLD, BASE_TIP_NEW],
    )
    result = _run(_linked_worktree(tmp_path), stubs, "42", "issue-1300-fix")
    assert result.returncode == 0, result.stdout + result.stderr
    merges = [c for c in _calls(stubs) if c.startswith("gh pr merge")]
    assert len(merges) == 2, merges


def test_a_BARE_wait_ci_before_the_PR_number_does_not_swallow_it(tmp_path: Path):
    """Counter-model review of #1300: `--wait-ci 42 feature` consumed 42 as seconds."""
    stubs = _make_stubs(
        tmp_path, pr_state="MERGED", required_contexts=[WOODPECKER],
        check_rollup=[[(WOODPECKER, "SUCCESS")]],
    )
    result = _run(_linked_worktree(tmp_path), stubs, "--wait-ci", "42", "issue-1300-fix")
    assert result.returncode == 0, result.stdout + result.stderr
    assert any(c.startswith("gh pr merge 42") for c in _calls(stubs))


def test_an_EMPTY_observed_rollup_is_none_observed_never_green(tmp_path: Path):
    stubs = _make_stubs(tmp_path, protection_ok=False, ruleset_ok=False, check_rollup=[[]])
    result = _run(_linked_worktree(tmp_path), stubs, "42", "issue-1300-fix")
    assert result.returncode == 0, result.stderr  # the #610 fail-open is unchanged
    assert "GH_PR_MERGE_CI_WAIT: none-observed" in result.stdout
    assert "GH_PR_MERGE_CI_WAIT: green" not in result.stdout


def test_the_observed_verdict_comes_from_the_snapshot_it_classified(tmp_path: Path):
    """Counter-model review pass 2 of #1300: an empty snapshot was followed by a
    SECOND read, and a pending check appearing in it printed `green`."""
    stubs = _make_stubs(
        tmp_path, protection_ok=False, ruleset_ok=False,
        check_rollup=[[], [("ci/late", "PENDING")]],
    )
    result = _run(_linked_worktree(tmp_path), stubs, "42", "issue-1300-fix")
    assert "GH_PR_MERGE_CI_WAIT: none-observed" in result.stdout, result.stdout
    assert "GH_PR_MERGE_CI_WAIT: green" not in result.stdout


def test_negated_cross_repo_close_keyword_refuses(tmp_path: Path):
    """Issue #1412 item (a), RED pre-fix.

    `owner/repo#N` is GitHub's own cross-repo closing syntax. Before this
    fix, the keyword regex only matched a bare `#N`, so "Does not close
    cooneycw/kyle#99" matched nothing at all - the #726 guard never saw it,
    and the merge proceeded, silently closing a DIFFERENT repo's issue on
    merge despite the disclaimer (the exact #726 hazard, just invisible to
    the regex rather than defeated by negation).
    """
    stubs = _make_stubs(
        tmp_path,
        pr_state="OPEN",
        pr_title="docs: clarify follow-up scope",
        pr_body="Does not close cooneycw/kyle#99",
    )
    result = _run(_linked_worktree(tmp_path), stubs, "42", "issue-1412-fix")
    assert result.returncode == 5, result.stderr
    assert "CLEAN STOP" in result.stderr
    assert "#99" in result.stderr
    merge_calls = [c for c in _calls(stubs) if c.startswith("gh pr merge")]
    assert merge_calls == [], "negated cross-repo close must leave the PR untouched"


def test_plain_cross_repo_close_keyword_passes(tmp_path: Path):
    """A legitimate, non-negated cross-repo directive must still merge

    normally - the widened regex must not turn every cross-repo mention into
    a false refusal (issue #1412).
    """
    stubs = _make_stubs(
        tmp_path,
        merge_exit=0,
        pr_state="MERGED",
        pr_title="fix: complete issue work",
        pr_body="Closes cooneycw/kyle#99",
    )
    result = _run(_linked_worktree(tmp_path), stubs, "42", "issue-1412-fix")
    assert result.returncode == 0, result.stderr
    assert "merged" in result.stdout
    assert any(c.startswith("gh pr merge") for c in _calls(stubs))


def test_incidental_cross_repo_close_keyword_refuses(tmp_path: Path):
    """The #794 incidental guard must see a cross-repo reference too (issue

    #1412) - mirrors the existing same-repo near-miss
    (test_incidental_close_keyword_refuses_adjective_in_commit_subject),
    just with an owner/repo-qualified issue number.
    """
    subject = "Amend section 4 with the resolved cooneycw/kyle#509/terms-risk finding"
    stubs = _make_stubs(
        tmp_path,
        pr_state="OPEN",
        pr_title="docs: amend terms",
        pr_body="Summary.",
        pr_commits=[subject],
    )
    result = _run(_linked_worktree(tmp_path), stubs, "42", "issue-1412-fix")
    assert result.returncode == 7, result.stderr
    assert "CLEAN STOP" in result.stderr
    assert "#509" in result.stderr
    merge_calls = [c for c in _calls(stubs) if c.startswith("gh pr merge")]
    assert merge_calls == [], "incidental cross-repo close must leave the PR untouched"


# ---------------------------------------------------------------------------
# _report_base_advance (issue #1412 item b): names the advance and the
# remedy on an exit-6 refusal. Tested in isolation against a REAL git repo -
# unlike the rest of this file, which drives the whole script against a
# fully synthetic git/gh stub that has no real commit graph to diff. The
# existing exit-6 tests above already confirm this function is CALLED at the
# right moments; these confirm what it PRINTS.
# ---------------------------------------------------------------------------

requires_real_git = pytest.mark.skipif(
    shutil.which("git") is None, reason="git not available in this environment"
)


def _extract_shell_function(name: str) -> str:
    """Pull one function's source out of gh-pr-merge.sh, for isolated testing."""
    script = (ROOT / "scripts" / "gh-pr-merge.sh").read_text()
    match = re.search(rf"^{re.escape(name)}\(\) \{{.*?^\}}", script, re.DOTALL | re.MULTILINE)
    assert match, f"{name}() not found in gh-pr-merge.sh"
    return match.group(0)


def _call_report_base_advance(root: Path, old: str, new: str, base_branch: str) -> str:
    func_src = _extract_shell_function("_report_base_advance")
    script = f'GIT_BIN=git\n{func_src}\n_report_base_advance "{root}" "{old}" "{new}" "{base_branch}"\n'
    result = subprocess.run(["bash", "-c", script], capture_output=True, text=True)
    assert result.returncode == 0, result.stderr
    return result.stderr


def _git(cwd: Path, *args: str) -> None:
    subprocess.run(["git", "-C", str(cwd), *args], check=True, capture_output=True)


def _divergent_base_repo(tmp_path: Path, base_file: str) -> tuple[Path, str, str]:
    """A real repo: a shared commit (old), then the PR's own commit on HEAD

    (touching pr_only.txt), and a SEPARATE base-advance commit not on HEAD
    (touching ``base_file``). Returns (root, old_sha, new_sha).
    """
    root = tmp_path / "repo"
    root.mkdir()
    _git(root, "init", "--quiet")
    _git(root, "config", "user.email", "test@example.com")
    _git(root, "config", "user.name", "Test")
    (root / "shared.txt").write_text("shared\n")
    _git(root, "add", "shared.txt")
    _git(root, "commit", "--quiet", "-m", "initial")
    old = subprocess.run(
        ["git", "-C", str(root), "rev-parse", "HEAD"], capture_output=True, text=True, check=True
    ).stdout.strip()

    # The base's own advance, on a side branch (never checked out as HEAD).
    _git(root, "branch", "base-advance", old)
    _git(root, "checkout", "--quiet", "base-advance")
    (root / base_file).write_text("base change\n")
    _git(root, "add", base_file)
    _git(root, "commit", "--quiet", "-m", "sibling merge touching " + base_file)
    new = subprocess.run(
        ["git", "-C", str(root), "rev-parse", "HEAD"], capture_output=True, text=True, check=True
    ).stdout.strip()

    # HEAD (the PR's own branch) stays on the original commit plus its own change.
    _git(root, "checkout", "--quiet", old)
    (root / "pr_only.txt").write_text("pr change\n")
    _git(root, "add", "pr_only.txt")
    _git(root, "commit", "--quiet", "-m", "PR's own change")
    return root, old, new


@requires_real_git
def test_report_base_advance_names_commits_and_remedy_when_disjoint(tmp_path: Path) -> None:
    root, old, new = _divergent_base_repo(tmp_path, base_file="unrelated.txt")
    stderr = _call_report_base_advance(root, old, new, "main")
    assert f"base advanced ({old}..{new})" in stderr
    assert "1 commit(s):" in stderr
    assert "sibling merge touching unrelated.txt" in stderr
    assert "touches no file this PR changes" in stderr
    assert "touches file(s) this PR also changes" not in stderr
    assert "branch protection requires an up-to-date head - rebase and re-run:" in stderr
    assert "git fetch origin main" in stderr
    assert "git merge origin/main" in stderr


@requires_real_git
def test_report_base_advance_names_the_overlap_when_the_same_file_moved(tmp_path: Path) -> None:
    root, old, new = _divergent_base_repo(tmp_path, base_file="pr_only.txt")
    stderr = _call_report_base_advance(root, old, new, "main")
    assert f"base advanced ({old}..{new})" in stderr
    assert "touches file(s) this PR also changes (informational only, does not change the refusal):" in stderr
    assert "pr_only.txt" in stderr
    assert "touches no file this PR changes" not in stderr


def test_report_base_advance_degrades_cleanly_with_no_root(tmp_path: Path) -> None:
    """Fail-open shape (matches the rest of the guard): an unreadable root

    must still print the advance and the remedy, never crash.
    """
    stderr = _call_report_base_advance(Path("/nonexistent"), "", "deadbeef", "main")
    assert "base advanced (unknown..deadbeef)" in stderr
    assert "branch protection requires an up-to-date head" in stderr


@pytest.mark.skipif(shutil.which("jq") is None, reason="jq not installed")
@pytest.mark.parametrize("signal", [None, "", "0", "unknown", "true", "1"])
def test_coordination_signal_preserves_queue_unless_explicitly_enabled(tmp_path: Path, signal: str | None):
    stubs = _make_stubs(tmp_path, merge_exit=0, pr_state="MERGED",
                        merge_commit="a" * 40,
                        woodpecker_pipeline_statuses=["pending", "pending", "running"])
    extra = {"WOODPECKER_API_TOKEN": "test-token"}
    if signal is not None:
        extra["CPP_KYLE_COORDINATION_ADMISSION"] = signal
    result = _run(_linked_worktree(tmp_path), stubs, "42", "issue-2130", extra_env=extra)
    assert result.returncode == 0, result.stderr
    calls = _calls(stubs)
    polls = [c for c in calls if "/pipelines?per_page=5" in c]
    assert len(polls) == (0 if signal == "1" else 3), calls
    assert ("is queued" in result.stderr) == (signal != "1")
    assert any(c.startswith("gh pr merge") for c in calls), calls


@pytest.mark.parametrize("status,expected", [("FAILURE", 1), ("PENDING", 1), ("SUCCESS", 0)])
def test_coordination_does_not_bypass_required_checks(tmp_path: Path, status: str, expected: int):
    stubs = _make_stubs(tmp_path, merge_exit=0, pr_state="OPEN",
                        required_contexts=[WOODPECKER], check_rollup=[[(WOODPECKER, status)]])
    result = _run(_linked_worktree(tmp_path), stubs, "42", "issue-2130",
                  extra_env={"CPP_KYLE_COORDINATION_ADMISSION": "1"})
    merged = any(c.startswith("gh pr merge") for c in _calls(stubs))
    assert merged == (expected == 0), result.stderr
    if expected:
        assert result.returncode != 0


def test_coordination_does_not_bypass_the_head_pin(tmp_path: Path):
    # Opt-in skips only the advisory queue read; a head that moved after CI
    # must still be a CLEAN STOP with no squash attempted (kyle#2130).
    stubs = _make_stubs(tmp_path, merge_exit=0, pr_state="MERGED")
    verified = "0123456789abcdef0123456789abcdef01234567"
    result = _run(_linked_worktree(tmp_path), stubs,
                  "--match-head-commit", verified, "42", "issue-2130",
                  extra_env={"CPP_KYLE_COORDINATION_ADMISSION": "1"})
    assert result.returncode == 11, result.stderr
    assert [c for c in _calls(stubs) if c.startswith("gh pr merge")] == []


# App provenance uses recorded REST payloads and the real jq filters (#1604).
# Legacy harness rows are deliberately still exposed: a name-only implementation
# sees a plausible green spoof, rather than failing because a new API is absent.
@pytest.mark.skipif(shutil.which("jq") is None, reason="jq not installed")
@pytest.mark.parametrize("source", ["classic", "ruleset"])
@pytest.mark.parametrize("scenario", [
    "wrong-app", "plain-status", "red-first", "red-last", "pending-first", "other-app-green", "other-app-red",
    "wrong-head", "head-moved", "partial-api", "paged-red", "delimiter-spoof", "typed-delimiter-spoof",
    "quoted-name", "superseded-red", "app-status", "good",
])
def test_required_check_app_identity(tmp_path: Path, source: str, scenario: str):
    import json
    import shlex

    app = 15368
    rows: list[dict[str, Any]] = [{"name": "test", "app": {"id": app}, "head_sha": "a" * 40,
             "status": "completed", "conclusion": "success"}]
    if scenario == "wrong-app":
        rows[0]["app"]["id"] = 42
    elif scenario in {"plain-status", "app-status", "delimiter-spoof", "typed-delimiter-spoof"}:
        rows = []
    elif scenario.startswith("red"):
        red = {**rows[0], "conclusion": "failure"}
        rows = [red, rows[0]] if scenario == "red-first" else [rows[0], red]
    elif scenario == "pending-first":
        rows = [{**rows[0], "status": "in_progress", "conclusion": None}, rows[0]]
    elif scenario == "superseded-red":
        rows = [{**rows[0], "conclusion": "failure", "id": 10, "check_suite": {"id": 7}},
                {**rows[0], "id": 11, "check_suite": {"id": 7}}]
        assert rows[0]["check_suite"] == rows[1]["check_suite"] and rows[0]["id"] < rows[1]["id"]
    elif scenario == "paged-red":
        rows = [rows[0], {**rows[0], "conclusion": "failure"}]
    elif scenario == "other-app-green":
        rows = [{**rows[0], "conclusion": "failure"}, {**rows[0], "app": {"id": 42}}]
    elif scenario == "other-app-red":
        rows = [rows[0], {**rows[0], "conclusion": "failure", "app": {"id": 42}}]
    elif scenario == "wrong-head":
        rows[0]["head_sha"] = "b" * 40
    identity_name = 'test|15368\n"branch"' if scenario == "quoted-name" else "test"
    for index, row in enumerate(rows):
        row["name"] = identity_name
        row.setdefault("id", 1000 + index)
        row.setdefault("check_suite", {"id": 100 + index})
    succeeds = scenario in {"good", "other-app-red", "quoted-name", "superseded-red"}
    assert scenario in {"good", "quoted-name", "head-moved", "partial-api", "wrong-head"} or not rows or any(
        row["app"]["id"] != app or row["conclusion"] != "success" for row in rows
    )
    stubs = _make_stubs(tmp_path, required_contexts=[], pr_state="MERGED" if succeeds else "OPEN",
                        check_rollup=[[("test", str(row["conclusion"] or row["status"]).upper()) for row in rows]
                                      or [("test", "SUCCESS")]], pr_head_oid="a" * 40,
                        pr_head_oid_seq=["a" * 40, "a" * 40, "b" * 40] if scenario == "head-moved" else None)
    gh = Path(stubs["GH_PR_MERGE_GH"])
    original = gh.with_name("gh-original")
    gh.rename(original)
    if scenario in {"delimiter-spoof", "typed-delimiter-spoof"}:
        # A legacy status with a delimiter in its real name must not become the
        # missing required app's check when legacy and app-bound reads coexist.
        spoof = 'app|15368|"test"' if scenario == "typed-delimiter-spoof" else "test|15368"
        (tmp_path / "rollup_seq").write_text(spoof + '=SUCCESS,lint=SUCCESS\n')
        (tmp_path / "rollup_identity_seq").write_text(
            'legacy|' + json.dumps(spoof) + '=SUCCESS,legacy|"lint"=SUCCESS\n')
    observed_contexts = ([{"context": spoof, "state": "SUCCESS"}, {"context": "lint", "state": "SUCCESS"}]
                         if scenario in {"delimiter-spoof", "typed-delimiter-spoof"} else
                         [{"context": "test", "state": "SUCCESS"}])
    payloads: dict[str, Any] = {
        "rollup": {"statusCheckRollup": observed_contexts},
        "classic": ({"contexts": [identity_name], "checks": [{"context": identity_name, "app_id": app}]}
                    if source == "classic" else {"contexts": []}),
        "ruleset": ([{"type": "required_status_checks", "parameters": {
            "required_status_checks": [{"context": identity_name, "integration_id": app}]}}]
            if source == "ruleset" else []),
        "runs": {"check_runs": rows},
    }
    if scenario in {"delimiter-spoof", "typed-delimiter-spoof"}:
        if source == "classic":
            payloads["classic"]["contexts"].append("lint")
        else:
            payloads["ruleset"][0]["parameters"]["required_status_checks"].append({"context": "lint"})
    for name, payload in payloads.items():
        (tmp_path / (name + ".json")).write_text(json.dumps(payload))
    (tmp_path / "runs-first-page.json").write_text(json.dumps({"check_runs": rows[:1]}))
    (tmp_path / "runs-latest.json").write_text(json.dumps({"check_runs": rows[-1:]}))
    if scenario == "paged-red":
        (tmp_path / "runs.json").write_text(
            json.dumps({"check_runs": rows[:1]}) + "\n" + json.dumps({"check_runs": rows[1:]}))
    _write_stub(gh, f"""
if [[ "$1 $2" == "pr view" && "$*" == *statusCheckRollup* ]]; then
  file={shlex.quote(str(tmp_path / 'rollup.json'))}
elif [[ "$1" == api ]]; then
  echo "$*" >> {shlex.quote(str(tmp_path / 'app-api-calls'))}
  case "$2" in
    */protection/required_status_checks) file={shlex.quote(str(tmp_path / 'classic.json'))} ;;
    */rules/branches/*) file={shlex.quote(str(tmp_path / 'ruleset.json'))} ;;
    */commits/*/check-runs*)
      [[ "$2" == *"{'a' * 40}"* ]] || exit 1
      file={shlex.quote(str(tmp_path / 'runs.json'))}
      if [[ "{scenario}" == superseded-red && "$2" == *filter=latest* ]]; then
        file={shlex.quote(str(tmp_path / 'runs-latest.json'))}
      fi
      if [[ "{scenario}" == paged-red && "$*" != *--paginate* ]]; then
        file={shlex.quote(str(tmp_path / 'runs-first-page.json'))}
      fi ;;
  esac
fi
if [[ -n "${{file:-}}" ]]; then
  filter='.'
  while (($#)); do [[ "$1" == --jq ]] && {{ filter="$2"; break; }}; shift; done
  jq -r "$filter" "$file"
  if [[ "$file" == *runs.json && "{scenario}" == partial-api ]]; then exit 1; fi
  exit $?
fi
exec {shlex.quote(str(original))} "$@"
""")
    result = _run(_linked_worktree(tmp_path), stubs, "42", "issue-1604-fix")
    if succeeds:
        assert result.returncode == 0, result.stderr
        assert "CI_WAIT: green" in result.stdout
        assert any("pr merge" in c and "--match-head-commit " + "a" * 40 in c for c in _calls(stubs))
    else:
        assert result.returncode != 0, result.stdout + result.stderr
        assert not any("pr merge" in c for c in _calls(stubs)), result.stdout
        if scenario == "app-status":
            assert "unable to authenticate app-authored commit statuses" in result.stderr
            assert "never posted a status" not in result.stderr
        if scenario == "partial-api":
            assert "unreadable" in result.stderr
            assert "never posted a status" not in result.stderr
        if scenario == "head-moved":
            assert result.returncode == 11, result.stdout + result.stderr
            assert "immediately before the squash" in result.stderr
        if scenario.startswith("red") or scenario in {"other-app-green", "paged-red"}:
            assert "CI_WAIT: red" in result.stdout
    api_calls = (tmp_path / "app-api-calls").read_text()
    assert "filter=latest&per_page=100 --paginate" in api_calls, api_calls


@pytest.mark.parametrize("states", [["FAILURE", "SUCCESS"], ["SUCCESS", "FAILURE"], ["PENDING", "SUCCESS"]])
def test_unbound_duplicate_checks_are_conservative(tmp_path: Path, states: list[str]):
    assert any(state != "SUCCESS" for state in states)
    stubs = _make_stubs(tmp_path, required_contexts=["test"],
                        check_rollup=[[("test", s) for s in states]], pr_state="OPEN")
    result = _run(_linked_worktree(tmp_path), stubs, "42", "issue-1604-fix")
    assert result.returncode != 0
    assert not any("pr merge" in c for c in _calls(stubs))
    if "FAILURE" in states:
        assert "CI_WAIT: red" in result.stdout
