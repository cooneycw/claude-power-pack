# Flow run record - issue #2205

HISTORICAL RECORD of what was agreed BEFORE the code was written, at the base SHA
each run below names. It is not a description of the shipped system, it is not a
second statement of the issue contract or of a Tier 3 spec, and it does not
graduate. APPEND-ONLY (#1320): each /flow:auto run adds its own `## Run <n>`
section; nothing earlier is edited, and every check reads only its own run.

<!-- flow-run n=1 id=fb99c9d4bdcd449d9ad2da2f441bc97e -->
## Run 1

- Run-id:            fb99c9d4bdcd449d9ad2da2f441bc97e
- Run-start:         bd2acab283d497fa586d451373a2be520abc1a8a

- Issue:             #2205
- Base SHA:          bd2acab283d497fa586d451373a2be520abc1a8a
- Necessity verdict: Still needed
- Approval:          granted
- Approver:          orchestrator (claude-complete wave, mailbox rev=38, GATE: GO-WITH-CONDITIONS #2205)
- Recorded at:       2026-12-23T07:39:00Z

### Section B evidence
- Commits since 2026-12-23T07:34:19Z: none touching lib/claude_run.py, lib/claude_run.MANIFEST.sha256, tests/test_claude_run.py, controls/claude-run.
- Merged PRs since 2026-12-23: #2203 (06:19:59Z), #2201 (05:38:05Z) — both merged before #2205 was filed; neither touches lib/claude_run.py.
- Duplicate/superseding issues: closed #2105 (PR #2118) added initial rate_limit_event support for Claude 2.1.322; no open issue supersedes #2205.
- Sibling worktrees on this host: none touching lib/claude_run.py, lib/claude_run.MANIFEST.sha256, tests/test_claude_run.py, controls/claude-run.
- Live 2.1.356 probe (key names and Python types only, zero values): top-level adds `written_at: str` (matches `_RFC3339_RE`); nested `rate_limit_info` adds `usageScopes: {"others": {"<12-char-lowercase-hex-id>": {"at_limit": bool, "resets_at": int, "utilization": int}}}`. Both fail on bd2acab2.

### Section C - the approved plan
1. `lib/claude_run.py` - Add `written_at` to `RATE_LIMIT_EVENT_ALLOWED_KEYS` and validate it as an optional RFC3339 string (`_RFC3339_RE`); include sanitized unexpected top-level key names (`_safe_display_token`) in the refusal message without echoing values; extend `_rate_limit_info_ok()` strictly for the named `usageScopes` container allowing only group `"others"` mapping lowercase-hex scope IDs (`[0-9a-f]{1,64}`, digit-leading allowed) to leaf-only dicts (`_rate_limit_window_ok`), naming sanitized unexpected container/group keys in `malformed rate_limit_info` diagnostics.
2. `lib/claude_run.MANIFEST.sha256` - Recompute sha256 of `lib/claude_run.py` so `scripts/claude-run.py` and `scripts/flow-helpers-install.sh` integrity checks stay green.
3. `tests/test_claude_run.py` - Add red-first fixture tests for the live 2.1.356 `rate_limit_event` shape (`written_at` + `usageScopes.others.<hex>`), backward compatibility with 2.1.322 (neither key present), malformed `written_at`, unexpected top-level key refusal naming safe keys and collapsing unsafe keys to `<unrecognised>`, and `usageScopes` refusals (unknown group, non-hex/uppercase/empty scope ID, non-dict entries, smuggled text/list/deeper nesting, zero secret leakage).
4. `controls/claude-run/control.json` - Register new `bad-unexpected-rate-limit-key` negative-control case alongside updated `good-rate-limit-event`.
5. `controls/claude-run/cases/good-rate-limit-event/case.fixture` - Update fixture to include `written_at` and `usageScopes.others.<hex>` while preserving emission witness.
6. `controls/claude-run/cases/bad-unexpected-rate-limit-key/case.fixture` - New committed BAD case verifying refusal names the unexpected key and leaks no secret.
7. `controls/antigravity-skill-build/codex-baseline.json` - Deferred until `#2197` merges; then rebase onto `origin/main` and re-derive via `codex-skill-sync.py` under `umask 022`.

Scope: 7 tracked files (+ run records and post-#2197 codex-baseline.json), ~150-220 lines.
Risks: digit-leading hex scope IDs must not use `_RATE_LIMIT_KEY_RE`; refusal diagnostics must sanitize every key through `_safe_display_token`; `test_rate_limit_control_witness_counts_only_emitted_rate_limit_frames` reads `good-rate-limit-event/case.fixture`; `codex-baseline.json` waits for `#2197`.

### Lanes for this change

| Lane | Status | Values / notes |
|---|---|---|
| Checkout | will test | linked worktree for this run + disposable repos in controls/claude-run and tests/test_claude_run.py |
| Harness | will test | Claude install via live `scripts/claude-run.py code-review` on Claude Code 2.1.356 and `lib/claude_run.MANIFEST.sha256`; Codex baseline synced via `codex-skill-sync.py` after `#2197` merges |
| Driver | not applicable | `lib/claude_run.py` runs identically across non-Claude drivers |
| Coordination | not applicable | no coordination lock or admission logic changed |
| CI provider | not applicable | no CI provider logic changed |
| Project state | will test | a repository that has adopted a feature's file or record (committed git repo with `lib/claude_run.MANIFEST.sha256`) and one that has not (disposable fake-Claude repo without CPP files) |
| Toolchain version | will test | the host or container's installed versions (host Python 3.11 + live Claude Code 2.1.356); CI's pinned uv and Python checked by Woodpecker CI |
| Clone shape | not applicable | no git-history or clone-depth logic changed |
| Run location | will test | invoked from the CPP root and from another directory (worktree root + `--root` external repo) |
| Gate target | will test | CPP itself + disposable fake-Claude repos in `controls/claude-run` and `tests/test_claude_run.py` |
| Wave role state | not applicable | no wave role state logic changed |
| CI shape identity | will test | non-root local via `codex-review-run.sh` after `#2197` rebase/baseline sync; uid 0 image checked by CI |
| Source permissions | will test | `umask 022` for implementation, manifest, and post-`#2197` `codex-skill-sync.py` baseline sync |
| Home and temporary paths | will test | default `HOME`/`TMPDIR` for live `claude-run.py code-review` and isolated `tmp_path` fixtures |
| Tool discovery | will test | host `PATH` with live `claude` binary and minimal fixture `PATH` with fake `claude` shim |
| CI environment | not applicable | no CI-env-dependent behavior changed |
