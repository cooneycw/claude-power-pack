# Flow run record - issue #2196

HISTORICAL RECORD of what was agreed BEFORE the code was written, at the base SHA
each run below names. It is not a description of the shipped system, it is not a
second statement of the issue contract or of a Tier 3 spec, and it does not
graduate. APPEND-ONLY (#1320): each /flow:auto run adds its own `## Run <n>`
section; nothing earlier is edited, and every check reads only its own run.

<!-- flow-run n=1 id=0673bd7f05df4493acb42aa4fb317dc4 -->
## Run 1

- Run-id:            0673bd7f05df4493acb42aa4fb317dc4
- Run-start:         9cc99f555bf1274ffcb50e6d72afc636051e3db7
# ELI5 Gate: Issue #2196

### Section A

When Antigravity (`agy`) runs a read-only question or code review through `agy-run.py`, CPP takes a "fingerprint" (a cryptographic summary of the checkout) right before and right after the run so that if the model somehow escaped its rules and modified the repository, CPP refuses to trust the output. Today, that fingerprint hashes every branch and tag in the entire Git repository, even though linked worktrees (separate working directories that share one hidden `.git` database) all share the same list of branches and tags. As a result, whenever another session commits to a different branch in a sibling worktree during a multi-minute `agy` review, the review aborts with exit 3 even though the reviewed checkout never changed at all.

This change narrows `lib/agy_run.py`'s source fingerprint to mirror `#2211`'s reference design: it binds what this checkout actually owns and reads (this checkout's current commit and checked-out branch by name and value, object-replacement refs, staged index, working-tree files/modes, untracked non-ignored files/modes, non-ignored directory modes, this worktree's private git metadata minus reflogs, and shared Git steering files such as hooks, alternates, and effective config minus other branches' upstream keys), while explicitly releasing sibling-worktree refs, reflogs, objects, and shared bookkeeping in a pinned constant (`RELEASED_GIT_PATHS`). Concurrent sibling worktrees can commit, fetch, push, add/remove worktrees, and run `git gc` without aborting `agy` reviews, while any real mutation to the reviewed checkout or shared Git steering files is still refused.

### Section B

- **Verdict:** Still needed
- **Evidence (since `2026-12-22T21:31:01Z`):**
  - **Commits touching `lib/agy_run.py`, `docs/scripts/agy-run.md`, `tests/test_agy_run.py`:** `083b2212` (`#2188`, `AGY_MEASURED_VERSIONS` set) and `9cc99f55` (`#2189`, single-source version literals). Neither changes `source_fingerprint()`, which at `lib/agy_run.py:550` still runs repository-wide `git for-each-ref --format=%(objectname) %(refname)`.
  - **Merged PRs since 2026-12-22:** `#2224` (`#2189`), `#2222` (`#2148`), `#2221` (`#2192`/`#2206`), `#2219` (`#2205`, Claude `rate_limit_event`), `#2218` (`#2052`), `#2217` (`#2194`), `#2216` (`#2133`), `#2215` (`#2191`), `#2214` (`#2188`), `#2210` (`#2197`/`#2198`), `#2207` (`#2204`), `#2203` (`#2200`), `#2201` (`#2170`), `#2199` (`#2195`). None address `#2196`.
  - **Related / duplicate / superseding issues:** `#2211` (in flight on worker-03, `79bee40c`, Claude twin `lib/claude_run.py` - read-only reference); `lib/qwen_run.py:845` has the same `for-each-ref` pattern (named as residual, not folded in). No duplicate or superseding issue closes `#2196`.
  - **Sibling worktrees on this host touching `lib/agy_run.py`:** none with unmerged work on `#2196` (stale merged worktrees `issue-2191`, `issue-2192`, `issue-2194` show only `Merge origin/main` commits; `#2211` touches `lib/claude_run.py` only).
- **Reasoning:** The repository-wide `for-each-ref` call is still live at `lib/agy_run.py:553`, and `tests/test_agy_run.py:888` still asserts that updating an unrelated branch ref (`refs/heads/other`) breaks `source_fingerprint(repo)`.

### Section C

**Design choice (reuse vs. mirror + parity):**
- Read worker-03's `#2211` branch (`79bee40c:lib/claude_run.py` and `docs/scripts/claude-run.md`) read-only.
- **Cannot share one runtime helper module without editing `lib/claude_run.py` (forbidden: `#2211`'s lane) or breaking single-file bundling:** `lib/agy_run.py` is a standalone stdlib-only single-file library verified by `lib/agy_run.MANIFEST.sha256` and bundled/installed independently into `~/.claude/lib/` (`scripts/flow-helpers-install.sh`) and `codex/skills/flow-{doctor,repair}/lib/` (`scripts/codex-skill-sync.py`). Adding a shared helper module or importing `lib.claude_run` would break standalone copied installs and require widening `flow-helpers-install.sh`, `codex-skill-sync.py`, and `lib/claude_run.py`.
- **Proposal:** Mirror `#2211`'s exact binding design inside `lib/agy_run.py` (preserving zero non-stdlib imports and keeping `lib/claude_run.py` untouched) and add a named parity test (`test_agy_run_released_git_paths_parity_with_claude_run`) pinning `RELEASED_GIT_PATHS` and every derived exclusion constant against `#2211` / `lib/claude_run.py`.

**What differs for `agy` (vs. `#2211` `claude_run`):**
- **Observation gap closure:** `lib/agy_run.py::source_fingerprint()` previously hashed only `head`, `refs` (all refs), `index`, `status`, and `tracked` bytes (no file/dir modes, no untracked bytes/modes, no `git_meta`). Mirroring `#2211` both fixes `#2196` AND upgrades `agy_run` to bind `head_ref`, `replace_refs`, `.git` entry, tracked/untracked modes+bytes, non-ignored dir modes, own worktree git-dir minus `logs/`, filtered shared `config` (dropping only `branch.<other>.{remote,merge,rebase,description}`), `hooks/`, `info/` minus `info/refs*` and linked `info/sparse-checkout`, `objects/info/{alternates,http-alternates}`, `rr-cache/`, `shallow`, unknown common-dir names, every worktree's `commondir` & `config.worktree`, and main-checkout `FETCH_HEAD` / per-worktree refs when reviewing the main checkout.
- **Bundling & baseline:** `lib/agy_run.MANIFEST.sha256` refreshes and `make codex-skills` updates the generated `flow-doctor` / `flow-repair` `agy_run.{py,MANIFEST.sha256}` bundles, requiring `controls/antigravity-skill-build/codex-baseline.json` re-attribution (serialized after `#2211` and `#2208`).
- **Subcommand scope & refusal contract:** `source_fingerprint()` applies to read-only `ask` and `code-review` (`run()` / `_judge()`, gated by `"observation" in plan.layers`, preserving `"the source checkout changed during the run"` and post-run `egress_disclosed` handling); `exec` and `status` do not fingerprint. `AGY_MEASURED_VERSIONS` stays completely unchanged (`("1.6.2",)`).
- **Existing test replacement:** `tests/test_agy_run.py::test_observation_sees_a_ref_update` currently asserts the buggy behavior (`refs/heads/other` changes the fingerprint) and will be replaced with sibling-ref acceptance + own-branch / `HEAD` / `refs/replace/*` refusal tests.

**Planned file changes:**
1. `lib/agy_run.py` - Mirror `#2211`'s binding source-fingerprint design (`RELEASED_GIT_PATHS`, derived exclusion constants, `_symbolic_head`, `_git_dirs`, `_hash_path_entry`, `_walk_fail_closed`, `_hash_git_tree`, `_filtered_config_digest`, `_bind_worktree_steering`, `_fingerprint_git_metadata`, `_gitlink_paths`, `_ignored_rel_paths`, `_is_nested_git_repo`, `_non_ignored_worktree_dirs`, updated `source_fingerprint()` and layer-4 docstrings); keep `AGY_MEASURED_VERSIONS` untouched.
2. `lib/agy_run.MANIFEST.sha256` - Refresh SHA-256 digest of `lib/agy_run.py`.
3. `docs/scripts/agy-run.md` - Update layer 4 (**Observation**) documentation to state bound paths, released paths (`RELEASED_GIT_PATHS`), why sibling refs are not evidence this checkout changed, what is no longer detected, and what still refuses.
4. `tests/test_agy_run.py` - Replace `test_observation_sees_a_ref_update` and add red-first sibling-worktree commit test (fake `agy` in worktree A completes while worktree B commits), refusal tests (HEAD, checked-out branch ref, index, tracked/untracked bytes & modes, dir modes, `refs/replace/*`, hooks, alternates, shared config & dotted own-branch filter, retargeted config symlink, worktree with `config.worktree` removed, main-checkout private state), sibling-activity acceptance tests (linked + main-checkout layouts, fetch/push, worktree add/remove, gc/packed-refs/reflogs/locks, main checkout as sibling), and pinned `RELEASED_GIT_PATHS` + `#2211` parity tests.
5. `controls/antigravity-skill-build/codex-baseline.json` - Re-attribute the 4 `flow-doctor`/`flow-repair` `agy_run.{py,MANIFEST.sha256}` rows after `umask 022 && make codex-skills` (re-derived after `#2211`/`#2208` merge to `main`).
6. `docs/flow-runs/issue-2196.md` - Plan record stamped at Step 4 approval.
7. `docs/flow-runs/issue-2196.as-read.md` - Issue `#2196` as-read digest.
8. `docs/flow-runs/issue-2196.lanes-demonstrated.md` - Append-only verification & reader demonstration ledger.
9. `docs/measurements/counter-model` - Binding `--required` counter-model review receipt (committed after Codex review).

- **Scope estimate:** 9 files (plus regenerated gitignored `codex/skills/` mirrors), ~340 lines in `lib/agy_run.py`, ~55 lines in `docs/scripts/agy-run.md`, ~450 lines in `tests/test_agy_run.py`.
- **Plan challenge (issue #859):** No material concern found - mirroring `#2211` avoids both lane collision with `lib/claude_run.py` and standalone bundle breakage, while closing `agy_run`'s prior git-metadata/untracked-byte observation gaps and guaranteeing parity via an explicit test. Residual: `lib/qwen_run.py:845` has the same `for-each-ref` pattern and is explicitly left out of scope.
- **Risks:**
  - `codex-baseline.json` serialization conflict with `#2211` and `#2208` (mitigated by re-deriving baseline against latest `origin/main` in queue order after `#2211` and `#2208` merge).
  - `tests/test_agy_version_single_source.py` (Rule B) runs on `tests/test_agy_run.py` and `docs/scripts/agy-run.md` - new tests and docs must contain zero hard-coded `AGY_MEASURED_VERSIONS` literals.
  - Any `git`-calling tests added to `tests/test_agy_run.py` must be guarded (`@requires_git` / existing module guard) so `tests/test_test_binary_guards.py` stays green.

### Lanes for this change

`LANE_FILE_AGE: fresh - last reviewed 39 days ago (threshold 60)`

| Lane | Choice | Values / Rationale |
|---|---|---|
| Checkout | will test | main checkout (temp `repo` fixture) and linked worktree (`git worktree add` fixtures + this flow run) |
| Harness | will test | Claude install (`tests/test_flow_helpers_install.py` verifying `agy_run.py` + `MANIFEST`) and Codex install (`umask 022 && make codex-skills`, `make codex-skills-check`, `tests/test_antigravity_codex_parity.py`) |
| Driver | not applicable | `lib/agy_run.py` is Claude-only (`/agy:ask`, `/agy:code_review`); driver parity surfaces do not change |
| Coordination | not applicable | `source_fingerprint()` does not read Kyle or wave coordination state |
| CI provider | will test | Woodpecker runs full PR pipeline (`validate`, `ci-shape`, `runner-replay`, `negative-controls`) after push |
| Project state | not applicable | No per-project adoption file added or changed |
| Toolchain version | not applicable | Standard stdlib + git CLI (`rev-parse`, `symbolic-ref`, `for-each-ref`, `ls-files`, `status`, `config`, `check-ignore`); no new Python/uv dependency |
| Clone shape | will test | full clone locally + `depth-1` and `depth-1` with `filter=tree:0` via local `make ci-shape-check` and Woodpecker `ci-shape` |
| Run location | will test | invoked from the CPP root and from another directory (`tests/test_agy_run.py` temp repos) |
| Gate target | not applicable | No change to `lib/cicd/` or consumer runner target resolution |
| Wave role state | not applicable | No change to `flow-wave-registry.sh` or role lifecycle |
| CI shape identity | not covered | Local non-root `make ci-shape-check` leaves root `UNKNOWN`; real uid 0 runs on Woodpecker `ci-shape` |
| Source permissions | will test | `umask 022` locally for `make codex-skills`, baseline attribution, tests, and controls; `umask 000` on Woodpecker `ci-shape` |
| Home and temporary paths | will test | existing `tests/test_agy_run.py` private HOME and symlink TMPDIR tests re-run |
| Tool discovery | not applicable | No change to `PATH` staging or tool discovery scripts |
| CI environment | will test | `CI` unset locally; `CI=true` on Woodpecker PR pipeline |
| Reader: scripts/agy-run.py (ask, code-review, status, exec) | will test | `tests/test_agy_run.py` end-to-end fake-`agy` runs (linked worktree + main checkout) and `controls/agy-run --strict` (all 32 GOOD/BAD cases including `bad-planted-write`) |
| Reader: scripts/flow-helpers-install.sh and scripts/codex-skill-sync.py (`lib/agy_run.MANIFEST.sha256` & `codex-baseline.json`) | will test | `tests/test_flow_helpers_install.py`, `make codex-skills-check`, `tests/test_antigravity_codex_parity.py`, and `controls/antigravity-skill-build` |
| Reader: tests/test_agy_version_single_source.py & tests/test_test_binary_guards.py | will test | Verified green against updated `docs/scripts/agy-run.md` and `tests/test_agy_run.py` |

### Approved Conditions (`rev=64`) and Phase A RED-FIRST Evidence on `9cc99f55`

- **Orchestrator `rev=64` ruling (`GATE: GO-WITH-CONDITIONS #2196`)**:
  - Phase A (now): write red-first tests on `9cc99f55` with zero `lib/agy_run.py` edits; record red output here.
  - Phase B (after `#2211` merges to `origin/main`): port `#2211`'s final merged binding design from `origin/main` into standalone stdlib-only `lib/agy_run.py`, refresh `lib/agy_run.MANIFEST.sha256` and `flow-doctor`/`flow-repair` mirrors via `umask 022 && make codex-skills`, re-attribute `controls/antigravity-skill-build/codex-baseline.json` (serialized behind `#2211` and `#2208`).
  - Mechanical parity test imports `lib.claude_run` in the test process and asserts exact equality of `RELEASED_GIT_PATHS` and every derived exclusion constant.
  - Security-class review route: native Claude Opus 5.5 second review via a private clone plus binding `--required` Codex review.
  - Residuals (not filed as issues): `lib/qwen_run.py:845` (pre-existing-oos third twin) and duplicated ~340-line binding logic across `claude_run` and `agy_run`.
- **Phase A RED-FIRST run on untouched `9cc99f55` (`lib/agy_run.py` unmodified)**:
  - Command: `uv run --extra dev pytest -q -o addopts= tests/test_agy_run.py -k "observation_ignores_unrelated or sibling_worktree or owned_or_shared_security or agy_config_filter or agy_main_checkout or agy_linked_worktree or agy_retargeted or agy_sibling or agy_removing or agy_transient or agy_released or agy_run_released"`
  - Result: **36 failed, 17 passed, 140 deselected in 16.19s** (`RED_FIRST_RC=1`):
    - `test_sibling_worktree_commit_during_agy_run_completes_and_fingerprints_match`: FAILED (`Refused: the source checkout changed during the run`)
    - `test_observation_ignores_unrelated_ref_update_and_binds_own_branch_and_replace_refs`: FAILED (`refs` digest changed on `refs/heads/other`)
    - `test_sibling_worktree_activity_during_an_agy_review_is_accepted`, `test_agy_main_checkout_layout_accepts_sibling_work_and_refuses_its_own_changes`, `test_agy_linked_worktree_accepts_the_main_checkout_working_as_a_sibling`, `test_agy_sibling_adding_and_removing_a_worktree_is_accepted`, `test_agy_sibling_real_push_and_fetch_against_a_local_remote_are_accepted`: FAILED
    - 25 observation-gap refusal tests (`own-untracked-file-edited`, `own-dir-mode`, `own-head-detached`, `shared-hook`, `shared-non-branch-config`, `own-branch-config`, `shared-description`, `shared-alternates`, `sibling-commondir-redirect`, `sibling-config-worktree`, `main-checkout-config-worktree`, `shallow-created-in-full-clone`, `sibling-commondir-deleted`, `rerere-record-written`, `sibling-branch-push-remote`, `included-shared-config`, `unknown-common-dir-hooks`, `shared-branches-dir`, `shared-remotes-dir`, `shared-info-exclude`, `branch.feat.v1.2.remote`, `retargeted_config_symlink`, `removing_a_worktree_that_has_config_worktree`, `own-fetch-head`, `own-index-lock`, `shallow-rewritten`): FAILED
    - 3 policy/parity tests (`test_agy_released_common_top_is_derived_from_the_pinned_policy`, `test_agy_released_git_paths_are_documented`, `test_agy_run_released_git_paths_parity_with_claude_run`): FAILED (`AttributeError: module 'lib.agy_run' has no attribute 'RELEASED_GIT_PATHS'`)
  - Static checks on Phase A tests: `ruff check tests/test_agy_run.py` clean; `tests/test_agy_version_single_source.py` 39/39 passed.
