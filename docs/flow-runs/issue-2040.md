# Flow run record - issue #2040

HISTORICAL RECORD of what was agreed BEFORE the code was written, at the base SHA
each run below names. It is not a description of the shipped system, it is not a
second statement of the issue contract or of a Tier 3 spec, and it does not
graduate. APPEND-ONLY (#1320): each /flow:auto run adds its own `## Run <n>`
section; nothing earlier is edited, and every check reads only its own run.

<!-- flow-run n=1 id=b3064b386ec349e29f373865d7262537 -->
## Run 1

- Run-id:            b3064b386ec349e29f373865d7262537
- Run-start:         a4ac1e187d69a6bb1cf66b6d838ee180bef4f1d2
- Issue:             #2040
- Base SHA:          a4ac1e18
- Necessity verdict: Still needed
- Approval:          granted
- Approver:          the owner (interactive session reply "approved")
- Recorded at:       2026-12-11T12:14:24Z

### Section B evidence
commits: none touching tests/test_flow_wave_mailbox.py, tests/test_flow_finish_gate.py,
tests/test_flow_wave_registry.py, scripts/flow-wave-mailbox.sh, scripts/flow-finish-gate.sh
since 2026-12-11T12:01:15Z. PRs: #2037 (release base, unrelated). Duplicates/superseding:
none; related open issues #2030, #1937, #1964 stay separately owned. No sibling worktree
has unpushed commits on these paths.

### Section C - the approved plan
1. `tests/test_flow_wave_mailbox.py` - add bounded transition helpers (watch between polls, heartbeat stamps, daemon inner-watch cycles with after-trigger accounting) and replace the 14 direct ordering sleeps, the :2390 post-kill guess and the pytester reaper fixture's 2 s window; keep :2492 as a documented observation window; commit helper tests for early death, timeout and wrong process.
2. `tests/test_flow_finish_gate.py` - replace the :3815 late-writer 0.5 s wait with a process-group drain and the :4286 0.3 s wait with a sleep-30 descendant check.
3. `docs/measurements/issue-2040-ordering-waits.md` - per-site dispositions, red/green demonstrations, 10x matched parallel repetitions and matched before/after module wall time.

Scope: 3 files, ~250-350 lines. Risks: distinct-pid cycle counting assumes inner watches live >= 1 s; /proc is Linux-only (already relied on); some sites trade speed for stronger evidence; host load makes wall time noisy (A/B interleaved).

### Lanes for this change
| Lane | Answer | Values |
|---|---|---|
| Checkout | will test | linked worktree (this run); main checkout not covered - no layout-dependent code |
| Harness | not applicable | test-internal waits only |
| Driver | not applicable | test-internal waits only |
| Coordination | not applicable | finish-gate coordination stubs unchanged |
| CI provider | not applicable | no provider parsing touched |
| Project state | not applicable | no adopted-file behaviour touched |
| Toolchain version | will test | the host or container's installed versions (locally); CI's pinned uv and Python (PR CI) |
| Clone shape | not applicable | no history reads |
| Run location | not applicable | tests already pin cwd |
| Gate target | not applicable | no runner change |
| Wave role state | not applicable | role-state semantics unchanged; only observation of them |
| CI shape identity | not applicable | neither module is ci-shape enrolled |
| Source permissions | not applicable | no source-mode dependence |
| Home and temporary paths | not applicable | tmp_path fixtures unchanged |
| Tool discovery | not applicable | no new binaries |
| CI environment | will test | CI unset (locally); CI=true (PR CI) |
