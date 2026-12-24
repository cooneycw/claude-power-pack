<!-- flow-run n=1 id=2e682053acaa40eda9c0a811488501d4 -->
## Run 1 - issue #2213 as read

EVIDENCE OF WHAT THIS RUN READ, not a second statement of the contract.
The issue is the authority; read it. This copy exists so a later check can
report that the source moved. It does not graduate.

- Issue:        #2213
- Read at:      2026-12-24T02:52:27Z
- updatedAt:    2026-12-23T15:05:05Z   (context only - moves on comments and labels)
- Body digest:  b3c7584bda21ba7907520dccb29277d87afa432f128204654922595b608e47fc   (sha256 of the FULL body; the verdict keys on this)
- Stored bytes: 3352 of 3352 (cap 16384)

### Body as read
## Problem

With umask **0002** (Ubuntu's default for ordinary users with user-private groups), 13 tests fail on untouched `main` (545c074c), in the Codex mirror parity and host-update modules. Measured by worker-02 in the claude-complete wave on 2026-12-23: a private clone, `make codex-skills` run under 022 first, then single modules with `pytest -n2` under 0002. The same 13 node ids and assertion lines fail on #2191's branch. They are OUTSIDE #2191's scope, which covers test fixtures for gate-tmp parents.

The common signature is mode **436 (0o664) where 420 (0o644) is expected**, plus host-update refreshes that end `Managed refresh: UNAVAILABLE` or exit 1 instead of 0:

```
tests/test_antigravity_codex_parity.py::test_unattributed_review_helper_input_is_refused          (mirror mode 436 vs 420)
tests/test_host_update_adapters.py::test_prefix_alias_refused_before_source_git[.gemini/config]   (436 vs 420)
tests/test_host_update_adapters.py::test_prefix_alias_refused_before_source_git[.gemini]          (436 vs 420)
tests/test_host_update_adapters.py::test_qualified_adoption_retains_backup_and_other_adapters_progress
tests/test_host_update_adapters.py::test_real_adapters_and_claude_checker
tests/test_host_update_command.py::test_identical_legacy_install_does_not_offer_migration        (UNAVAILABLE)
tests/test_host_update_command.py::test_real_historical_installer_population[real-v13-install]
tests/test_host_update_command.py::test_real_historical_installer_population[real-pre-e32-install]
tests/test_host_update_env_isolation.py::test_host_update_fixtures_and_runners_leave_decoy_repo_byte_identical[index-only]
tests/test_host_update_env_isolation.py::test_host_update_fixtures_and_runners_leave_decoy_repo_byte_identical[dir-and-worktree]
tests/test_host_update_integration.py::test_wrong_real_adapter_revision_fails
tests/test_host_update_integration.py::test_current_checkout_refreshes_all_from_one_revision
tests/test_host_update_permissions.py::test_unwritable_destination_other_real_adapters_refresh
```

## The question to settle first (unverified)

Two readings, with different fixes:
1. **Product defect.** Mirror generation and the host updater carry the ambient umask into generated or installed files (0664), so on a default Ubuntu host the installed helpers are group-writable, and a refresh disagrees with its own expected inventory (UNAVAILABLE). That would be user-visible and security-relevant: group-writable executables under `~/.claude` / `~/.codex` / `~/.gemini`. The fix is to normalise modes explicitly (0644 / 0755) at write time, independent of umask.
2. **Test defect.** The tests build source trees under the ambient umask and compare them against fixed 0644 expectations. The fix is that fixtures pin their own modes.

Nothing has been checked yet about which reading is true. Start by running a real `cpp-host-update.py refresh` on a throwaway HOME under umask 0002, and inspect the installed modes and the report.

## Acceptance

- The 13 tests pass under umask 0002 and 0022.
- If reading 1: a test shows installed and mirrored files are never group- or world-writable under umask 0002, red on main.
- The `Source permissions` lane (umask 0002 is added by #2191) is demonstrated for these modules.

Related: #2191 (fixtures for gate-tmp parents), #2052 (host-update refresh cost; same modules).


<!-- end of body -->
