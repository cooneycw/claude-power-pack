# Flow run record - issue #2220

HISTORICAL RECORD of what was agreed BEFORE the code was written, at the base SHA
each run below names. It is not a description of the shipped system, it is not a
second statement of the issue contract or of a Tier 3 spec, and it does not
graduate. APPEND-ONLY (#1320): each /flow:auto run adds its own `## Run <n>`
section; nothing earlier is edited, and every check reads only its own run.

<!-- flow-run n=1 id=b5493e03735c4c3a9d69c443409265ef -->
## Run 1

- Run-id:            b5493e03735c4c3a9d69c443409265ef
- Run-start:         4bd8aafa99731bbee6b7411480e3abbca315bbdb
- Issue:             #2220
- Base SHA:          4bd8aafa99731bbee6b7411480e3abbca315bbdb
- Necessity verdict: Still needed
- Approval:          granted
- Approver:          orchestrator (claude-complete wave), GO-WITH-CONDITIONS, mailbox rev 60
- Recorded at:       2026-12-24T10:50:00Z

### Section B evidence
Commits since the issue was filed on the touched paths: 9cc99f55 (#2224, single-source version) and 10410bc8 (#2219, #2205 strict field acceptance). Neither relaxes the gate.
Merged PRs since 2026-12-23: #2214, #2215, #2216, #2217, #2218, #2219, #2221, #2222, #2224, #2225. None relaxes the gate.
Duplicate or superseding issues: none (search: unmeasured version agy).

### Section C - the approved plan
1. `lib/agy_run.py` - changes:
   - G1 check_version: a well-formed unmeasured version warns on stderr (AGY_RUN_WARNING) and is returned; a non-zero exit or malformed output still refuses.
   - G2 status: ready no longer needs a measured version; cli.version_measured is added and version_matches_pin is kept; the text reads "ready (unmeasured version X; measured: ...)"; the JSON enum is unchanged.
   - G3 exec packet: accepts any well-formed version and records agy_version_measured.
   - The layer docstring says the measured set is evidence, not a gate.
2. `lib/agy_run.MANIFEST.sha256` - recomputed.
3. `lib/claude_run.py` - changes:
   - G4 rate_limit_event: unknown top-level keys and a malformed optional written_at warn on stderr (CLAUDE_RUN_WARNING, sanitized names, never values) and are ignored; type, uuid and a dict rate_limit_info are still required.
   - G5 rate_limit_info: unknown containers and groups, and text under unlisted keys, warn and are ignored; the quota classifier's inputs stay validated.
   - Unknown event types and unknown tools still refuse.
4. `lib/claude_run.MANIFEST.sha256` - recomputed.
5. `lib/host_update/probe_native.py` - follows agy-run (D2): an unmeasured version warns and the version is recorded; the docstring is updated.
6. `controls/agy-run/control.json` - the four version-mismatch cases expect a warning-run, not a refusal; the malformed-version BAD case is kept.
7. `controls/agy-run/run-case.py` - asserts the warning line and the recorded version for those cases.
8. `tests/test_agy_run.py` - red-first: a 9.9.9 stub is refused before; after, it runs with a warning naming the measured set, the packet records 9.9.9 with agy_version_measured false, and status reads ready with the unmeasured wording. Malformed or non-zero output still refuses.
9. `tests/test_claude_run.py` - red-first: an unknown rate_limit_event key and an unknown rate_limit_info container are refused before and accepted after with a warning line; a missing uuid, a missing rate_limit_info or a non-dict rate_limit_info still refuse.
10. `tests/test_agy_native_probe_gate.py` - the unpinned-agy case follows D2.
11. `tests/test_counter_model_agy_unmeasured.py` - end to end: a receipt carrying agy implementer evidence from an unmeasured-version run writes and validates.
12. `docs/scripts/agy-run.md` - the measured set is evidence, not a gate; R1 is accepted by owner direction (#2220).
13. `docs/scripts/claude-run.md` - what is depended on versus ignored, naming the quota classifier keys.
14. `docs/scripts/agy-native-probe.md` - D2.
15. `.claude/commands/agy/status.md` - the version_measured and version_matches_pin wording.
16. `.claude/commands/agy/ask.md` - the unmeasured-version wording.
17. `controls/antigravity-skill-build/codex-baseline.json` - re-derived with attribute-input-delta.py in a fresh 0022 clone.

Scope: 17 files, about +350/-120 lines.
Risks:
- R1: a new agy release that changes deny or sandbox semantics now runs. The snapshot, sandbox and stream layers still apply, and the warning and recorded version make it observable. Accepted by owner direction.
- R2: lib/claude_run.py also changes in #2226 (different functions); main is merged after #2226 lands.
- R3: nobody reads the warning. The version and the measured flag are recorded in every packet, so a consumer can enforce them.

### Lanes for this change

| Lane | Status | Values / notes |
|---|---|---|
| Checkout | not applicable | no checkout-layout logic changed |
| Harness | will test | claude install: stub claude in tests plus a fresh live native claude-run review of this branch; the agy runner is exercised through stub agy and a live agy 1.6.1 status run if the host allows. codex install: not covered (mirror bytes are checked by parity tests only) |
| Driver | not applicable | the runners behave the same under every driver |
| Coordination | not applicable | no coordination logic changed |
| CI provider | not applicable | no CI provider logic changed |
| Project state | not applicable | no adopted-file or record detection changed |
| Toolchain version | will test | the host or container's installed versions: unmeasured agy versions (9.9.9 stub, live 1.6.1) and Claude stream fields beyond the enumerated set. ci's pinned uv and python: exercised only by PR CI, not varied |
| Clone shape | not applicable | no clone-dependent logic changed |
| Run location | not applicable | cwd handling is unchanged |
| Gate target | not applicable | no consumer-toolchain logic changed |
| Wave role state | not applicable | no wave registry logic changed |
| CI shape identity | will test | non-root local / real uid 0 pinned image: PR CI runs the same tests as root in the pinned image |
| Source permissions | not applicable | no permission-sensitive logic changed |
| Home and temporary paths | not applicable | HOME and TMPDIR handling is unchanged |
| Tool discovery | not applicable | agy and claude resolution are unchanged |
| CI environment | not applicable | no CI-env-dependent behaviour changed |

Readers:
- operators reading AGY_RUN_WARNING / CLAUDE_RUN_WARNING on stderr, and AGY_STATUS text
- /agy:status and /agy:ask command documents (cli.version_measured, version_matches_pin)
- receipt consumers: counter-model-receipt.py write/validate with agy implementer evidence (tested end to end)
- host-update native probe (lib/host_update/probe_native.py), through its gate tests
- check-negative-controls on controls/agy-run
- the Codex mirrors, through parity tests
