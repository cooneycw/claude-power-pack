<!-- lanes-demonstrated run=9776c550e2674dca9a7876f17b1b0f5e plan=d95d09e6abe5dc8a074e9e4301c79bf611512b4092d5a7804b304c2654821ab3 -->

| Lane | Result | Evidence |
|---|---|---|
| Checkout | passed | Linked worktree (`../claude-power-pack-issue-2197-security-counter-model-full-scope-live-receipts-ne`: targeted pytest and the slotted `flow-finish-gate.sh` on 26e4b2bf, 17695 passed) plus fixture-built temporary repositories (`_identity_repo`, `_treeless_delta_clone`); the main checkout was not run directly |
| Harness | passed | Claude install: canonical `scripts/counter-model-receipt.py`. Codex install: `make codex-skills` regenerated the `flow-*` script mirrors, byte-identical to the source (`cmp`), and `tests/test_antigravity_codex_parity.py` gave 37 passed on the re-derived baseline |
| CI provider | passed | Woodpecker PR pipeline 4466 on 26e4b2bf, `success` (counter-model-enrolment and negative-controls on this branch); GitHub Actions not exercised |
| Project state | passed | Adopted with receipts: census `validate --required` over 651 committed receipts identical to main's verifier. Not adopted: `test_absent_receipt_path_component_still_reads_not_enrolled` and `test_enrolment_only_still_reads_not_enrolled_when_a_component_is_absent` in the gate. Optional identities absent: `test_a_receipt_without_the_optional_identities_is_still_accepted` |
| Toolchain version | passed | Host Python 3.11 with uv (local pytest and the slotted gate); CI's pinned uv and Python in Woodpecker PR pipeline 4466 |
| Clone shape | passed | Full clone (worktree and fixtures). Depth-1 with `filter=tree:0`, then `--unshallow`, then the real `prepare-default-ref --fetch`: `test_a_delta_partial_receipt_verifies_offline_after_the_real_ci_preparation`; treeless partial-pair tests in `tests/test_counter_model_review.py`; the Woodpecker treeless clone in pipeline 4466 |
| Run location | passed | From the CPP root (`flow-finish-gate.sh`, census) and with `repo_root` pointing at fixture repositories outside it (identity matrix, treeless clone tests) |
