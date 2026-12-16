# Lanes demonstrated - issue #2112

<!-- lanes-demonstrated run=098dd24c64b14ad19dc4e4198ae0b98c plan=e10e631ef8399dd8e05b69148395e837d296754e3837305aaa3105beeacca833 -->

| Lane | What was demonstrated |
|---|---|
| Checkout | passed - linked worktree: `tests/test_agy_mcp_empty_config.py` (9 passed) and the `antigravity-mcp` control (PASS) ran from it. Main checkout: not covered (no install path changes). |
| Toolchain version | passed - the host's installed Python and uv ran the tests and controls below. CI's pinned uv and Python: not covered until PR CI. |
| Run location | passed - invoked from the CPP root of the linked worktree. Another directory: not covered. |
| Home and temporary paths | passed - every case builds its own private HOME with a planted `~/.gemini/config/mcp_config.json` state and passes it as `--agy-home`; nothing reads the host's real AGY config. Only TMPDIR was tested directly. |

## Readers of the changed output

Searched with `git grep -ln "antigravity_mcp\|agy_mcp\|mcp-drift.py --antigravity"` over `lib/ scripts/ tests/ .claude/ controls/`.

| Reader | Answer |
|---|---|
| Reader: `scripts/mcp-drift.py --antigravity` (prints the `AgyMcpReport` verdict and exit code) | tested against real output - the case table runs the real CLI for absent, 0 bytes, whitespace, `{}`, valid and invalid, with and without `--agy-select` |
| Reader: `merge_agy_mcp` (writes the merged config) | tested against real output - a merge into a 0-byte or whitespace file writes `{"mcpServers": <CPP entries>}` only, and the `good-merge-into-empty-config` control case checks it; truncated JSON is never overwritten |
| Reader: host updater check path (`AntigravityAdapter.mcp_check`, the refresh preflight, `_merge_agy_mcp_into_row`) | tested against real output - `test_host_refresh_and_init_routines_proceed_over_a_zero_byte_config` runs the real `cpp-host-update.py refresh --select antigravity` over a pre-existing 0-byte config: it exits 0 and leaves the file untouched |
| Reader: host updater merge path (`AntigravityAdapter.mcp_merge` via `merge_antigravity_mcp`) | tested against real output - `test_the_host_adapter_merge_populates_a_zero_byte_config` calls it directly on a 0-byte config: exit 0, the exact CPP document, mode 0600 |
| Reader: `/cpp:update` shared refresh (`update.md` `CPP_SHARED_REFRESH` block: discovery, report and revision validation, operator status) | not covered by a hermetic test. The test added in pass 3 imported shared host-update fixtures that inherit `GIT_*` routing and `SECOND_OPINION_URL`; it was removed by the orchestrator's ruling, and that exposure is #2123. The evidence that remains: `test_host_refresh_and_init_routines_proceed_over_a_zero_byte_config` (the real `cpp-host-update.py refresh` over a 0-byte config exits 0 and leaves it untouched), `test_the_host_adapter_merge_populates_a_zero_byte_config`, and one measured manual run of the real block over an adopted AGY install with an empty config. That run read `antigravity: current` with this library and `Managed refresh: UNAVAILABLE` with `origin/main`'s library. |
| Reader: `/cpp:init` `CPP_ANTIGRAVITY_EXEC` block (`init.md`, turns the host-refresh result into `agy-skills` receipt observations) | not covered over a 0-byte `mcp_config.json`. The block consumes the same `cpp-host-update.py refresh` result that the host-refresh test shows succeeding over a 0-byte config, and `tests/test_antigravity_capability_integration.py` exercises the block itself without an MCP config. Nothing runs the two together. |
| Reader: `/cpp:status` AGY MCP block (`status.md`, branches on exit 0/1/4/5) | reader unchanged - its exit-code branches are the same; an empty config now takes the not-applicable branch instead of `UNKNOWN` |
| Reader: `/cpp:init` `cpp_register_agy_mcp` (`init.md`, check then merge) | tested against real output - the same test runs the real init routines (via `cpp-mcp-state.py begin`) into the 0-byte config and both CPP servers are registered |
| Reader: `controls/antigravity-mcp` | tested against real output - PASS, with the empty-merge GOOD case and the invalid-JSON case. It reads BLIND on the unchanged library. Its invalid-json case requires exit 4 with an invalid-JSON reason; a wrong-exit mutant is refused |
| Reader: `controls/cpp-update-host-refresh`, `controls/claude-host-links` | reader unchanged - both PASS, but neither plants an empty config, so they are no evidence for this change |
| Reader: `tests/test_qwen_mcp.py` | not a reader - it drives `controls/qwen-mcp/run-case.py`, not the AGY runner (an earlier version of this row said otherwise); 21 passed, unrelated |

## AGY CLI and the empty file

