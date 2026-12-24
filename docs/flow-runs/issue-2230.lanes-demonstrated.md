# Lanes demonstrated - issue #2230

<!-- lanes-demonstrated run=631babe4605841069a8d8b79890f9906 plan=06f340d8ac2e3323223496b2aae187ae281f1c70edb086806fc799e102564a41 -->

| Lane | Result | Test or observation |
|---|---|---|
| Checkout | passed | Developed in a linked worktree and reviewed/receipted in a standalone clone; `tests/test_counter_model_packet_version.py` exercises disposable repos, and `proxVMpretest50` runs full suite and controls against fresh checkout. |
| Harness | passed | `tests/test_counter_model_packet_version.py::test_installed_flow_helpers_bundle_writes_and_validates_bound_packet` (copied plugin bundle via `flow-helpers-install.sh`, `FLOW_HELPERS_MANIFEST: verified`, AGY + Claude bound packets), `tests/test_flow_helpers_install.py` (90 passed), `tests/test_codex_skill_sync.py` (231 passed), `controls/flow-helpers-install` (`PASS`), `make codex-skills-check` (80 Codex skills in sync), and `controls/antigravity-skill-build --strict` (`PASS`). |
| CI provider | not run | Woodpecker PR pipeline (`validate`, `ci-shape`, `runner-replay`, `negative-controls`) runs after push. |
| Project state | passed | `tests/test_counter_model_packet_version.py` tests both fresh disposable repositories without prior receipts and `validate --dir docs/measurements/counter-model` over all 665+ committed historical receipts; `controls/counter-model-agy --strict` (`PASS`, including 3 new packet cases and untouched anchors). |
| Toolchain version | passed | Host Python 3.11 + `uv` with stub AGY `9.9.9` and Claude packet fixtures in `tests/test_counter_model_packet_version.py` (32 passed) plus `proxVMpretest50` full pytest suite; Woodpecker exercises pinned CI toolchain on push. |
| Clone shape | passed | Full clone plus `CI_SHAPE: GOOD` (`depth-1` and `depth-1-tree-0` clone lanes, `666s` at `7ff88c26`); Woodpecker `ci-shape` runs on push. |
| Run location | passed | `tests/test_counter_model_packet_version.py` invokes `scripts/counter-model-receipt.py` from external working directories against disposable targets via `--dir` / `--file`; static checks, negative controls, and `--enrolment-only` run from checkout root. |
| CI shape identity | not run | Demonstrated by the PR pipeline, recorded in the PR body. |
| Source permissions | passed | `umask 022` enforced for standalone clone, `make codex-skills`, `attribute-input-delta.py`, and `controls/antigravity-skill-build`; ambient `umask 0002` exercised in linked worktree pytest runs (`tests/test_counter_model_packet_version.py` 32 passed, `tests/test_codex_skill_sync.py` 231 passed); `tests/test_counter_model_packet_version.py::test_snapshot_json_object_traverses_search_only_0100_ancestor` exercises owner `0100` search-only ancestor permissions; Woodpecker `ci-shape` runs under `umask 000`. |
| Home and temporary paths | passed | `tests/test_counter_model_packet_version.py` uses disposable `tmp_path` homes, isolated packet paths outside the reviewed checkout, and refuses symlink/directory/`..` traversal. |
| CI environment | not run | `CI` unset locally and on `proxVMpretest50`; `CI=true` runs on Woodpecker PR pipeline. |
