# Flow run record - issue #2148

HISTORICAL RECORD of what was agreed BEFORE the code was written, at the base SHA
each run below names. It is not a description of the shipped system, it is not a
second statement of the issue contract or of a Tier 3 spec, and it does not
graduate. APPEND-ONLY (#1320): each /flow:auto run adds its own `## Run <n>`
section; nothing earlier is edited, and every check reads only its own run.

<!-- flow-run n=1 id=2acf5265c00d45cd967be54868ae7d11 -->
## Run 1

- Run-id:            2acf5265c00d45cd967be54868ae7d11
- Run-start:         bd2acab283d497fa586d451373a2be520abc1a8a
- Issue:             #2148
- Base SHA:          bd2acab283d497fa586d451373a2be520abc1a8a
- Necessity verdict: Still needed
- Approval:          granted
- Approver:          orchestrator (claude-complete wave, mailbox rev=35, GATE: GO-WITH-CONDITIONS #2148)
- Recorded at:       2026-12-23T06:28:00Z

### Section B evidence
- Commits since 2026-12-19T14:07:48Z: f507fa78 (PR #2201, #2170 counter-model enrolment hardening in scripts/flow-finish-gate.sh), 071a1331 (PR #2164, --pre-review in scripts/flow-finish-gate.sh). None touching lib/cicd/steps.py, lib/cicd/manifest.py, tests/test_cicd_launch_handoff.py, tests/test_runner_target_path.py, or tests/test_cpp_runner_runtime.py.
- Merged PRs since 2026-12-19: #2203, #2201, #2193, #2187, #2186, #2185, #2184, #2183, #2182, #2181, #2180, #2179, #2178, #2177, #2174, #2172, #2171, #2169, #2168, #2164, #2162, #2152 (#2109).
- Duplicate/superseding issues: none (closed #1801 fixed PATH restoration; #2170 unblocked #2148).
- Sibling worktrees on this host: none touching the issue paths.
- Live red-first reproduction on bd2acab2: consumer lib/cicd.py hijacked outer python -m lib.cicd (FLOW_FINISH_GATE: ok, exit 0 over CRITICAL AWS key); consumer PASS-forging lib/security.py forged SECURITY_GATE: flow_finish PASS over CRITICAL key; consumer ImportError-raising lib/security.py forced skip_if to skip security_scan (FLOW_FINISH_GATE: warn, exit 3 over CRITICAL key).

### Section C - the approved plan
1. `scripts/flow-finish-gate.sh` - Isolate CPP_RUN with the 7 launcher/venv -u unsets (keeping UV_PYTHON intact), pin PYTHONPATH=$CPP_DIR inside CPP_RUN (dropping trailing-colon PYTHONPATH="$CPP_DIR:${PYTHONPATH:-}" at call sites), pass -P to python -P -m lib.cicd, and register `#: NEGATIVE-CONTROL: controls/flow-finish-gate-import-isolation`.
2. `lib/cicd/steps.py` - Add -P to security_scan (command and skip_if), deploy_security_scan (command and skip_if), and bootstrap_check (command), export shared security-step constants for manifest generation, and register `#: NEGATIVE-CONTROL: controls/cicd-security-import-isolation`.
3. `lib/cicd/manifest.py` - Update generate_manifest() security_scan step to reuse the -P safe-path command and skip_if probe from lib/cicd/steps.py so generated plans match built-in plans.
4. `tests/test_cicd_launch_handoff.py` - Update allowlist in direct_uv_python() and inventory() to accept exactly the 7 -u unsets, PYTHONPATH=$CPP_DIR, and a single -P, with explicit negative tests for -u PATH, -u UV_PYTHON, trailing-colon PYTHONPATH, -I/-X, and duplicate -P.
5. `tests/test_runner_target_path.py` - Update CPP_RUN extraction for python -P -m lib.cicd, observe runner runtime cleanly without caller-injected PYTHONPATH, verify consumer lib/cicd.py and lib/security.py cannot shadow CPP (built-in and generated plans), and prove a 3.10-style target stub rejecting -P still runs CPP security/bootstrap steps on CPP's 3.11+ runtime while unavailable/3.10 CPP runtime fails closed.
6. `tests/test_cpp_runner_runtime.py` - Keep all 6 dual-runtime target UV_PYTHON/UV_PROJECT_ENVIRONMENT cases green and add dual-runtime isolation regression proving hostile PYTHONPATH and consumer lib/cicd.py/lib/security.py cannot hijack CPP or break target 3.12 selection.
7. `tests/test_bandit_dispositions.py` - Update pinned BUILTIN_PLANS command/skip_if strings for security_scan, deploy_security_scan, and bootstrap_check to include -P.
8. `tests/test_runner.py` - Update test_deploy_bootstrap_check_path_fixed and add assertions covering -P on built-in security_scan, deploy_security_scan, and generate_manifest().
9. `controls/flow-finish-gate-import-isolation` - New end-to-end negative control on scripts/flow-finish-gate.sh with historical bd2acab2 anchor covering lib/cicd.py hijack, PASS-forging lib/security.py, ImportError-forced skip (must end in blocking FAIL), hostile PYTHONPATH, and clean consumer with shadowing files.
10. `controls/cicd-security-import-isolation` - New companion negative control on lib/cicd/steps.py with historical bd2acab2 anchor proving inner security_scan isolation against PASS-forging and ImportError-raising consumer lib/security.py (must end in blocking FAIL) plus clean consumer.
11. `controls/antigravity-skill-build/codex-baseline.json` - Re-derived under umask 022 via codex-skill-sync.py only after #2197 merges and this branch rebases onto main (deferred during implementation per wave serialization).

Scope: 11 tracked paths (9 modified files + 2 new control directories), ~350-500 lines including tests and negative controls.
Risks: test_runner_target_path.py must observe runner runtime without weakening CPP_RUN's PYTHONPATH isolation; negative controls must use fixture-owned bin/make to pass check-control-ci-deps.py in CI; launch-handoff allowlist must reject unauthorized flags/unsets; codex-baseline.json must wait for #2197 merge; security class requires Codex + native Claude second review.

### Lanes for this change

| Lane | Status | Values / notes |
|---|---|---|
| Checkout | will test | linked worktree for this run + disposable non-git consumer directories |
| Harness | will test | Claude install via scripts/flow-finish-gate.sh; Codex mirrors/baseline synced via codex-skill-sync.py after #2197 merges |
| Driver | not applicable | flow-finish-gate.sh and lib/cicd are shared across drivers |
| Coordination | will test | without Kyle (CPP_COORDINATION_ADMISSION_FILE pointing to absent file) |
| CI provider | not applicable | no CI provider logic changed |
| Project state | will test | a repository that has adopted a feature's file or record (generated .claude/cicd_tasks.yml) and one that has not (built-in plan) |
| Toolchain version | will test | the host or container's installed versions (host Python 3.11 + 3.12 dual-runtime and 3.10-style stub rejecting -P); CI's pinned uv and Python checked by Woodpecker CI |
| Clone shape | not applicable | no git-history or clone-depth logic changed |
| Run location | will test | invoked from the CPP root and from another directory (consumer checkout outside CPP root) |
| Gate target | will test | CPP itself + consumer with its own interpreter/PATH + consumer with conflicting lib/cicd.py, lib/security.py, and hostile PYTHONPATH |
| Wave role state | not applicable | no wave role state logic changed |
| CI shape identity | will test | non-root local via codex-review-run.sh qualification; uid 0 image checked by CI |
| Source permissions | will test | umask 022 for implementation and post-#2197 codex-skill-sync.py baseline regeneration |
| Home and temporary paths | will test | flow-finish-gate.sh 0700 scratch root (gate-tmp.sh) and tmp_path fixtures |
| Tool discovery | will test | host PATH, restored target venv PATH, unset/empty PATH, and minimal control PATH with fixture-owned bin/make |
| CI environment | not applicable | no CI-env-dependent behavior changed |
