"""Stdlib-only fake commands shared by merger tests and registered controls."""
from __future__ import annotations

import json
import os
import subprocess
from pathlib import Path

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
    cwd: Path, stubs: dict, *args: str, extra_env: dict[str, str] | None = None, script: Path | None = None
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
    env.pop("CPP_GH_MERGE_CHILD", None)
    env.pop("CPP_KYLE_MERGE_RENEW_SECONDS", None)
    env.pop("CPP_KYLE_MERGE_CI_POLL_SECONDS", None)
    env.pop("CPP_KYLE_MERGE_CI_WAIT_SECONDS", None)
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
        ["bash", str(SCRIPT if script is None else script), *args],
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


def fake_lock(tmp_path, log, scenario="success"):
    script = ROOT / "tests/fixtures/gh-pr-merge-coordination/fake-lock.py"
    return {
        "CPP_KYLE_LOCK_BIN": str(script),
        "MERGE_LOCK_LOG": str(log),
        "MERGE_LOCK_SCENARIO": scenario,
        "CPP_KYLE_MERGE_CI_POLL_SECONDS": "0.01",
        "CPP_KYLE_MERGE_CI_WAIT_SECONDS": "0.1" if scenario == "ci-unavailable" else "5",
    }

