# Flow run record - issue #2150

HISTORICAL RECORD of what was agreed BEFORE the code was written, at the base SHA
each run below names. It is not a description of the shipped system, it is not a
second statement of the issue contract or of a Tier 3 spec, and it does not
graduate. APPEND-ONLY (#1320): each /flow:auto run adds its own `## Run <n>`
section; nothing earlier is edited, and every check reads only its own run.

<!-- flow-run n=1 id=0893f95a71014adb8a608b216eeaf6c5 -->
## Run 1

- Run-id:            0893f95a71014adb8a608b216eeaf6c5
- Run-start:         4ff858dfd9d5fbde26f4182e5ed74168b7a9e416
### Section B evidence
- commits: none touching `.claude/commands/codex/ask.md` or `scripts/codex-child-env.sh` since `#2150` was opened (10 recent commits inspected through `4ff858df`: `4ff858df`, `06f41b24`, `52253f21`, `acca3af6`, `76bd3643`, `f1276670`, `c5bcd190`, `eeafeb53`, `64b2b976`, `f962c04f`)
- PRs: `#2184`, `#2183`, `#2182`, `#2181`, `#2180`, `#2179`, `#2178`, `#2174`, `#2172`, `#2171`, `#2169`, `#2168`, `#2164`, `#2162`, `#2152` inspected; `#2152` (`#2109`) packaged `codex-ask` for AGY and opened `#2150`; no subsequent PR fixed it
- dup/super: none (`#2032` is broader filesystem-deny / launcher work; `#2150` is the targeted credential-boundary fix)
- siblings: none (`#2122` owns `tests/test_copilot.py`; `#2123` owns `tests/conftest.py` and `tests/test_host_update_*.py`; `controls/antigravity-skill-build/codex-baseline.json` is free)

### Section C - the approved plan
1. `scripts/codex-child-env.sh` - Add `codex_exec_ask()` and CLI dispatch `--exec-ask [--] <codex-exec-args...>` using a strict `env -i` allowlist (`PATH`, `HOME`, `CODEX_HOME`, `TMPDIR`/`TEMP`/`TMP`, `TERM`/`LANG`/`LC_ALL`/`LC_CTYPE`/`TZ`, TLS CA bundles, and userinfo-free proxy vars filtered via `codex_has_http_userinfo`) plus Git/GH neutralizers (`GIT_TERMINAL_PROMPT=0`, `GIT_ASKPASS=false`, `GIT_SSH_COMMAND=false`, `GH_PROMPT_DISABLED=1`), dropping all `ANTIGRAVITY_*`, `CLAUDE_*`, `GH_TOKEN`/`GITHUB_TOKEN`, provider keys, and session tokens before `exec env -i ... codex exec "$@"`. Preserve existing 2-argument `codex-child-env.sh CODEX_HOME WORKTREE` behavior and `CODEX_CHILD_ENV_EXIT=` trap on early validation/unavailable errors.
2. `.claude/commands/codex/ask.md` - Replace `Bash(codex:*)` in `allowed-tools` with `Bash(codex --version), Bash(~/.claude/scripts/codex-child-env.sh --exec-ask:*)` and route all 5 `codex exec` invocations (Step 2 foreground, Options file/stdin context, Options resume, Options network `workspace-write`, Long-running background) through `~/.claude/scripts/codex-child-env.sh --exec-ask -- ...`, staying well under the 1,613-word cap in `.claude/command-word-budgets.tsv` (current 1,558 -> ~1,576 words). AGY `codex-ask/SKILL.md` built by `lib/antigravity_commands.py:3336` inherits all 5 scrubbed invocations automatically.
3. `controls/antigravity-skill-build/codex-baseline.json` - Run `umask 0022 && make codex-skills` and `controls/antigravity-skill-build/tools/attribute-input-delta.py --write` to attribute the updated `flow-auto/scripts/codex-child-env.sh`, `flow-repair/scripts/codex-child-env.sh`, and paired `SHA256SUMS` mirrors.
4. `tests/test_codex_ask.py` - Update `PERMITTED_ASK_ALLOWED_TOOLS` (requiring `Bash(codex --version)` and `Bash(~/.claude/scripts/codex-child-env.sh --exec-ask:*)` while explicitly forbidding `Bash(codex:*)`, `Bash(env:*)`, and unscoped `Bash(~/.claude/scripts/codex-child-env.sh:*)`), symlink `codex-child-env.sh` in existing ask fixtures alongside `counter-model-receipt.py`, update `_extract_documented_codex_command`, and add deterministic red->green tests across all 5 invocation variants on both `canonical` and `generated_agy` markdown verifying synthetic `ANTIGRAVITY_CSRF_TOKEN`, `ANTIGRAVITY_LS_ADDRESS`, `ANTIGRAVITY_CONVERSATION_ID`, `CLAUDE_CODE_SESSION_ID`, `GH_TOKEN`, `OPENAI_API_KEY`, `ANTHROPIC_API_KEY`, `SSH_AUTH_SOCK`, and userinfo-bearing `HTTPS_PROXY` are scrubbed from the child env while safe allowlisted vars pass through, plus fail-closed tests when `codex-child-env.sh` is absent or pre-#2150.

Scope: 7 files (4 product/control/test files + 3 `docs/flow-runs/issue-2150*.md` records; plus future timestamped counter-model receipt under revised `LANE: GRANT`).
Risks:
- Hosts that have not refreshed `~/.claude/scripts/codex-child-env.sh` via `/flow:repair` or `flow-helpers-install.sh` will fail closed on `--exec-ask` (intentional: never silently fall back to leaking `ANTIGRAVITY_CSRF_TOKEN` to `codex exec`).
- Proxy URLs containing embedded `@` userinfo are dropped by `codex_has_http_userinfo` while credential-free proxy URLs (`http://127.0.0.1:1`) remain supported.
- Editing `scripts/codex-child-env.sh` changes Codex skill mirrors (`flow-auto` and `flow-repair`), so `codex-baseline.json` attribution must be derived under `umask 0022` and verified against `test_antigravity_codex_parity.py` and `test_host_update_command.py`.

### Lanes for this change
| Lane | Answer |
|---|---|
| Checkout | will test - temporary disposable repos and linked worktree (`#2150` linked worktree); main checkout verified by existing install tests |
| Harness | will test - Claude install (`.claude/commands/codex/ask.md`) and Codex install (`make codex-skills` + `codex-baseline.json` attribution for `flow-auto`/`flow-repair` mirrors), plus generated AGY `codex-ask/SKILL.md` |
| Driver | not applicable - `/codex:ask` is a standalone read-only command, not a `/flow:auto` delegated driver |
| Coordination | not applicable - no Kyle coordination paths modified |
| CI provider | not applicable - no CI workflow generation or provider logic modified |
| Project state | will test - a repository that has adopted a feature's file or record (`~/.claude/scripts/codex-child-env.sh` installed with `--exec-ask`) and one that has not (missing or stale pre-#2150 `codex-child-env.sh` fails closed without invoking `codex`) |
| Toolchain version | not covered - local host bash/python3/codex; Woodpecker CI exercises pinned image on PR |
| Clone shape | not applicable - does not depend on clone depth or partial-clone filter |
| Run location | will test - invoked from the CPP root and from another directory (temporary consumer `run_cwd` outside CPP root) |
| Gate target | not applicable - no consumer Python/uv runner target modified |
| Wave role state | not applicable - does not touch wave registry |
| CI shape identity | not covered - local non-root; Woodpecker CI exercises pinned image |
| Source permissions | will test - ordinary umask (`umask 0022` for `make codex-skills` canonical 0644/0755 modes) and existing `umask 000` / `002` parity tests (`test_antigravity_codex_parity.py`) |
| Home and temporary paths | will test - ordinary HOME / private HOME (homes with spaces, `0700` `$HOME/.cache/cpp-codex-ask`) and direct TMPDIR (`tmp with spaces`) |
| Tool discovery | will test - host PATH and minimal runtime PATH (missing `codex` exits 127 cleanly) |
| CI environment | not applicable - does not branch on `CI=true` |
| Reader: `lib/antigravity_commands.py` (`build_commands` for `codex-ask`) | tested against real output - `tests/test_codex_ask.py` builds real `codex-ask/SKILL.md` via `agy_cmd.build_commands` and executes all 5 extracted bash blocks |
| Reader: `scripts/check-claude-md-budget.py` (`command-docs-budget-check`) | tested against real output - run `python3 scripts/check-claude-md-budget.py --commands` against updated `.claude/commands/codex/ask.md` |
| Reader: `scripts/codex-skill-sync.py` & `tests/test_antigravity_codex_parity.py` | tested against real output - `make codex-skills`, `attribute-input-delta.py --write`, and real parity/v13 installer tests verify `codex-child-env.sh` mirrors |
| Reader: `scripts/codex-review-run.sh` & `scripts/codex-auto-run.sh` | tested against real output - run `tests/test_codex_review_run.py`, `tests/test_codex_auto_sandbox.py`, and `tests/test_helper_exit_line.py` verifying sourced functions and 2-arg CLI remain intact |
| Reader: `scripts/flow-helpers-install.sh` | tested against real output - `codex-child-env.sh` is already listed at line 157; verified via existing install tests |
