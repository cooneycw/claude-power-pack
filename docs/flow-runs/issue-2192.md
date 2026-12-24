# Flow run record - issue #2192

HISTORICAL RECORD of what was agreed BEFORE the code was written, at the base SHA
each run below names. It is not a description of the shipped system, it is not a
second statement of the issue contract or of a Tier 3 spec, and it does not
graduate. APPEND-ONLY (#1320): each /flow:auto run adds its own `## Run <n>`
section; nothing earlier is edited, and every check reads only its own run.

<!-- flow-run n=1 id=3f143dbd37bd4e2d918471be6202dc0b -->
## Run 1

- Run-id:            3f143dbd37bd4e2d918471be6202dc0b
- Run-start:         06bc70a92b37453f9b7794799373280a19bae4d5
- Issue:             #2192
- Base SHA:          06bc70a92b37453f9b7794799373280a19bae4d5
- Necessity verdict: Still needed
- Approval:          granted
- Approver:          claude-complete orchestrator, revisions 15 and 16 GO-WITH-CONDITIONS
- Recorded at:       2026-12-22T16:21:26Z

### Section B evidence
Since filing at 2026-12-22T12:39:32Z, no commits on main touching the target paths and no merged PRs. Base d5a28296. Original da6a0ccb / #2070 introduced the floor for #2048. #2073 protects nested fixtures and #2191 concerns umask. Neither solves #2192. No duplicate found. Sibling 8f78f0a7 (#2170) touches scripts/flow-finish-gate.sh, which this plan leaves unchanged. No sibling commits on gate-tmp.sh.
At scripts/gate-tmp.sh:292,379 the current root already writes its own budget, even when no override is set. Line 50 also supplies a fallback for unreadable peer budgets. Lines 171-211 sum live budgets. Cleanup counts st_blocks * 512 per pathname at teardown. My two #2051 runs reported 34,263,658,496 and 34,291,744,768 bytes (31.91 and 31.94 GiB). These are neither deduplicated nor peak measurements. The issue's 34.1 GiB observation needs independent attribution.

Rebased to 06bc70a9 after #2193, which changed merge reporting only. An instrumented full gate measured 31.754 GiB and 4,758,921 distinct inodes at separate sample peaks.

### Section C - the approved plan
1. `docs/scripts/gate-tmp.md` - record the measurement method, revision, settings, peak observations, per-module allocated bytes, shared and unassigned bytes, largest writers, limits and remeasurement triggers. Document the eventual floor, override and warning.
2. `scripts/gate-tmp.sh` - set CPP defaults to 40 GiB and 6,000,000 inodes (sample peaks times 1.25 rounded up). Use target pyproject.toml project.name, with announced fallback on ambiguous identity. Count unique device/inode pairs at cleanup only, including retained roots. Identify the target project from its checkout, independent of helper location. Publish that budget in the existing locked marker before floor evaluation. Keep explicit budgets, consumer defaults, legacy fallback and inode checks. Name the root, declared budget and observed usage on excess without changing the gate verdict. Cover cleanup and KEEP_BASETEMP, report incomplete observations honestly. No edits to flow-finish-gate.sh (already calls begin/end at lines 602/202).
3. `tests/test_gate_tmp.py` - exercise CPP and external defaults, explicit smaller fixture and larger operator budgets, live mixed roots, stale peers, boundary equality, excess warning, retained roots, incomplete observations and unchanged status. Stub available space and use small controlled allocations.
4. `controls/gate-tmp/control.json` - register a case detecting an undercharged live CPP peer with the new measured budget.
5. `controls/gate-tmp/run-case.py` - exercise real marker and admission code at a controlled free-space boundary. Require the named floor diagnostic and distinguish unrelated errors.
6. `controls/gate-tmp/cases/bad-undercharged-cpp-peer/case.json` - specify two live gates with space between the old and measured combined budgets.

7. `docs/measurements/gate-tmp/2026-12-22.md` - record method, results, limits and capacity.
8. `docs/measurements/gate-tmp/2026-12-22-modules.csv` - module allocation.
9. `docs/measurements/gate-tmp/2026-12-22-samples.csv` - sample totals.
10. `controls/antigravity-skill-build/codex-baseline.json` - regenerate and attribute four bundles under umask 022.
11. `CHANGELOG.md` - note admission and warning changes.
Scope 11 files plus generated evidence. Risk of missing transient peaks between start and cleanup. A live monitor is deferred. Keep #2073 isolation and gate status intact.

### Lanes for this change

| Lane | Plan |
|---|---|
| Checkout | will test linked worktree and main checkout layout in fixtures |
| Harness | will test Claude install and Codex install through generated helper parity |
| Driver | not covered live, shared gate only |
| Coordination | will test without Kyle and with Kyle stub if available |
| CI provider | not applicable to local admission |
| Project state | will test a repository that has adopted a feature's file or record and one that has not |
| Toolchain version | will test the host or container's installed versions |
| Clone shape | will test a full clone with all refs |
| Run location | will test invoked from the CPP root and from another directory |
| Gate target | will test CPP itself and a consumer with its own interpreter and PATH |
| Wave role state | not applicable |
| CI shape identity | will test non-root local, root not covered |
| Source permissions | will test ordinary umask and umask 000 |
| Home and temporary paths | will test direct TMPDIR and symlink TMPDIR |
| Tool discovery | will test host PATH and existing missing-Python fixture |
| CI environment | will test CI unset and CI=true in fixtures |
| Reader: gate-tmp.sh floor | will test live marker readback and legacy fallback |
| Reader: flow-finish-gate.sh | will test sourced begin/end, admission status, diagnostics and unchanged final verdict |
| Reader: operators and log consumers | will test overrun text with actual output and retain existing removal lines |
| Reader: tests/test_gate_fixture_tmp.py and tests/test_flow_finish_gate.py | will test fixture isolation and status parsing |
