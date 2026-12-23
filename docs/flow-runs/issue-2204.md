# Flow run record - issue #2204

HISTORICAL RECORD of what was agreed BEFORE the code was written, at the base SHA
each run below names. It is not a description of the shipped system, it is not a
second statement of the issue contract or of a Tier 3 spec, and it does not
graduate. APPEND-ONLY (#1320): each /flow:auto run adds its own `## Run <n>`
section; nothing earlier is edited, and every check reads only its own run.

<!-- flow-run n=1 id=9a37bfe5b90b4a978e2b1981b376f3ad -->
## Run 1

- Run-id:            9a37bfe5b90b4a978e2b1981b376f3ad
- Run-start:         bd2acab283d497fa586d451373a2be520abc1a8a

- Issue:             #2204
- Base SHA:          bd2acab283d497fa586d451373a2be520abc1a8a
- Necessity verdict: Still needed
- Approval:          granted
- Approver:          orchestrator (claude-complete wave, mailbox rev=40, GATE: GO-WITH-CONDITIONS #2204)
- Recorded at:       2026-12-23T08:14:30Z

### Section B evidence
- Commits since 2026-12-23T04:46:10Z: none touching tests/test_antigravity_command_skills.py or lib/cicd/.
- Merged PRs since 2026-12-23: #2203 (06:19:59Z, merge-renewal test), #2201 (05:38:05Z, #2170 counter-model) - neither touches tests/test_antigravity_command_skills.py or lib/cicd/.
- Duplicate/superseding issues: none (test added by #2109 / PR #2152; no open issue supersedes #2204).
- Sibling worktrees on this host: none touching tests/test_antigravity_command_skills.py.

### Section C - the approved plan
1. `tests/test_antigravity_command_skills.py` - (a) Add `on_latency_regression: ignore` under `health.deploy_verification` in the green-path consumer `.claude/cicd.yml` fixture so smoke cwd / decoy isolation / verdict plumbing checks never flake under loaded CI wall-clock variance while leaving production defaults (`lib/cicd/config.py`) untouched; (b) prove red-first that an artificial `0.2s` post-deploy smoke delay without `on_latency_regression: ignore` flips to `verify:review`, and commit a green-path test asserting the `0.2s` post-deploy delay still produces `verify:proceed` under `on_latency_regression: ignore`; (c) add a dedicated zero-sleep deterministic test (`test_flow_deploy_verify_default_policy_maps_injected_latency_regression_to_verify_review`) injecting deterministic latencies (`50.0ms -> 250.0ms`) through real `lib.cicd.verify.verify_deployment()` + `format_summary()` under the default `DeployVerificationConfig()` (`on_latency_regression == "review"`) and feeding that output through the real Step 7b bash extracted from `.claude/commands/flow/auto.md` to prove `.claude/deploy.log` records `| 0 | verify:review` (never `verify:proceed`).

Scope: 1 test file (~80-110 lines added/changed) + run records & counter-model receipt.
Risks: Step 7b bash must be extracted from `.claude/commands/flow/auto.md` (not reimplemented); the artificial delay check must exceed `latency_floor_ms` (100ms) and `1.5x` baseline to prove genuine red-first behavior; production `lib/cicd/config.py` default stays `"review"`.

### Lanes for this change

| Lane | Status | Values / notes |
|---|---|---|
| Checkout | will test | linked worktree for this run + disposable consumer git repos in `tmp_path` |
| Harness | will test | claude install (Antigravity command-skill generator executing real Step 7b bash from `.claude/commands/flow/auto.md`; codex install not covered - test-only change) |
| Driver | not applicable | test-only change; no driver dispatch logic changed |
| Coordination | not applicable | no coordination lock or admission logic changed |
| CI provider | not applicable | no CI provider logic changed |
| Project state | will test | a repository that has adopted a feature's file or record (consumer `.claude/cicd.yml` with `on_latency_regression: ignore` and default `review`) and one that has not (disposable consumer repo without CPP files) |
| Toolchain version | will test | the host or container's installed versions (host Python 3.11 + `uv` child runtime); CI's pinned uv and Python checked by Woodpecker CI |
| Clone shape | not applicable | no git-history or clone-depth logic changed |
| Run location | will test | invoked from the CPP root and from another directory (Step 7b invoked from `tmp_path` outside consumer and CPP roots) |
| Gate target | will test | a consumer with its own interpreter and path (disposable consumer repo with decoy `lib/cicd.py` and `./scripts/smoke.sh`; cpp itself tested via `make verify`) |
| Wave role state | not applicable | no wave role state logic changed |
| CI shape identity | will test | non-root local qualification via `codex-review-run.sh` (`CI_SHAPE: GOOD`); uid 0 image checked by CI |
| Source permissions | will test | `umask 022` |
| Home and temporary paths | will test | isolated `iso_home` and `tmp_path` fixtures |
| Tool discovery | will test | `uv_child_env()` `PATH` and `wrap_bin/uv` shim in `tests/test_antigravity_command_skills.py` |
| CI environment | not applicable | no CI-env-dependent behavior changed |
