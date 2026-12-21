# Flow run record - issue #2073

HISTORICAL RECORD of what was agreed BEFORE the code was written, at the base SHA
each run below names. It is not a description of the shipped system, it is not a
second statement of the issue contract or of a Tier 3 spec, and it does not
graduate. APPEND-ONLY (#1320): each /flow:auto run adds its own `## Run <n>`
section; nothing earlier is edited, and every check reads only its own run.

<!-- flow-run n=1 id=95b7d3e0fc27494ea83565f118c729f7 -->
## Run 1

- Run-id:            95b7d3e0fc27494ea83565f118c729f7
- Run-start:         da6a0ccb3aa6a1ff2f5da4e23d066d624a4813f6
- Issue:             #2073
- Base SHA:          da6a0ccb3aa6a1ff2f5da4e23d066d624a4813f6
- Necessity verdict: Still needed
- Approval:          granted
- Approver:          cooneycw (owner, interactive "approved" in this session)
- Recorded at:       2026-12-13T10:17:03Z

### Section B evidence
commits: none on origin/main since 2026-12-13T00:05:44Z; PRs: none merged since; dup/super: none (inspected #1972, #1957, #2048/#2070 context).

### Section C - the approved plan
1. `tests/gate_fixture_tmp.py` - new helper fixture_gate_tmp(base=None): fresh 0700 per-call TMPDIR parent plus 1 GiB / 1000 inode budget; default base is a per-process session dir removed at exit.
2. `tests/test_flow_finish_gate.py` - _gate_env() takes TMPDIR from the helper unless named; knob-leak test asserts TMPDIR is the helper's private parent, never inherited.
3. `tests/test_counter_model_enrolment_answer.py` - raw PATH/HOME env gains the helper's fixture-owned TMPDIR and budget under tmp_path.
4. `tests/test_delegated_finish_gate.py` - raw env gains the helper's fixture-owned TMPDIR and budget under tmp_path.
5. `tests/test_gate_fixture_tmp.py` - regression + negative control: held huge-budget neighbour in a shared parent; gate in shared parent refused (control), gate via helper admitted ok; per-call parents distinct.

Scope: 5 files, ~120 lines, tests only. Risks: no safe direct pre-fix red on this host (red = control + shared-parent mutation); ~20 extra chars in fixture scratch paths (AF_UNIX 108 limit); other env-copying tests and controls/* stay on shared /tmp (Nit Store).

### Lanes for this change

| Lane | Answer | Note |
|---|---|---|
| Checkout | not applicable | test-only change; fixture gates run in tmp_path repos, production checkout handling unchanged |
| Harness | not applicable | no command or skill text changes |
| Driver | will test | delegated drivers (rendered codex/gemma/qwen gate calls) tested; /flow:auto not tested beyond the shared _gate_env fixtures |
| Coordination | not applicable | admission stays off in fixtures as before |
| CI provider | not covered | Woodpecker runs the same pytest; no provider-specific code changed |
| Project state | not applicable | scratch parent only |
| Toolchain version | not covered | host Python/bash only |
| Clone shape | not applicable | no ref reads added |
| Run location | will test | from another directory (fixture projects in tmp_path) tested; invoked from the cpp root not tested |
| Gate target | will test | a consumer with its own interpreter and path (fixture no-op Makefiles) tested; cpp itself not tested (production floor unchanged) |
| Wave role state | not applicable | no wave state touched |
| Reader: production gate-tmp floor | reader unchanged | scripts/gate-tmp.sh untouched; real gates keep the 20 GiB per-root reservation |