Measured by the orchestrator (kyle-cli-helper_v4) with the pinned `agy` 1.5.30, in a fresh HOME with no model call (https://github.com/cooneycw/claude-power-pack/issues/2112#issuecomment-7773428880):
- On first use, `agy agents` creates `~/.gemini/config/mcp_config.json` as a 0-byte file, mode 0644.
- An existing `{}` is left byte-identical, and an existing 0-byte file stays 0 bytes.

This replaces this record's earlier "not confirmed". It shows the empty file is agy's own default. The 0644 stub is the case behind the pass-1 HIGH fix: a merge into it writes at most 0600.

## Review pass 1 fixes

The Codex pass-1 findings and how each was answered:
- HIGH (mode): a merge into an empty stub is written at `existing & 0600`.
- MEDIUM (rollback): a failed ledger commit restores the original empty bytes.
- MEDIUM (control): the invalid-json control case requires exit 4.
- MEDIUM (hermetic): the case table runs with `CPP_DEFER_SURFACES` and `SECOND_OPINION_URL` removed and HOME set to the fixture.
- LOWs:
  - the vertical-tab and form-feed boundary cases;
  - the exact merged document;
  - an accurate "is empty" reason;
  - the empty-config-with-ledger case;
  - these reader rows.

The approved plan has no `Reader:` rows. This record lists them instead and leaves the digest-pinned plan unchanged. Each fix's red/green is in its commit message.

## Review pass 2 fixes

- MEDIUM: the invalid-json control case and the case table now require the reason to start with `mcp_config.json: invalid JSON`. Red: the previous runner accepted a wrong-file (`mcp-ownership.json`) mutant.
- LOWs:
  - the not-applicable reason says "CPP owns no MCP entries" instead of claiming the ledger is absent;
  - a 0400 stub stays 0400 (red: an unconditional-0600 mutant);
  - the adapter merge path and `/cpp:update` have their own rows above;
  - the concurrency limit is documented in `docs/scripts/mcp-drift.md`.

Deviation: the approved plan named no `Reader:` rows at approval. This record supplies them afterwards and cannot show which readers were considered at approval time.

## Review pass 3 fixes

The orchestrator approved these as proposed. Each fix has red/green in its commit message.
- HIGH: the snapshot fixture strips every inherited `GIT_*` variable. With `GIT_DIR`, `GIT_WORK_TREE` and `GIT_INDEX_FILE` pointing at a decoy repo that has a staged change, the decoy's index, HEAD and staged diff stay unchanged. Red: an inheriting helper fails.
- MEDIUM: the real `/cpp:update` `CPP_SHARED_REFRESH` block is exercised (row above).
- MEDIUM: `ANTIGRAVITY_SETUP.md` no longer sends an empty config to `--agy-merge`, and a test pins that wording.
- LOW: the 4 MiB read limit is documented, and a boundary test reads exit 5 at the limit and exit 4 one byte over.

## Review pass 4 (escalated) fixes

Pass 4 found 1 HIGH, 1 MEDIUM and 3 LOW, and the orchestrator ruled.
- **HIGH and MEDIUM:** both were in the pass-3 `/cpp:update` reader test: inherited `GIT_*` routing through shared fixtures, and an inherited `SECOND_OPINION_URL`. The test is deleted, and the reader row above is honestly marked not covered. The suite-wide fixture exposure is CPP #2123.
- **LOW, control:** the empty-merge GOOD case now also requires two things: both servers reported owned and current, and a ledger whose digests match what was written. Red: a gate that writes the config with no ledger and no server rows passed the previous runner.
- **LOW, setup guide:** it names the JSON-whitespace and 4 MiB bounds, and its wording test pins them.
- **LOW, reader row:** the init `CPP_ANTIGRAVITY_EXEC` block has a row above, honestly marked.

## Review pass 5 (escalated) fixes

Pass 5 found 1 MEDIUM and 4 LOW. The orchestrator ruled (b).
- **MEDIUM, concurrent refill:** a concurrent agy refill was overwritten. Before committing, `merge_agy_mcp` now re-reads `mcp_config.json`'s identity (device, inode) and bytes. If either changed since its read, it refuses (exit 4, "changed while CPP was merging") and leaves the file, the ledger and no staged temp behind. Red: the refill test fails on 467d4e0b, for an in-place refill and for a replace-by-rename. The documented limitation now names only the remaining race, a rename between the recheck and the commit.
- **LOW, control:** the empty-merge GOOD control checks the ledger header (schema, producer, harness).
- **LOW, setup guide:** it no longer says valid JSON exits 4, and the wording test is updated.
- **Deferred to the Nit Store:** the mutant-ordering LOW and the plan-rows LOW.

## Review pass 6 and the concurrency guard (orchestrator ruling (a))

- **The guard is reverted.** The recheck-before-commit added for pass 5's MEDIUM opened three further races (pass 6, three MEDIUMs). By the orchestrator's ruling the library is back to pass-5 behaviour.
- **The concurrency problem moves to #2125**, marked a data-loss risk with a narrow window. It carries pass 5's MEDIUM, pass 6's three MEDIUMs with their reproductions, and the design for a real fix.
- **The docs state the limitation plainly** and link #2125.
- **Under the clarified stop rule this finding is deferred**, because it is filed as its own issue, documented in the shipped docs, and recorded in the receipt with the issue link.
- **Kept from 5fbd57a3:** the ledger-header check in the empty-merge control, and the corrected setup-guide wording.
