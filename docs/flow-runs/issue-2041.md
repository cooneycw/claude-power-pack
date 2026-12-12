# Flow run record - issue #2041

HISTORICAL RECORD of what was agreed BEFORE the code was written, at the base SHA
each run below names. It is not a description of the shipped system, it is not a
second statement of the issue contract or of a Tier 3 spec, and it does not
graduate. APPEND-ONLY (#1320): each /flow:auto run adds its own `## Run <n>`
section; nothing earlier is edited, and every check reads only its own run.

<!-- flow-run n=1 id=3959652b4e354934bbcfe6445b89ac8c -->
## Run 1

- Run-id:            3959652b4e354934bbcfe6445b89ac8c
- Run-start:         a4ac1e187d69a6bb1cf66b6d838ee180bef4f1d2
- Issue:             #2041
- Base SHA:          a4ac1e187d69a6bb1cf66b6d838ee180bef4f1d2
- Necessity verdict: Still needed
- Approval:          granted
- Approver:          owner (cooneycw), in-session reply "approved" to the Step 3 ELI5 report
- Recorded at:       2026-12-11T12:25:05Z

### Section B evidence
Commits on origin/main since 2026-12-11T12:01:16Z: none. Merged PRs since filing: #2037 (v15.1.0 release, the baseline). Open PRs: #2038 (no overlap). Related issues: #2042 (sequenced after this one), #2039, #2040, #2043, #1972 (no overlap). Sibling worktrees with unpushed commits on the affected paths: none.

### Section C - the approved plan
1. `tests/negative_control_structure.py` - new in-process structural helper: registration marker in the expected source, manifest gate binding (file or adjacent Make target), invocation and non-empty cases, compilable non-empty-matching detect_signal and good_signal, optional exact case/expect pins.
2. `tests/test_negative_control_structure.py` - new committed negative controls: marker removed with control.json kept, wrong gate, wrong Make target, renamed case each fail for the named reason; real tree passes.
3. `tests/test_negative_controls.py` - convert the three unmodified real-control PASS-only nodes to the structural check; lib-security keeps its census-membership assertion in-process.
4. `tests/test_negative_controls_cleanup.py` - convert the in-process PASS-only evaluate node.
5. `tests/test_cpp_install_receipt.py` - convert the real-control node; pin case names and expectations against the manifest.
6. `tests/test_cpp_host_install_receipt.py` - convert the real-control node; pin case names and expectations against the manifest.
7. `docs/measurements/negative-control-caller-audit-2041.md` - new node-by-node audit table, measurements, gate identity comparison.
8. `docs/scripts/check-negative-controls.md` - focused contributor workflow paragraph.

Scope: 8 files (3 new), about 250-350 lines.
Risks: plain make test no longer runs these six controls end to end (make negative-controls in make verify and CI does); helper reuses harness internals; tool-dependent controls may be UNAVAILABLE locally under --allow-unavailable.

### Lanes for this change
| Lane | Answer |
|---|---|
| Checkout | will test - linked worktree (this run's focused pytest and strict gate); main checkout not tested |
| Harness | not applicable - test-only change; no command or skill mirror is touched |
| Driver | not applicable - no driver surface changes |
| Coordination | not applicable - no coordination path is read |
| CI provider | will test - Woodpecker (the PR pipeline's validate and negative-controls steps); GitHub Actions and none not tested |
| Project state | not applicable - no adopted file or record is read |
| Toolchain version | not covered - host uv/Python locally and CI's pinned image only through the PR pipeline; no matrix |
| Clone shape | not applicable - the structural check reads no git history |
| Run location | not applicable - tests resolve ROOT from their own file |
| Gate target | not applicable - CPP itself only |
| Wave role state | not applicable - no wave registry |
| CI shape identity | not covered - opt-in ci-shape-check is not run |
| Source permissions | not covered - ordinary umask only |
| Home and temporary paths | not covered - ordinary HOME only |
| Tool discovery | not applicable - the structural check runs no external tool |
| CI environment | not covered - CI unset locally; CI=true only through the pipeline |
| Reader: make test / Woodpecker validate (pytest verdicts) | will test - the converted nodes run against the real tree, not a stand-in |
| Reader: #2042 implementer (audit doc) | not applicable - prose read by a person |
