# Lanes Demonstrated: Issue #2175 (AGY 1.6.2 exact pin)

Companion verification ledger for `docs/flow-runs/issue-2175.md`.

## Demonstrated Lanes

| Lane | Planned | Demonstrated evidence |
|---|---|---|
| Checkout | will test (main checkout / linked worktree) | Linked worktree: this flow run and `tests/test_agy_run.py::test_cli_refuses_tmpdir_inside_linked_worktree_git_dir`, `test_cli_refuses_output_inside_linked_worktree_git_dir`, `test_linked_worktree_ask_and_review`. Main checkout: `tests/test_agy_run.py` standard `repo` fixture tests (130/130 passed in `make agy-run-check`). |
| Harness | will test (Claude install / Codex install) | Claude install: `tests/test_flow_helpers_install.py` (89 passed in full pre-review suite) + `tests/test_antigravity_capability_integration.py` (18 passed on committed 1.6.2 head). Codex install: `umask 022 && make codex-skills`, `make codex-skills-check`, `tests/test_antigravity_codex_parity.py` (37/37 passed), and `tests/test_codex_ask.py::test_codex_baseline_attribution_reproduces_reachable_commits_and_catches_stale_commit` (2/2 passed). |
| Driver | not applicable | Pin change is in `agy-run` / `probe_native`, not delegated driver command parity. |
| Coordination | not applicable | `agy-run` has no Kyle coordination path. |
| CI provider | not applicable | No CI provider detection logic changed. |
| Project state | not applicable | No per-project adoption file changed. |
| Toolchain version | will test (host installed / CI pinned) | Host Python 3.11.18 + uv: verified via focused suites (`make agy-run-check`, `make test-agy-native-probe`, `test_antigravity_codex_parity.py`, `test_codex_ask.py` baseline provenance) and `CI_SHAPE_REVIEW: GOOD` (both `depth-1` and `depth-1-tree-0` local clone lanes). Full gate on final rebased head runs under `test-slot.sh` rev 3 (`umask 022`); CI pinned image runs on Woodpecker after push. |
| Clone shape | not applicable | No git clone-shape handling changed (`ci-shape-check.py` `depth-1` and `depth-1-tree-0` both passed `GOOD`). |
| Run location | will test (CPP root / another directory) | `tests/test_agy_run.py` exercises both repo-root and external `tmp_path` invocations (`_cli(..., cwd=tmp_path)`, `controls/agy-run` runs from external case dirs; 130/130 + 29/29 control cases passed). |
| Gate target | not applicable | Does not change consumer-runtime target routing. |
| Wave role state | not applicable | Does not touch `flow-wave-registry.sh`. |
| CI shape identity | not covered (uid 0) | Local non-root tier ran (`CI_SHAPE: GOOD`); uid 0 pinned container tier stays `CI_SHAPE_ROOT: UNKNOWN` locally (`make ci-shape-check` opt-in). |
| Source permissions | will test (`umask 022`) | Normalized tracked modes (`chmod g-w`), rebuilt `codex/skills/` under `umask 022`, derived `codex-baseline.json` via `controls/antigravity-skill-build/tools/attribute-input-delta.py` (all 4 candidate rows mode `420` / `0644`), verified by `tests/test_antigravity_codex_parity.py` under both `0o022` and `0o002` masks (37/37 passed). |
| Home and temporary paths | will test (HOME / TMPDIR) | `tests/test_agy_run.py` exercises private/allowlisted `HOME`, `TMPDIR` inside checkout/linked-git-dir, and symlinked output/TMPDIR paths (130/130 passed). |
| Tool discovery | will test (host PATH / minimal PATH) | Minimal staged PATH: `tests/test_agy_run.py` (`_fake_path_env`) and `controls/agy-run` (29/29 cases PASS). Host PATH: live `agy 1.6.2` local/static + L1-L5 + `status --json` (`docs/measurements/agy-run/2026-12-22-live-1.6.2.md`). |
| CI environment | not applicable | No pytest rich-diff or CI-env branching changed. |

## Readers Verified

- `scripts/agy-run.py` (and `/agy:{ask,code_review,exec,status}`): verified by `make agy-run-check` (130 pytest + 29 control cases + blind anchor) and live `status --json`, L3 `ask`, L4 planted-write, L5 `code-review` on `agy 1.6.2`.
- `lib/host_update/probe_native.py` & `scripts/agy-native-probe.py`: verified by `make test-agy-native-probe` (337 pytest + control) and `tests/test_agy_native_probe_callbacks.py` (23 pytest, asserting exact `[["--version"], ["--version"], ["--version"]]` calls on `1.6.3` mismatch).
- `controls/agy-run/run-case.py` & `controls/agy-run/cases/*/case.fixture`: verified by `make agy-run-check` (all 29 GOOD/BAD cases PASS against real runner and blind anchor).
- `scripts/codex-skill-sync.py` & `controls/antigravity-skill-build/codex-baseline.json`: verified by `make codex-skills-check`, `tests/test_antigravity_codex_parity.py` (37 passed), and `tests/test_codex_ask.py` baseline provenance check (2 passed).
- `scripts/flow-helpers-install.sh`: verified by `tests/test_flow_helpers_install.py` and `tests/test_antigravity_capability_integration.py` (18 passed).
