# Flow run record - issue #2213

HISTORICAL RECORD of what was agreed BEFORE the code was written, at the base SHA
each run below names. It is not a description of the shipped system, it is not a
second statement of the issue contract or of a Tier 3 spec, and it does not
graduate. APPEND-ONLY (#1320): each /flow:auto run adds its own `## Run <n>`
section; nothing earlier is edited, and every check reads only its own run.

<!-- flow-run n=1 id=2e682053acaa40eda9c0a811488501d4 -->
## Run 1

- Run-id:            2e682053acaa40eda9c0a811488501d4
- Run-start:         9cc99f555bf1274ffcb50e6d72afc636051e3db7
- Issue:             #2213
- Base SHA:          9cc99f555bf1274ffcb50e6d72afc636051e3db7
- Necessity verdict: Still needed
- Approval:          granted
- Approver:          orchestrator (GATE: GO-WITH-CONDITIONS #2213, outbox-worker-04.md rev 28)
- Recorded at:       2026-12-24T03:05:00Z

### Section B evidence
- Base HEAD `9cc99f55` (and current `origin/main` `4bd8aafa`): inspected recent commits since #2213 creation (`9cc99f55`, `4bd8aafa` / PR #2225 `#2212`, PR #2215 `#2191` finish-gate umask 0002). None normalize `scripts/codex-skill-sync.py` write/install modes or fix the remaining 13 failing pytest nodes under `umask 0002`.
- Empirical evidence collected on `9cc99f55` under `umask 0002` (all in disposable `/tmp` homes/clones):
  - `make codex-skills` (`scripts/codex-skill-sync.py --write`): `0002` clone produces 340 `0664` files and 153 group-writable `0775` executables; `0022` clone produces 326 `0664` files; skips mode repair when bytes match.
  - `scripts/codex-skill-sync.py --install` (throwaway `HOME`): installs 339 `0664` files and 153 group-writable `0775` executables directly into `~/.codex/skills/`.
  - `cpp-host-update.py refresh` + `verify` (throwaway `HOME`, fresh): `HOST_UPDATE: current`, exit 0, 0 group-writable installed files/dirs across `.claude`/`.codex`/`.gemini`/`.qwen`.
  - All 13/13 issue pytest nodes reproduced RED on `9cc99f55` under `umask 0002` (`13 failed in 158.68s`).
- Related issues inspected: `#2191` (finish-gate umask 0002, merged in PR `#2215`), `#2212` (env handoff, merged in PR `#2225`). No duplicate or superseding issue closes `#2213`.

### Section C - the approved plan
1. `scripts/codex-skill-sync.py` - Normalize output and installed modes to `0644` files and `0755` executables/dirs independent of umask, derive executable bit from git index `100755` with `st_mode & 0o111` fallback so `0775` and `0755` checkouts produce identical output, repair stale modes even when content bytes already match, and keep `--check` content-only.
2. `lib/host_update/host.py` - Detect mode-only legacy mismatches in `CopyAdapter.bootstrap` / `LegacyMigrationRequired` so pre-existing group-writable legacy installs stay frozen (exit 4, no auto-adopt or chmod) while explicitly naming permissions/modes (not byte difference) as the cause plus the remedy.
3. `docs/scripts/codex-skill-sync.md` - Document the write/install `0644`/`0755` normalization, git-index executable derivation, and the explicit decision to keep `--check` content-only because CI clones at `0666`/`0777`.
4. `tests/test_codex_skill_sync_umask.py` - New RED-first regression suite covering `--write` and `--install` under `umask 0002` and `0000`, `0775` vs `0755` checkout parity via git index, in-place mode repair when bytes match, `cpp-host-update.py refresh` + `verify` under `0002`, and pre-existing group-writable legacy install freeze diagnostic (permissions cause + remedy, no file mutation).
5. `tests/test_host_update_adapters.py` - Capture `before = files(outside)` before `refresh(adapter, req)` in `test_prefix_alias_refused_before_source_git` instead of hardcoding `0o644` for an ambient-umask sentinel.
6. `tests/test_host_update_command.py` - Run the immutable historical checkout (`5204ea06`/`40d25173`) and historical `codex-skill-sync.py --install` in `test_real_historical_installer_population` under `0o022`, keeping current `CodexAdapter` and `run_maintained` under ambient umask.
7. `tests/test_antigravity_codex_parity.py` - Run the immutable historical `40d25173` pinned generator under `0o022` and current `scripts/codex-skill-sync.py` under the parameterized mask (`0o022`, `0o002`), dropping the `& ~0o020` workaround for current builds and asserting exact `0644`/`0755` mode parity.
8. `controls/antigravity-skill-build/codex-baseline.json` - Re-derive the 4 self-bundled `codex-skill-sync.py` and `SHA256SUMS` attribution rows in a fresh `umask 022` clone via `controls/antigravity-skill-build/tools/attribute-input-delta.py --write` (branch-local now; re-derived at queue turn after `#2196`).

Scope estimate: Medium (product fix in `scripts/codex-skill-sync.py` + diagnostic clarity in `lib/host_update/host.py` + 4 test files + docs + `codex-baseline.json`).

Risks and residuals:
- Risk 1: `scripts/codex-skill-sync.py` is self-bundled into `flow-auto` and `flow-finish`, so `codex-baseline.json` moves and must be serialized in queue order after `#2196`, and `calls_network()` AST inspection must remain false on local `git ls-files -s`.
- Risk 2: `LegacyMigrationRequired` `reason` string `"legacy packages require explicit reviewed migration"` is matched verbatim by `.claude/commands/cpp/update.md:767` and must stay exact while conflict reasons and remedy carry the mode-only distinction.
- Pre-existing out-of-scope residual: automatic repair or auto-adoption of mode-only drift on pre-existing legacy installs is intentionally deferred (do not auto-adopt or chmod user files in this PR).
- Unverified residual question: the CPP git checkout's own `0775` files under `umask 0002` (for example `~/.claude/scripts` symlink targets) are git-checkout behavior, not `codex-skill-sync.py`; unverified whether any CPP reader trusts checkout modes (explicitly out of scope for `#2213`).

### Lanes for this change
| Lane | Plan |
|---|---|
| Checkout | will test - main checkout (disposable clone) and linked worktree (`scripts/codex-skill-sync.py` resolves `.git` file or dir via `git -C`) |
| Harness | will test - Codex install (`codex-skill-sync.py --write`/`--install` and `cpp-host-update.py` CodexAdapter) and Claude install (host-update refresh across Claude install, Codex install, and AGY) |
| Driver | not applicable - no driver semantics change; self-bundled mirrors in `flow-auto` and `flow-finish` re-verified by `codex-baseline.json` |
| Coordination | not applicable - no Kyle or wave coordination code touched |
| CI provider | will test - Woodpecker (CI clones at `0666`/`0777`; `--check` explicitly stays content-only); GitHub Actions and none recorded not applicable |
| Project state | will test - a repository that has adopted a feature's file or record (git repo with tracked `scripts/`) and one that has not (git-less checkout or non-git fixture falls back to `st_mode & 0o111`) |
| Toolchain version | will test - the host or container's installed versions (pure stdlib `os`/`stat`/`subprocess`, verified with plain stdlib Python); CI's pinned uv and Python exercised in Woodpecker CI |
| Clone shape | will test - a full clone with all refs (disposable clone tests); depth-1 and depth-1 with filter=tree:0 work for `git ls-files -s` local index (`test_real_historical_installer_population` retains `skip_in_partial_clone`) |
| Run location | will test - invoked from the CPP root and from another directory (`git -C <REPO_ROOT>` and `--output-root` are cwd-independent) |
| Gate target | not applicable - no consumer gate runner change |
| Wave role state | not applicable - no wave registry change |
| CI shape identity | will test - non-root local under `umask 0002`, `0022`, `0000`; real uid 0 pinned image not covered locally |
| Source permissions | will test - ordinary umask, umask 000, and umask 0002 with `0775`/`0755`/`0777` source checkouts |
| Home and temporary paths | will test - ordinary HOME and private HOME, direct TMPDIR (disposable `tmp_path` homes only; symlink TMPDIR covered by existing host-update suite) |
| Tool discovery | will test - host PATH and minimal runtime PATH with staged Git and Make (`test_plain_runtime_production_without_yaml` plus git-unavailable `st_mode` fallback) |
| CI environment | will test - CI unset and CI=true compatibility in parity and baseline tests |

### Readers
- Reader: `lib/host_update/codex.py` (`CodexAdapter.build`) - runs `scripts/codex-skill-sync.py --write --output-root` and reads `stat.S_IMODE` into `ExpectedMember`; requires `0o644`/`0o755` per `Policy.regular_member`.
- Reader: `lib/host_update/host.py` (`CopyAdapter.bootstrap`) and `.claude/commands/cpp/update.md` (`# CPP_SHARED_REFRESH`) - inspect legacy `~/.codex/skills` modes and render `LegacyMigrationRequired` conflicts and remedy.
- Reader: `scripts/cpp-host-update.py` - prints JSON and human rows for `LegacyMigrationRequired` conflicts and remedies.
- Reader: `controls/antigravity-skill-build/tools/attribute-input-delta.py` and `tests/test_antigravity_codex_parity.py` - require canonical `0644`/`0755` modes from `scripts/codex-skill-sync.py --write`.
- Reader: `controls/codex-skill-sync-over-bundle`, `controls/codex-skill-sync-remap`, `controls/codex-skill-sync-network-detector`, `controls/codex-skill-install-fidelity`, `controls/antigravity-skill-build` - negative controls over `codex-skill-sync.py` and `antigravity-skill-build`.
