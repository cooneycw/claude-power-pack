# Flow run record - issue #2188

HISTORICAL RECORD of what was agreed BEFORE the code was written, at the base SHA
each run below names. It is not a description of the shipped system, it is not a
second statement of the issue contract or of a Tier 3 spec, and it does not
graduate. APPEND-ONLY (#1320): each /flow:auto run adds its own `## Run <n>`
section; nothing earlier is edited, and every check reads only its own run.

<!-- flow-run n=1 id=c1687e62c72e4c21a2a869e709bc15b9 -->
## Run 1

- Run-id:            c1687e62c72e4c21a2a869e709bc15b9
- Run-start:         c76d91ec2229bb2dd3c04b2cf3109f7fd2b13252
- Issue:             #2188
- Base SHA:          c76d91ec2229bb2dd3c04b2cf3109f7fd2b13252
- Necessity verdict: Still needed
- Approval:          granted
- Approver:          claude-complete wave orchestrator (GATE: GO-WITH-CONDITIONS #2188, rev 21)
- Recorded at:       2026-12-22T21:15:30Z

### Section B evidence
- Issue createdAt: 2026-12-22T12:01:59Z
- Commits since filing: global `c76d91ec` (#2175/#2177, prerequisite 1.6.2 pin) and `06bc70a9` (#2051/#2193, merge exit status); scoped to #2188 paths: `c76d91ec` only.
- Merged PRs on 2026-12-22: `#2177` (21:08:07Z, Closes #2175) and `#2193` (15:28:44Z); earlier PRs `#2181`-`#2187` merged before 12:01:59Z.
- Duplicate/superseding issues: none. Related: `#2175` (CLOSED prerequisite), `#2189` (downstream, blocked on `#2188`), `#2190` (downstream, blocked on `#2188` and `#2189`), `#2144` (held behind `#2188`).
- Host sibling worktrees: scanned via `git worktree list --porcelain`; none with unpushed commits touching `#2188` paths.

### Section C - the approved plan
  1. `lib/agy_run.py` - Replace single `AGY_PINNED_VERSION` with ONE canonical ordered tuple `AGY_MEASURED_VERSIONS: tuple[str, ...] = ("1.6.2",)` (newest last, no duplicate alias, `1.5.30` not re-admitted); add `measured_versions_label()`, `measurement_logs_for_version()`, and `missing_measurement_logs()` helpers (pure helpers; NO runtime measurement-log lookup and NO checkout-vs-copied-install heuristic in `check_version`); update `check_version()` to accept exact members of `AGY_MEASURED_VERSIONS` and refuse any other version by name citing the measured set; update `stream_violations()` unknown-tool message; update `collect_status()` / `validate_status_payload()` / `format_status_text()` under additive `agy-run-status/1` (keep `cli.pinned_version = AGY_MEASURED_VERSIONS[-1]`, add `cli.measured_versions = list(AGY_MEASURED_VERSIONS)`, keep `cli.version_matches_pin` meaning `version in AGY_MEASURED_VERSIONS`, validate both fields); update `validate_exec_packet()` to check membership in `AGY_MEASURED_VERSIONS`. No safety layer changes.
  2. `lib/agy_run.MANIFEST.sha256` - Regenerate SHA-256 digest of `lib/agy_run.py` by tool (never hand-edited).
  3. `lib/host_update/probe_native.py` - Switch `_pinned()` from `agy_run.AGY_PINNED_VERSION` to `agy_run.measured_versions_label()` (fixed text, no native stdout/path leakage) and update comments to reference the measured set.
  4. `scripts/cpp-harness-probe.py` - Replace `agy_pinned_version()` with `agy_measured_versions()` / `agy_qualified_versions()` reading `AGY_MEASURED_VERSIONS` via `measured_versions_label()` so install guidance stays single-sourced.
  5. `controls/agy-run/run-case.py` - Add `extra_measured_versions` staging support for multi-member in-set verification (no `missing_log` staging per rev 21 condition 3).
  6. `controls/agy-run/anchors/blind.py` - Keep `pinned_version: "1.6.2"` and add `measured_versions: ["1.6.2"]` in constructed blind status payload to match additive `agy-run-status/1`.
  7. `controls/agy-run/control.json` - Register `good-in-set-multi-member` control case, refresh `anchors[0].sha256` for `anchors/blind.py`, and update `limits` wording from single pin to measured version set.
  8. `controls/agy-run/cases/version-mismatch/case.fixture` - Update expected refusal substring to match measured-set refusal naming the set.
  9. `controls/agy-run/cases/bad-exec-version-mismatch/case.fixture` - Update expected refusal substring to match measured-set refusal naming the set.
  10. `controls/agy-run/cases/bad-status-version-mismatch/case.fixture` - Update expected `status_check` substring to match measured-set refusal while keeping `"\"version_matches_pin\": false"`.
  11. `controls/agy-run/cases/good-in-set-multi-member/case.fixture` - Add GOOD control case proving a multi-member measured set accepts a second in-set member.
  12. `controls/antigravity-skill-build/codex-baseline.json` - Re-derive the 4 `flow-{doctor,repair}/lib/agy_run.{py,MANIFEST.sha256}` rows by tool (`attribute-input-delta.py` under `umask 022`) after regenerating ignored Codex mirrors via `make codex-skills` (never hand-edited).
  13. `docs/scripts/agy-run.md` - Update version-pin and `status` sections to document `AGY_MEASURED_VERSIONS` (newest last), `cli.pinned_version` ("newest measured version") + `cli.measured_versions`, the repo consistency test for committed `docs/measurements/agy-run/*-live-<version>.md` logs, and explicit drop policy.
  14. `docs/scripts/cpp-harness-probe.md` - Update `AGY_PINNED_VERSION` reference to `AGY_MEASURED_VERSIONS`.
  15. `tests/test_agy_run.py` - Add red-first tests: out-of-set versions (`1.5.30`, `1.6.1`, `1.6.3`, `9.9.9`) refused by name citing the measured set across `ask`/`code-review`/`exec`/`status`; every member accepted in single- and multi-member sets; `validate_status_payload` enforces both `pinned_version` and `measured_versions`; `validate_exec_packet` checks set membership; red-first repo consistency test failing when any member of `AGY_MEASURED_VERSIONS` lacks a non-empty regular `docs/measurements/agy-run/*-live-<version>.md` log (plus synthetic missing/empty/symlink negative cases).
  16. `tests/test_agy_native_probe_callbacks.py` - Update `AGY_PINNED_VERSION` assertion and `test_unpinned_version_fails_and_runs_nothing_else` refusal match to `AGY_MEASURED_VERSIONS`, plus multi-member acceptance check.
  17. `tests/test_agy_native_probe_gate.py` - Update `test_failed_step_reports_failed_after_the_final_gate_line` and `test_real_native_version_callback_refuses_unpinned_agy_through_gate` expected refusal line to the new measured-set text.
  18. `tests/test_cpp_harness_probe.py` - Update `test_agy_guidance_names_the_pin_the_status_check_uses` to read `AGY_MEASURED_VERSIONS` via `measured_versions_label()` and add multi-member guidance formatting check.
  19. `CHANGELOG.md` - Add concise entry under `## [Unreleased]` for `#2188`.

Scope: 19 tracked files (plus regenerated ignored Codex mirrors and standard plan-record/counter-model receipts), ~300 lines net.
Risks:
1. `codex-baseline.json` serialization behind `#2170` and `#2192`: rebase and re-run `umask 022 && make codex-skills` + `attribute-input-delta.py` if upstream `main` moves before merge.
2. Removing `AGY_PINNED_VERSION` breaks any external caller importing that symbol; repo-wide `git grep` confirmed every reader is in this lane.
3. Additive `agy-run-status/1` retains `cli.pinned_version` (`AGY_MEASURED_VERSIONS[-1]`) alongside `cli.measured_versions`; dropping `pinned_version` in a later `/2` schema is tracked as a residual.

### Lanes for this change
| Lane | Disposition | Plan |
|---|---|---|
| Checkout | will test | main checkout / linked worktree |
| Harness | will test | Claude install / Codex install |
| Driver | not applicable | Not delegated driver command parity |
| Coordination | not applicable | No Kyle coordination path |
| CI provider | not applicable | No CI provider detection |
| Project state | not applicable | No per-project adoption file |
| Toolchain version | will test | the host or container's installed versions locally (Python 3.11 + uv); CI's pinned uv and Python on Woodpecker |
| Clone shape | not applicable | No git clone-shape handling |
| Run location | will test | invoked from the CPP root / from another directory (`tmp_path` external cwd) |
| Gate target | not applicable | No consumer-runtime gate-target routing |
| Wave role state | not applicable | Does not touch flow-wave-registry.sh |
| CI shape identity | not covered | uid 0 pinned image tier covered by Woodpecker |
| Source permissions | will test | ordinary umask (022) and umask 000 parity via `tests/test_antigravity_codex_parity.py` |
| Home and temporary paths | will test | ordinary HOME / private HOME; direct TMPDIR / symlink TMPDIR via `tests/test_agy_run.py` and `tests/test_cpp_harness_probe.py` |
| Tool discovery | will test | host PATH / minimal runtime PATH with staged Git and Make (plus staged fake `agy` in `tests/test_agy_run.py`, `tests/test_agy_native_probe_gate.py`, and `controls/agy-run`) |
| CI environment | not applicable | No pytest rich-diff / CI env branching |
