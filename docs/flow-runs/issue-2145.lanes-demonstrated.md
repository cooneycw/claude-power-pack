# Lanes demonstrated for #2145

<!-- lanes-demonstrated run=72596123494b49d0a22ea80e345def93 plan=0c67dc2498627cff74ea22270d97dac48a618877f0724c8cbd5720aeeeeeae7a -->

## Run 1, before independent review of the second checkpoint

The focused command was `make test-antigravity-skills AGY_SKILL_TESTS='tests/test_antigravity_command_skills.py -k wave --tb=short -n 4'`.
It passed 11 tests with CI unset and again with `CI=true`. Test names below
refer to that module. The consumer fixture installs the host subset with
`flow-helpers-install.sh`. It supplies an isolated home, a separate verified
CPP checkout path and disposable Git and runtime state.

| Lane | Result | Evidence |
|---|---|---|
| Checkout | passed | `wave_consumer` runs from a consumer main checkout and a linked worker checkout. `test_wave_worker_resets_without_release` adds a second linked checkout. |
| Harness | passed | `test_generated_wave_skills_cover_both_modes_and_remove_claude_instructions` uses the Claude sources and AGY builder. Codex parity ran in the first checkpoint suite. Live AGY and live Claude installs were outside this exercise. |
| Driver | not run | Generated `flow-auto` references and `--driver agy` registration were checked. No live AGY flow-auto implementation session ran. |
| Coordination | passed | `test_generated_wave_shells_register_exchange_rule_and_release` exchanges mailbox messages without Kyle. `test_wave_watch_does_not_stack_on_native_wake` repeats an arm with and without a socket directory. |
| CI provider | not run | Woodpecker runs after PR creation. The local checks do not establish a provider verdict. |
| Project state | passed | `test_shared_updater_installs_command_skills_and_preserves_a_user_skill` covers a fresh install. A disposable home refreshed from b91bd70a failed verification against 828d150c until refreshed from 41 packages and 55 members to 43 and 57. |
| Toolchain version | not run | Local tests used uv 0.12.5 and Python 3.11.16. The planned pinned CI image remains untested. |
| Clone shape | passed | The issue worktree has full history (`git rev-parse --is-shallow-repository` returned false). The consumer uses local commits and an explicit origin/main ref. |
| Run location | passed | The focused make target ran at the CPP root. `test_wave_retained_consumer_blocks` ran completion, the planner with an offline issue snapshot, sweep on an empty worktree inventory apart from main, and registry close from a consumer. |
| Gate target | passed | CPP's AGY tests and command controls ran against CPP. Consumer shell behavior was tested separately from the CPP gates. |
| Wave role state | passed | The exchange test covers fresh registration, release and return. The reset test records PR 73, refuses the implicit move, clears issue 42 and the observation, then assigns issue 43 without release. |
| CI shape identity | passed | Local non-root `codex-review-run.sh --qualify-only` reported GOOD at 828d150c. Root image coverage remains unknown. |
| Source permissions | passed | The focused suite ran under umask 022. The first checkpoint's broader parity run required 022 due to the known host umask 002 sensitivity in #1957. |
| Home and temporary paths | passed | `wave_consumer` isolates HOME and XDG_RUNTIME_DIR below pytest's temporary directory, including paths with spaces. |
| Tool discovery | passed | The focused tests ran on host PATH. The first local qualification also ran the staged Git and Make lanes. |
| CI environment | passed | The focused suite passed both with CI unset and with `CI=true` passed to make. |

## Readers of the changed output

| Reader | Answer |
|---|---|
| Reader: Antigravity skill builder | tested against real output - `_wave_skills` reads the generated package bytes. `bad-unmapped-wave` rejects an extra background instruction. The drift tests reject altered anchors, a retained Claude tool and a retained `--consume`. |
| Reader: Host updater | tested against real output - `cpp-host-update.py` refresh and verify in the disposable upgrade above. The installed wave, register and auto skill bytes matched the generated files. |
| Reader: Registry, mailbox and lexicon | tested against real output - installed helpers process the generated instructions. The tests exercise refusal, peer identity, mailbox receipt, per-writer acknowledgement, lane checks and transition validation. `test_wave_residuals_ignore_consumer_decoy` runs all four ledger commands, refuses an unverified checkout and checks a host copy. Shared-PID claim reconciliation is tracked separately in #2163. |
| Reader: Native AGY runtime | not covered - the tests inspect tool instructions and run shell blocks with fixture identities. Native subagent launch, task notifications and the live message transport were not exercised. |
