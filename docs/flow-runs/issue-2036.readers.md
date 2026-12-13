# Issue #2036 - readers of the changed outputs

An append-only companion to `issue-2036.md`, which is helper-owned and append-only (it has no note verb). Added at #2038 review pass 2.

Each row names one reader, which changed output it consumes, and whether a test feeds it the real producer's output.

| Reader | Changed output it reads | Fed actual producer output? |
|---|---|---|
| `/copilot:ask` (`.claude/commands/copilot/ask.md`) | `copilot-run.py ask` exit status (0 ran / 3 unavailable) and the packet path; the launcher at `~/.claude/scripts/copilot-run.py` | Yes. The real CLI runs against fake-child and fake-gateway tests, and `test_every_stable_path_script_is_executable` checks the launcher is installable (100755). Not yet a real Claude binary: that is the qualification hold. |
| `/copilot:code_review` (`.claude/commands/copilot/code_review.md`) | `copilot-run.py code-review` exit status, packet and relayed answer | Same as above. The answer it relays is now the report the receipt counts, tested by `[report-differs-from-answer]`. |
| `copilot-run.py validate` and `controls/copilot-run` | retained packet; exit 0 / 3 / 4 | Yes. Committed GOOD/BAD/UNKNOWN cases run against the real CLI. |
| Receipt writer gateway adapter (`counter-model-receipt.py write --reviewer-gateway-log`) | packet plus the authenticated live record | Yes. `test_actual_launcher_output_feeds_receipt_writer_and_validator` uses real launcher output and an enforcing fake gateway. |
| Offline validator and enrolment gate (`validate --required`, used by `flow-finish-gate.sh`) | gateway receipt: schema, observations, artifact | Yes. `controls/counter-model-gateway` runs on real writer output, including `bad-observation-head-moved` and `bad-legacy-schema-bypass`. |
| Required-review renderer, review-yield, uniformity and reviewer-attribution readers | existing receipt fields only | Unchanged fields. Valid receipt bytes are identical before and after this round (sha256 7eee14fb...560f). |
| Codex installer (`codex-skill-sync.py`) and `controls/antigravity-skill-build` | generated flow-skill bundles (`lib/copilot.py`, the receipt writer) | Yes. The parity test compares two generators against an attributed baseline; `test_flow_checks_lib_closure...` checks the bundled files. |
| Kyle | receipt interpretation through the pinned CPP helper; the gateway producer record shape | Not here. The future paired pin is coordinated on cooneycw/kyle#3013, and the producer fixture comes from Kyle #3009 PR3. |
| skillc | CPP helpers it pins | Not here; coordinated on cooneycw/skillc#825. |

**Appended at review pass 3:**

| Reader | Changed output it reads | Fed actual producer output? |
|---|---|---|
| Finish enrolment (`counter-model-receipt.py enrolment`, called by `flow-finish-gate.sh`) through `required_review_problems` | a gateway receipt: schema, evidence kind, artifact method | Yes, partly. `test_finish_enrolment_applies_the_gateway_schema_guard[evidence-kind|artifact-method]` feed it the writer-produced fixture with legacy mutations. Since pass 3 it shares ONE `gateway_claim()` predicate with offline validation, so the gate that lets work through is never looser than validate. |

Correction to the first table: its "Offline validator and enrolment gate" row credited `validate --required` coverage to the finish gate. The finish gate calls `enrolment`, which is the row above.
