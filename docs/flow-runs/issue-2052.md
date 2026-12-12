# Flow run record - issue #2052

HISTORICAL RECORD of what was agreed BEFORE the code was written, at the base SHA
each run below names. It is not a description of the shipped system, it is not a
second statement of the issue contract or of a Tier 3 spec, and it does not
graduate. APPEND-ONLY (#1320): each /flow:auto run adds its own `## Run <n>`
section; nothing earlier is edited, and every check reads only its own run.

<!-- flow-run n=1 id=857b746226764fd78d69ee62d7c5248d -->
## Run 1

- Run-id:            857b746226764fd78d69ee62d7c5248d
- Run-start:         b3a4c184eba5d5f140783a13616c1008744bf5f2
- Issue:             #2052
- Base SHA:          b3a4c184
- Necessity verdict: Still needed
- Approval:          granted
- Approver:          cicd wave orchestrator (kyle-cli-helper_v3, owner-delegated, authority-model orchestrator-only), GATE #2052 option 2 APPROVED as plan (C), mailbox rev 16, 2026-12-12
- Recorded at:       2026-12-12T10:03:38Z

### Section B evidence
Scoped to option 2 of the issue by the master's K1329 step 4. The control controls/antigravity-skill-install-fidelity is untouched since filing (2026-12-12T06:00:43Z); #2039 (PR #2054, b3a4c184) changed only the pytest fixture, which this control never uses. Measured on this host: the control's peak HOME is 9.33 MB (a sampled lower bound); good-refresh took 55.4 s and 41.9 s with HOME on disk and 15.3 s and 17.4 s in a throwaway prototype with only HOME on /dev/shm, both exit 0.

### Section C - the approved plan
1. `tests/install_home.py` - a shared `scratch_home(base, floor, prefix)` helper: the #2039 guard (`tmpfs_root`, read-only refusal unchanged) at a caller-chosen floor, holder creation with the OSError fallback, removal, and the leftover assertion.
2. `tests/conftest.py` - the `install_home` fixture delegates to `scratch_home` at its unchanged 2 GiB floor; behaviour and existing tests unchanged.
3. `controls/antigravity-skill-install-fidelity/run-case.py` - HOME from `scratch_home` at a 32 MiB floor; the source stays on disk; nothing is printed about the route, since the case's streams feed the verdict.
4. `tests/test_install_home_and_shared_source.py` - committed cases: `scratch_home` tmpfs route at a custom floor, fallback below the floor, holder-creation failure, cleanup, and a simulated ENOSPC on the control's HOME that must make the case fail loudly (an unresolved verdict), never a changed GOOD or BAD.
5. `docs/measurements/host-update-test-cost-2039.md` - a #2052 section: good-refresh and the scoped control run, before and after, and the CI step-duration observation.

Scope: 5 files, none new.
Risks: CI's 64 MB /dev/shm is shared within a step container (the 32 MiB floor falls back to disk); a filling tmpfs mid-case (covered by the loud-failure case); verdict drift (scoped strict comparison of verdicts and anchor lines, base against candidate).

### Lanes for this change
| Lane | Answer |
|---|---|
| Checkout | will test - linked worktree (targeted runs, scoped strict comparison, finish gate) |
| Harness | not applicable - no command or skill mirror is touched |
| Driver | not applicable - no driver surface changes |
| Coordination | not applicable - no coordination path is read |
| CI provider | will test - Woodpecker PR pipeline; the negative-controls step duration against recent main is recorded as an observation |
| Project state | not applicable - no adopted file or record is read |
| Toolchain version | not covered - host uv/Python locally, CI's pinned image only through the pipeline |
| Clone shape | not applicable - the control archives HEAD into its own owned history |
| Run location | not applicable - run-case resolves ROOT from its own path |
| Gate target | not applicable - CPP itself only |
| Wave role state | not applicable - no wave registry is read |
| CI shape identity | not covered - no ci-shape receipt is planned |
| Source permissions | will test - umask 022 runs |
| Home and temporary paths | will test - the tmpfs route and the fallback each have a committed case; the control runs on both on this host and in CI |
| Tool discovery | not applicable - no new external tool |
| CI environment | will test - CI=true only through the pipeline |
| Reader: check-negative-controls.py (the control's case verdicts and anchor lines) | will test - scoped strict comparison base against candidate, on the real control, not a stand-in |
