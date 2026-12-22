<!-- flow-run n=1 id=62cfd33b131d46d087cfeba6fb5a94bd -->
## Run 1 - issue #2175 as read

EVIDENCE OF WHAT THIS RUN READ, not a second statement of the contract.
The issue is the authority; read it. This copy exists so a later check can
report that the source moved. It does not graduate.

- Issue:        #2175
- Read at:      2026-12-22T11:37:21Z
- updatedAt:    2026-12-21T15:22:38Z   (context only - moves on comments and labels)
- Body digest:  f5dc146d51cdc5bfb1d90d19ed119fe50206fa06244a4360d9d762edf0cb2986   (sha256 of the FULL body; the verdict keys on this)
- Stored bytes: 750 of 750 (cap 16384)

### Body as read
Host Antigravity CLI (`agy`) was updated from `1.5.30` to `1.6.1`. Following the exact-pin re-measurement recipe in `docs/scripts/agy-run.md` (#2068):

- Re-measure `agy 1.6.1` live (L1 stream shape, L2 deny rules alone, L3 `ask`, L4 planted-write control, L5 `code-review` + `counter-model-receipt.py parse`, plus `status --json`).
- Update `AGY_PINNED_VERSION` in `lib/agy_run.py` to exact `1.6.1` and refresh `lib/agy_run.MANIFEST.sha256`.
- Update `tests/test_agy_run.py`, `tests/test_agy_native_probe_callbacks.py`, `tests/test_agy_native_probe_gate.py`, `controls/agy-run/`, command/script docs, and `controls/antigravity-skill-build/codex-baseline.json`.
- Record the live measurements in `docs/measurements/agy-run/2026-12-21-live-1.6.1.md`.

<!-- end of body -->
