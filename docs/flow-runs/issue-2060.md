# Flow run record - issue #2060

HISTORICAL RECORD of what was agreed BEFORE the code was written, at the base SHA
each run below names. It is not a description of the shipped system, it is not a
second statement of the issue contract or of a Tier 3 spec, and it does not
graduate. APPEND-ONLY (#1320): each /flow:auto run adds its own `## Run <n>`
section; nothing earlier is edited, and every check reads only its own run.

<!-- flow-run n=1 id=94c4137a03b444c49912e1119ca44967 -->
## Run 1

- Run-id:            94c4137a03b444c49912e1119ca44967
- Run-start:         4c39767fa3d5aa2f402f305d4b490fe852ed6045
- Necessity verdict: Still needed
- Approval: granted
- Approver: orchestrator GO #2060

### Section B evidence
Inspected `lib/agy_run.py` (`check_version()` lines 210-224, `_launch_and_judge()` lines 559-610, `_judge()` lines 619-668), `controls/agy-run/`, `docs/scripts/agy-run.md`, `controls/census.md`, and `tests/test_agy_run.py` at `4c39767fa3d5aa2f402f305d4b490fe852ed6045`. Measured `agy 1.5.30` (SHA-256 `54665b3dac7445b08a0c2807e6db12de03ff5872e3d3adb59f8a0a8b1ead9c78`) headless without touching operator credentials: (1) `agy login --status` exits 1 in ~0.13s with `Error: not signed in; run 'agy login' to sign in` on an isolated unsigned-in environment (`HOME` + `XDG_*` including `XDG_RUNTIME_DIR`) and exits 0 in ~0.25-0.29s when signed in; (2) `agy -p ... --output-format stream-json --disable-slash-commands --sandbox --print-timeout 3s --settings ...` emits `Authentication required. Please visit the URL to log in:` plus an OAuth URL to stderr at +0.18s and hangs waiting for browser sign-in (`Waiting for authentication (timeout 60s)...`), ignoring `--print-timeout`; (3) `lib/agy_run.py:630` echoes `proc.stderr.strip()[:300]` on non-zero exits, leaking raw stderr instead of returning a fixed recognised diagnostic.

### Section C - the approved plan
1. `lib/agy_run.py` - add `NOT_SIGNED_IN_REFUSAL` and closed diagnostic constants; add `check_login()` (`agy login --status` with allowlisted env and `AGY_CLI_DISABLE_AUTO_UPDATE=true`, inspecting only return code and closed stderr markers without ever echoing stdout or stderr); replace blocking `subprocess.run()` in `_launch_and_judge()` with streaming `_run_agy_process()` that terminates immediately on recognised mid-run interactive auth prompts while preserving stdout/egress capture; replace raw `proc.stderr.strip()[:300]` echoing in `_judge()` with closed-table diagnostic classification (`_classify_failure()`) and handle auth failure `result.error` values without echoing raw stderr.
2. `docs/measurements/agy-run/2026-12-14-not-signed-in-1.5.30.md` - record version-stamped `agy 1.5.30` live and static measurement of unsigned-in signals (`agy login --status` and `agy -p`), with zero raw OAuth URLs, account emails, or hostnames.
3. `docs/scripts/agy-run.md` - document the pre-flight login status check, fast-fail mid-run auth prompt refusal, and closed diagnostic stderr handling.
4. `controls/census.md` - update row 151 (`agy-run.py`) to include not-signed-in refusal and non-echoing failure diagnostics.
5. `controls/agy-run/fake-agy.py.tmpl` - support `login --status` (recording `login-record.json`), mid-run hanging auth prompt simulation, and non-zero exit with raw stderr alongside valid streams.
6. `controls/agy-run/run-case.py` - add `forbid_refusal`, `max_seconds`, and `no-model-run` witness assertions so BAD cases prove raw stderr is never echoed, fast-fail timing holds, and pre-flight refusal does not launch the model call.
7. `controls/agy-run/control.json` - register `bad-not-signed-in`, `bad-not-signed-in-prompt`, and `bad-generic-failure-no-raw-stderr` and update `limits`.
8. `controls/agy-run/cases/stderr-egress-suppression/case.fixture` - update expected refusal to verify `agy exited 1` and `also search_web: web search EGRESS` while forbidding raw stderr echo (`EGRESS proxy timeout`).
9. `controls/agy-run/cases/not-signed-in/case.fixture` - negative-control case for pre-flight `agy login --status` exit 1 refused by name without launching the model call or echoing raw stderr.
10. `controls/agy-run/cases/not-signed-in-prompt/case.fixture` - negative-control case for mid-run hanging OAuth prompt refused quickly by name without echoing raw stderr or the OAuth URL.
11. `controls/agy-run/cases/generic-failure-no-raw-stderr/case.fixture` - negative-control case for generic non-zero failure refusing without echoing planted raw stderr.
12. `tests/test_agy_run.py` - add unit and fake-agy tests covering pre-flight not-signed-in, env allowlist across version/login/model phases, fast-fail mid-run hanging auth prompt, expired-token and result-error auth failures, fixed recognised diagnostics vs generic non-zero refusal with zero raw stderr echo, and updated egress-after-nonzero assertion.

### Lanes for this change

| Lane | Disposition |
|---|---|
| Checkout | will test - standalone temp repos and linked worktree fixtures |
| Harness | not applicable - runner library, negative controls, docs, and unit tests only |
| Driver | not applicable - no delegated driver changes |
| Coordination | not applicable - standalone CPP library with no cross-repo coordination |
| CI provider | not covered - local targeted checks only until authorized finish gate and PR |
| Project state | not applicable - no project receipt changes |
| Toolchain version | will test - the host or container's installed versions; CI's pinned uv and Python not covered until PR |
| Clone shape | not applicable - local git repos and linked worktrees only |
| Run location | will test - invoked from the cpp root and from another directory |
| Gate target | not covered - targeted checks only until authorized finish gate slot |
| Wave role state | not applicable - no wave registry changes |
| CI shape identity | not applicable - no CI shape changes |
| Source permissions | will test - read-only snapshot mode bits and zero-write git metadata checks |
| Home and temporary paths | will test - isolated HOME/XDG, operator HOME preservation, and self-cleaning TMPDIR |
| Tool discovery | not applicable - uses fake agy injected on PATH |
| CI environment | not covered - local targeted checks only until authorized gate |

Reader: `/agy:ask`, `/agy:code_review`, `scripts/agy-run.py`, and `controls/agy-run` consume `lib/agy_run.py`.

<!-- flow-run n=2 id=a40c04ad992742b3a3b7d39083aca7a9 -->
## Run 2

- Run-id:            a40c04ad992742b3a3b7d39083aca7a9
- Run-start:         4c61eea9506d8f9c31c8e46b650b677c0c45bd86
- Necessity verdict: Still needed
- Approval: granted
- Approver: orchestrator GO #2060 pass-4

### Section B evidence
Codex Pass 3 review on `4c61eea9506d8f9c31c8e46b650b677c0c45bd86` identified three remaining edge cases: (1) `lib/agy_run.py:861-868` constructs the incremental stderr decoder after `Popen()` and before `try ... finally`, leaving an uncovered interrupt window; (2) `lib/agy_run.py:1064` echoes raw `t["name"]` in `[tools seen: ...]` and `_SAFE_TOKEN_RE.match()` at lines 556, 590, and 1054 accepts trailing newlines; (3) `scripts/agy-run.py:37,44` uses `argparse` `type=int` for `--timeout`, returning exit 2 on `nan`/`inf`/`-inf` instead of exit 3 via `_validate_timeout()`.

### Section C - the approved plan
1. `lib/agy_run.py` - move all preparatory initialization before `Popen()` so `try:` is the very first statement after `Popen()`; switch `_SAFE_TOKEN_RE` to `\A...\Z` with `.fullmatch()` and add `_safe_display_token()` applied to `[tools seen: ...]`, unfinished steps, `unknown tool`, and `permission_mode`; add `parse_timeout()` so CLI timeout strings validate cleanly with `Refused`.
2. `scripts/agy-run.py` - parse `--timeout` through `agy_run.parse_timeout()` inside the `try:` block so `nan`, `inf`, `-inf`, `0`, negative, and huge values exit 3 consistently.
3. `tests/test_agy_run.py` - add red-on-`4c61eea9` regression tests for decoder-construction interruption, trailing-newline/private-name `[tools seen: ...]` scrubbing, and CLI `--timeout nan`/`inf`/`-inf` exit 3.

### Lanes for this change

| Lane | Disposition |
|---|---|
| Checkout | will test - standalone temp repos and linked worktree fixtures |
| Harness | not applicable - runner library, CLI, and unit tests only |
| Driver | not applicable - no delegated driver changes |
| Coordination | not applicable - standalone CPP library with no cross-repo coordination |
| CI provider | not covered - local targeted checks only until authorized finish gate and PR |
| Project state | not applicable - no project receipt changes |
| Toolchain version | will test - the host or container's installed versions; CI's pinned uv and Python not covered until PR |
| Clone shape | not applicable - local git repos and linked worktrees only |
| Run location | will test - invoked from the cpp root and from another directory |
| Gate target | not covered - targeted checks only until authorized finish gate slot |
| Wave role state | not applicable - no wave registry changes |
| CI shape identity | not applicable - no CI shape changes |
| Source permissions | will test - read-only snapshot mode bits and zero-write git metadata checks |
| Home and temporary paths | will test - isolated HOME/XDG, operator HOME preservation, and self-cleaning TMPDIR |
| Tool discovery | not applicable - uses fake agy injected on PATH |
| CI environment | not covered - local targeted checks only until authorized gate |

Reader: `/agy:ask`, `/agy:code_review`, `scripts/agy-run.py`, and `controls/agy-run` consume `lib/agy_run.py`.
