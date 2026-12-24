# Lanes demonstrated - issue #2163

<!-- lanes-demonstrated run=d9001784e36143a09224fcfb0e1b5dc7 plan=4506aead781766d3cfc6de80bfe734f84b82e5d2412a29bd1157015b8ecbb71d -->

| Lane | Result | Evidence |
|---|---|---|
| Checkout | passed | `tests/test_flow_wave_registry_shared_pid_claims.py` (disposable main checkout and linked worktree claims via `scripts/flow-worktree-claim.sh`) |
| Harness | passed | `tests/test_flow_wave_registry_shared_pid_claims.py`, `tests/test_flow_wave_registry.py`, `controls/antigravity-skill-build` (`PASS`) (Claude, Codex, and AGY registrations + mirror parity) |
| Project state | passed | `tests/test_flow_wave_registry_shared_pid_claims.py` (disposable git repos with and without registered claims) |
| Clone shape | passed | `CI_SHAPE_REVIEW: GOOD` across `depth-1` and `depth-1-tree-0` clone lanes plus full disposable repo tests |
| Run location | passed | `tests/test_flow_wave_registry_shared_pid_claims.py` (invoked with explicit `--repo` from `tmp_path` outside CPP root and from repo root) |
| Wave role state | passed | `tests/test_flow_wave_registry_shared_pid_claims.py` + `tests/test_flow_wave_registry.py` (fresh, active, and released roles + shared-PID AGY/Codex siblings) |
| Source permissions | passed | `tests/test_flow_wave_registry_shared_pid_claims.py` + fresh `umask 022` clone baseline re-derivation (`controls/antigravity-skill-build` `PASS`) |
| Home and temporary paths | passed | `tests/test_flow_wave_registry_shared_pid_claims.py` (disposable `tmp_path` registry and `HOME`, zero mutations to host registry or `$HOME`) |
| CI environment | passed | `CI_SHAPE_REVIEW: GOOD` + `controls/flow-wave-registry*` negative controls (`PASS`) + `binary-guards: ok` |
