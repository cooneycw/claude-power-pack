# Flow run record - issue #2161

HISTORICAL RECORD of what was agreed BEFORE the code was written, at the base SHA
each run below names. It is not a description of the shipped system, it is not a
second statement of the issue contract or of a Tier 3 spec, and it does not
graduate. APPEND-ONLY (#1320): each /flow:auto run adds its own `## Run <n>`
section; nothing earlier is edited, and every check reads only its own run.

<!-- flow-run n=1 id=836beede79bc44ffb275a4b883b9b4da -->
## Run 1

- Run-id:            836beede79bc44ffb275a4b883b9b4da
- Run-start:         76bd364399002aea6a1d7e381106b531f9c1f236
- Issue:             #2161
- Base SHA:          76bd364399002aea6a1d7e381106b531f9c1f236
- Necessity verdict: Still needed
- Approval:          granted
- Approver:          orchestrator (wave:claude-finish/outbox-agy-worker-02.md#rev16, GATE: GO-WITH-CONDITIONS #2161)
- Recorded at:       2026-12-21T22:45:30Z

### Section B evidence
- commits: none touching lib/cicd/enrolment.py, controls/pinned-enrolment*, or tests/*enrolment* since 2026-12-19T18:53:50Z (10 global commits inspected: 76bd3643, f1276670, c5bcd190, eeafeb53, 64b2b976, f962c04f, 22d1a143, df8e075c, 071a1331, 8e88d625)
- PRs: #2180, #2179, #2178, #2174, #2172, #2171, #2169, #2168, #2164, #2162, #2152, #2147 inspected; #2147 updated CPP's own .woodpecker.yml:362-370 but not lib/cicd/enrolment.py
- dup/super: none
- siblings: none (all worktrees on host inspected via git worktree list --porcelain; zero unpushed commits touching enrolment paths)

### Section C - the approved plan
1. `lib/cicd/enrolment.py` - Add `# NEGATIVE-CONTROL: controls/pinned-enrolment-default-ref`, add `sleep` to required tools, and add a `woodpecker`-scoped step after `$cpp_tmp` official-main verification/checkout that probes `prepare-default-ref --help` requiring exit code 0 and stdout-only (`2>/dev/null`, never `2>&1`) matching `grep -Fq 'prepare-default-ref'`; when supported run bounded retries of isolated `python3 -I "$cpp_tmp/scripts/counter-model-receipt.py" prepare-default-ref --fetch --branch "$branch"` exiting 5 (UNKNOWN) on failure and re-verifying consumer HEAD unchanged; when unsupported (pre-#2147 pin or inert fixture) fall back cleanly.
2. `controls/pinned-enrolment-default-ref/control.json` - Register new ADR 0008 negative control for `lib/cicd/enrolment.py` with historical anchor `anchors/pre-2161-enrolment.py` and 4 cases (GOOD post-#2147 detached Woodpecker, GOOD pre-#2147 historical pin fallback, BAD stale `refs/remotes/origin/main` delta-rebound receipt, UNKNOWN failed origin default-ref fetch).
3. `controls/pinned-enrolment-default-ref/run-case.py` - Offline real-Git control runner executing the emitted `woodpecker_step()` shell against owned bare `origin`, detached single-ref consumer checkout, and pinned local CPP checkout.
4. `controls/pinned-enrolment-default-ref/anchors/pre-2161-enrolment.py` - Byte-exact historical anchor of `lib/cicd/enrolment.py` at `76bd364399002aea6a1d7e381106b531f9c1f236`.
5. `controls/pinned-enrolment-default-ref/cases/good-detached-woodpecker-post-2147/case.json` - Detached single-ref Woodpecker consumer fixture without `refs/remotes/origin/main`, valid schema-5 `scope=full` receipt, post-#2147 pinned CPP.
6. `controls/pinned-enrolment-default-ref/cases/good-detached-woodpecker-pre-2147/case.json` - Detached single-ref Woodpecker consumer fixture pinned to pre-#2147 CPP without `prepare-default-ref`.
7. `controls/pinned-enrolment-default-ref/cases/bad-stale-default-ref-delta-rebound/case.json` - Detached Woodpecker consumer fixture with stale local `refs/remotes/origin/main` and delta-rebound `scope=full` receipt.
8. `controls/pinned-enrolment-default-ref/cases/unknown-origin-default-fetch-failed/case.json` - Detached single-ref Woodpecker consumer fixture where `origin` default-branch fetch fails (exit 5 UNKNOWN).
9. `controls/census.md` - Add `controls/pinned-enrolment-default-ref` to row 131 (`lib/cicd/enrolment.py`).
10. `docs/agents/generated-ci-enrolment.md` - Document Woodpecker's `prepare-default-ref --fetch` default-branch synchronization, pre-#2147 pin fallback, and `controls/pinned-enrolment-default-ref`.
11. `tests/test_template_enrolment.py` - Add real-Git offline regression tests with negative-fixture precondition assertions covering detached single-ref Woodpecker consumer checkout (fails RED on `pre-2161-enrolment.py`, passes GREEN on fixed `lib/cicd/enrolment.py` for both `main` and non-`main` `release` default branches), pre-#2147 argparse script emitting `prepare-default-ref` on stderr with exit 2 proving clean fallback, unreachable `origin` exiting 5 UNKNOWN, stale `refs/remotes/origin/main` delta-rebound refusal vs blind anchor, and `python3 -I` consumer `json.py` shadow isolation.

Scope: 11 files (~350 lines total; ~20 lines production code in `lib/cicd/enrolment.py`).
Risks:
- Isolated `python3 -I` relies on `counter-model-receipt.py` adding its repo root to `sys.path` (verified directly on `scripts/counter-model-receipt.py:72-74`).
- Capability probe must check exit 0 and stdout-only (`2>/dev/null`) so pre-#2147 argparse stderr mentioning `prepare-default-ref` and inert test fixtures cleanly fall back without extra fetches.
- Private Woodpecker consumer repos whose `origin` lacks fetch credentials will fail closed with exit 5 (UNKNOWN), matching existing `--unshallow` behavior.

### Conditions from GATE: GO-WITH-CONDITIONS #2161
- Capability probe requires exit 0 and stdout-only (`2>/dev/null`, never `2>&1`) before matching `grep -Fq 'prepare-default-ref'`; unit test exercises pre-#2147 argparse script emitting `prepare-default-ref` on stderr with exit 2.
- Re-verify consumer HEAD unchanged after `prepare-default-ref --fetch` succeeds; exit 5 (UNKNOWN) on origin default-branch fetch failure; verify `check-negative-controls.py --strict --verify-provenance --control controls/pinned-enrolment-default-ref`, `instrument-census-check.py`, and `check-unicode-dashes.py` pass cleanly and record red-on-anchor / green-on-fixed results.
- Stop after Step 4 commit + focused tests to request exclusive solo verify slot for `--pre-review`, and request revised complete `LANE: GRANT` before committing any counter-model receipt.

### Lanes for this change
| Lane | Answer |
|---|---|
| Checkout | will test - detached single-ref consumer checkouts in temporary repos; flow run executes in `#2161` linked worktree |
| Harness | not applicable - Python CI pipeline emitter (`lib/cicd/enrolment.py`), 0 Codex mirrors |
| Driver | not applicable - does not branch on driver |
| Coordination | not applicable - no Kyle coordination paths |
| CI provider | will test - Woodpecker emitted pipeline (`woodpecker_step` with `$$` expansion) plus existing GitHub Actions tests |
| Project state | will test - a repository that has adopted a feature's file or record (post-#2147 and pre-#2147 pinned consumers with receipts, plus stale refs/remotes/origin/main and non-main release default branch) and one that has not (missing refs/remotes/origin/<default>, unreachable origin) |
| Toolchain version | not covered - local host Python 3.11 / git / bash; Woodpecker CI exercises pinned image on PR |
| Clone shape | will test - a full clone with all refs (detached depth: 0 single-ref checkout without refs/remotes/origin/main) and depth-1 (existing shallow unshallow tests); depth-1 with filter=tree:0 not covered |
| Run location | will test - invoked from another directory (consumer checkout cwd running isolated `$cpp_tmp` helper in `/tmp`); invoked from the cpp root covered by existing repo tests |
| Gate target | will test - a consumer with its own interpreter and path (consumer checkout with hostile `json.py` shadow under `python3 -I`); cpp itself not separately altered |
| Wave role state | not applicable - does not touch wave registry |
| CI shape identity | not covered - local non-root; Woodpecker CI exercises pinned image |
| Source permissions | not applicable - independent of umask 000 |
| Home and temporary paths | not applicable - `mktemp -d` unchanged |
| Tool discovery | will test - real `git`, `bash`, `timeout`, `python3`, `grep`, `sleep` guarded by `shutil.which` |
| CI environment | will test - Woodpecker `CI_PIPELINE_EVENT=pull_request`, `CI_COMMIT_SOURCE_BRANCH`, `CI_COMMIT_PULL_REQUEST`, `CI_REPO`, `CI_FORGE_TYPE`, `CI_FORGE_URL` |
| Reader: `lib/cicd/pipeline.py` (`generate_woodpecker`, `generate_github_actions`) | tested against real output - `tests/test_template_enrolment.py` and `tests/test_enrolment_main_provenance.py` render full provider YAML and execute the emitted script |
| Reader: `lib/cicd/checks.py` (`derive_required_checks`) | tested against real output - `tests/test_template_enrolment.py` feeds generated YAML into `derive_required_checks` |
| Reader: `scripts/flow-finish-gate.sh` & `scripts/counter-model-receipt.py` (`enrolment`) | tested against real output - `tests/test_template_enrolment.py` and `controls/pinned-enrolment-default-ref` execute real `flow-finish-gate.sh --enrolment-only` + real `counter-model-receipt.py` after `prepare-default-ref --fetch` |
| Reader: `scripts/check-negative-controls.py` & `controls/census.md` (`make instrument-census-check`) | tested against real output - `check-negative-controls.py --strict --verify-provenance` and `instrument-census-check.py` read `controls/pinned-enrolment-default-ref` and `controls/census.md` |
