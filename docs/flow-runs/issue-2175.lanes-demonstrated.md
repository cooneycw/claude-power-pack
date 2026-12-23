# Lanes Demonstrated: Issue #2175 (AGY 1.6.2 exact pin)

Companion append-only verification and reader-accounting ledger for
`docs/flow-runs/issue-2175.md` (the approved plan record itself is immutable
after baseline stamping).

## Demonstrated Lanes

| Lane | Planned | Demonstrated evidence |
|---|---|---|
| Checkout | will test (main checkout / linked worktree) | Linked worktree: this flow run (verified out-of-repo worktree) and `tests/test_agy_run.py::test_cli_refuses_tmpdir_inside_linked_worktree_git_dir`, `test_cli_refuses_output_inside_linked_worktree_git_dir`, `test_linked_worktree_ask_and_review`. Main checkout: `tests/test_agy_run.py` standard `repo` fixture tests (130/130 passed in `make agy-run-check`). |
| Harness | will test (Claude install / Codex install) | Claude install: `tests/test_flow_helpers_install.py` (passed in full pre-review suite, 17,429 passed) and `tests/test_antigravity_capability_integration.py` (passed on committed 1.6.2 head). Codex install: `umask 022 && make codex-skills`, `make codex-skills-check`, `tests/test_antigravity_codex_parity.py` (37/37 passed), and `tests/test_codex_ask.py::test_codex_baseline_attribution_reproduces_reachable_commits_and_catches_stale_commit` (2/2 passed). |
| Driver | not applicable | Pin change is in `agy-run` / `probe_native`, not delegated driver command parity. |
| Coordination | not applicable | `agy-run` has no Kyle coordination path. |
| CI provider | not applicable | No CI provider detection logic changed. |
| Project state | not applicable | No per-project adoption file changed. |
| Toolchain version | will test (host installed / CI pinned) | Host Python 3.11.18 + uv: verified via `make agy-run-check`, `make test-agy-native-probe`, `test_antigravity_codex_parity.py`, `test_codex_ask.py`, `CI_SHAPE_REVIEW: GOOD` (`depth-1` and `depth-1-tree-0` local clone lanes), and full pre-review suite (`17,429 passed, 38 skipped, 1 pre-existing procfs ESRCH flake #2195`). Pinned CI container image runs on Woodpecker upon PR push. |
| Clone shape | not applicable | No git clone-shape handling changed (`ci-shape-check.py` `depth-1` and `depth-1-tree-0` both `GOOD`). |
| Run location | will test (CPP root / another directory) | `tests/test_agy_run.py` exercises both repo-root and external `tmp_path` invocations (`_cli(..., cwd=tmp_path)`); `controls/agy-run` runs from external case directories (130/130 pytest + 29/29 controls passed). |
| Gate target | not applicable | Does not change consumer-runtime target routing. |
| Wave role state | not applicable | Does not touch `flow-wave-registry.sh`. |
| CI shape identity | not covered (uid 0) | Local non-root tier ran (`CI_SHAPE: GOOD`); uid 0 pinned container tier stays `CI_SHAPE_ROOT: UNKNOWN` locally (`make ci-shape-check` opt-in). |
| Source permissions | will test (`umask 022`) | Normalized tracked modes (`chmod g-w`), rebuilt `codex/skills/` under `umask 022`, derived `codex-baseline.json` via `controls/antigravity-skill-build/tools/attribute-input-delta.py` (all 4 candidate rows mode `420` / `0644`), verified by `tests/test_antigravity_codex_parity.py` under both `0o022` and `0o002` masks (37/37 passed). |
| Home and temporary paths | will test (HOME / TMPDIR) | `tests/test_agy_run.py` exercises private/allowlisted `HOME`, `TMPDIR` inside checkout/linked-git-dir, and symlinked output/TMPDIR paths (130/130 passed). |
| Tool discovery | will test (host PATH / minimal PATH) | Minimal staged PATH: `tests/test_agy_run.py` (`_fake_path_env`), `tests/test_agy_native_probe_gate.py::test_real_native_version_callback_refuses_unpinned_agy_through_gate`, and `controls/agy-run` (29/29 cases PASS). Host PATH: live `agy 1.6.2` local/static + L1-L5 + `status --json` (`docs/measurements/agy-run/2026-12-22-live-1.6.2.md`). |
| CI environment | not applicable | No pytest rich-diff or CI-env branching changed. |

## Reader Accounting (Append-Only, Post-Approval)

Every consumer of the changed `AGY_PINNED_VERSION` (`1.6.2`), runner packet
version/readiness fields, mismatch diagnostics, manifest digest (`45ed7dcd...`),
and generated Codex mirror digests:

| Reader | Expected 1.6.2 behaviour | Verification |
|---|---|---|
| `scripts/agy-run.py` | Accepts exact `1.6.2`; refuses `1.5.30`, `1.6.1`, `1.6.3`, `9.9.9` by name; emits `agy_version: "1.6.2"` and `pinned_version: "1.6.2"`. | `make agy-run-check` (130 pytest + 29 controls) + live `status --json`, L3, L4, L5 on `agy 1.6.2`. |
| `.claude/commands/agy/{ask,code_review,exec,status,help}.md` | Documents exact `1.6.2` pin, configured vs live-observed deny scope, and network-isolation warning without overstatement. | Read-back + `make codex-skills-check` + `tests/test_antigravity_codex_parity.py` + `check-unicode-dashes.py`. |
| `lib/host_update/probe_native.py` | `version`, `help_text`, and `skill_run` each call `agy --version` and raise `ProbeFailed("agy --version did not report the pinned 1.6.2")` on `1.6.3` before any help or skill call. | `tests/test_agy_native_probe_callbacks.py` (23 passed, asserting exact `[["--version"]] * 3`). |
| `scripts/agy-native-probe.py` | Gate prints `AGY_PROBE_GATE: authorized ...` then `AGY_PROBE: failed - agy --version did not report the pinned 1.6.2` and exits 1 when real `probe_native.version` sees `1.6.3`. | `make test-agy-native-probe` (including `test_real_native_version_callback_refuses_unpinned_agy_through_gate`). |
| `controls/agy-run/run-case.py` & `controls/agy-run/cases/*/case.fixture` & `anchors/blind.py` | All 29 GOOD/BAD cases pass against real runner (`1.6.2` accepted; `1.6.3` and `9.9.9` refused); blind anchor (`db92d59c...`) fails BAD cases. | `make agy-run-check` (29/29 PASS). |
| `scripts/flow-helpers-install.sh` | Verifies installed `agy_run.py` against `lib/agy_run.MANIFEST.sha256` (`45ed7dcd...`). | `tests/test_flow_helpers_install.py` + `tests/test_antigravity_capability_integration.py`. |
| `scripts/codex-skill-sync.py` & `controls/antigravity-skill-build/codex-baseline.json` | Mirrors `lib/agy_run.py` (`45ed7dcd...`) and `lib/agy_run.MANIFEST.sha256` (`e7c3eec0...`) into `flow-doctor` and `flow-repair` at mode `0644` (`420`), attributed to reachable ancestor `source_commit`. | `umask 022 && make codex-skills-check`, `tests/test_antigravity_codex_parity.py` (37 passed), `tests/test_codex_ask.py` baseline provenance check (2 passed). |
