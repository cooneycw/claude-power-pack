<!-- flow-run n=1 id=b3064b386ec349e29f373865d7262537 -->
## Run 1 - issue #2040 as read

EVIDENCE OF WHAT THIS RUN READ, not a second statement of the contract.
The issue is the authority; read it. This copy exists so a later check can
report that the source moved. It does not graduate.

- Issue:        #2040
- Read at:      2026-12-11T12:09:45Z
- updatedAt:    2026-12-11T12:01:15Z   (context only - moves on comments and labels)
- Body digest:  1fda30cead2aaf9c1858bd4d7b159e4465cc65350aca040ab7260b13331b79da   (sha256 of the FULL body; the verdict keys on this)
- Stored bytes: 5544 of 5544 (cap 16384)

### Body as read
Tier: 2

## Outcome

Reduce time spent waiting for unobserved transitions in `tests/test_flow_wave_mailbox.py` and `tests/test_flow_finish_gate.py` (plus any verified ordering guesses in `tests/test_flow_wave_registry.py` outside `#1937`) while preserving the behavioral, liveness, and deadline evidence those tests provide under parallel execution.

## Baseline context (at `a4ac1e18`, `v15.1.0`)

- `tests/test_flow_wave_mailbox.py` (`5,118` lines, `192` test definitions / `199` collected items) has `14` direct literal `time.sleep(>= 0.5)` sites totaling `46.5 s` before parametrization (including a `7 s` site parametrized across four modes at `:2168` and a `6 s` repeat-surfacing observation window at `:3659`). The module already defines `_wait_for`, `_pid_from`, and `_inner_watch` (`:1922`), and `scripts/flow-wave-mailbox.sh` `watch`/`supervise` accept whole-second `--timeout` and `--interval` (`:2533`, `:2600`, `:3250`).
- `tests/test_flow_finish_gate.py` (`4,762` lines, `161` definitions / `231` collected items) includes a `0.5 s` late-writer wait (`:3770`) and a `0.3 s` ordering sleep, alongside legitimate signal/deadline hold processes (`:4261`).
- `tests/test_flow_wave_registry.py` (`5,332` lines, `274` definitions / `319` collected items) already uses a socket-bind handshake on its 300-second child (`:692`) and a 50 ms fixture-controlled pause handshake (`:3070`); its `42m` clock-boundary race at `:3073–3080` is already owned by `#1937`, and finish-gate cancellation/lease survival is owned by `#1964`.

## Constraints

- Audit ordering waits regardless of duration (including sub-`0.5 s` sleeps and sleeps inside generated Python/shell fixtures) and require bounded evidence that the specific owned process reached the exact transition the assertion depends on. Where a timed wait remains, document the deadline, observation window, or process lifetime it exercises. A timeout, early child exit, wrong process, or skipped precondition must never satisfy readiness, and existing process ownership and cleanup must hold on success, failure, and timeout. Rationale: generic PID/heartbeat checks can pass too early — for example, mailbox `watch` stamps its heartbeat *before* the unread check (`scripts/flow-wave-mailbox.sh:2603`), so fresh-delivery tests need a completed empty first poll; registry-wipe (`:2840`) needs a witnessed registered state followed by a processed post-wipe cycle; the nested reaper witness (`:4300`, coordinated with `#2030`) must prove the inner watch was active and failed for the intended reason; and finish-gate's late-writer test (`:3770`) must wait for both the continued command and the trailing output reader rather than only the supervisor `done` marker.
- Keep cadence control in test fixtures and preserve public CLI arguments, integer timeout and heartbeat units, verdicts, exit statuses, lock scope, ownership checks, and the finish-gate admission boundary (`docs/agents/changed-output-readers.md`). Any demonstrated need for a new shipped timing seam requires explicit scope agreement and committed evidence for the affected verdict, and must be validated and isolated to tests. Rationale: `watch` uses integer `WAITED + INTERVAL` arithmetic and downstream repositories (`kyle`, `skillc`) consume these verdict markers and exit codes; a fractional sleep override or altered cadence can silently change timeout accounting or lock release behavior.
- Keep worker count (`scripts/pytest-workers.sh`) and `pytest-xdist` scheduler settings fixed (`load`) during measurement, and coordinate any change touching `test_flow_wave_mailbox.py:4295`'s `pytester` reaper subprocess with `#2030` rather than duplicating `#1937` or `#1964`. Rationale: `#1972` separately benchmarks `--dist worksteal`, and `#165`/`controls/census.md` rows `1, 15, 16, 82, 85` rely on `test_flow_wave_mailbox.py` directly because `flow-wave-mailbox.sh` has no separate `check-negative-controls.py` registration.

## Acceptance

- For each modified behavioral witness, identify the regression it detects and demonstrate its assertion failing on a known-bad input or historical fault and passing on the maintained path — including repeat-surfacing failure plus higher-revision wake (`:3659`), non-immediate release-during-watch plus bounded shutdown (`:2540`), owner-death live-owner control plus unreaped-zombie precondition (`:4851`), and finish-gate delayed-writer scratch recreation after cleanup (`:3770`). Verify multi-cycle observations via distinct completed cycles after the trigger rather than shortening them into single-shot checks.
- Record every selected node ID and outcome across 10 matched parallel repetitions of the modified modules with explicit expected skips and zero missing nodes, unexpected skips, timeouts, or internal errors.
- Report matched before/after wall time for the affected modules under fixed worker budget, prerequisites, and comparable load (claiming a full-suite `validate` improvement only if backed by matched full-suite runs), and pass `make verify`, CI-strict `scripts/check-negative-controls.py --strict`, and `make mutation-probe`.

## Proposed approach

Start with `tests/test_flow_wave_mailbox.py` and the two ordering waits in `tests/test_flow_finish_gate.py`. Reuse `_wait_for` (preserving its transient-`FileNotFoundError` tolerance and final-attempt error surfacing) and existing whole-second `--interval 1` / `--timeout` flags where integer cadence suffices, synchronizing test triggers on observable poll/command-entry markers instead of fixed sleeps.


<!-- end of body -->
