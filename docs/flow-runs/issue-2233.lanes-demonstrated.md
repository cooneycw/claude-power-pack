<!-- lanes-demonstrated run=a463cad51f0a472da572cdcbb0519d00 plan=7a852b880542cacda0fcad2a7736f6640c317b4cdae273a15317955a4010397d -->

| Lane | Result | Evidence |
|---|---|---|
| Checkout | passed | `tests/test_cpp_python_launcher.py`: a real `git init` repository and a real `git worktree add` linked worktree (`test_real_git_checkouts_mark_the_untrusted_tree`), plus hand-built `.git` directory and `.git` file markers; this run itself is a linked worktree |
| Harness | passed | Claude documents run verbatim (`tests/test_command_import_isolation_consumer.py`); real Codex generation, with the generated `secrets-get` block executed; a really packaged Qwen `security-quick` block executed; the real AGY builder fed a controlled appended block, taken from the generated skill and executed (`tests/test_command_launcher_doc_scan.py`). AGY packages no document converted here; its first real conversion arrives with #2208 |
| Driver | not applicable | no driver parity verb changed |
| Coordination | not applicable | no coordination code touched |
| CI provider | not applicable | no provider detection or workflow generation changed |
| Project state | passed | a consumer carrying decoy `lib/` modules, fake tools, its own launcher copy and every root marker; and an ordinary consumer with none of them |
| Toolchain version | not covered | a `python3` reporting 3.10 is refused and one that cannot run is reported as such (stub interpreters). Not covered: bash 3.2 itself (the script keeps to that subset; no 3.2 interpreter is available to the suite), and no Python or uv version matrix |
| Clone shape | not applicable | no history inspection |
| Run location | passed | from a consumer directory, a consumer subdirectory, a nested checkout, HOME, and the CPP root itself |
| Gate target | passed | the launcher's side: the caller's `PATH` and a nonempty `UV_PROJECT_ENVIRONMENT` arrive in the handoffs, and a real `lib.cicd detect` is accepted by the handoff reader with an in-tree `PATH` entry leading. Not covered here: a target operation observed running under a distinct consumer interpreter; that is the reader's own territory (`tests/test_runner_target_path.py`, `controls/cicd-target-path`), unchanged by this issue |
| Wave role state | not applicable | no registry or role code touched |
| CI shape identity | demonstrated by the PR pipeline, recorded in the PR body | - |
| Source permissions | passed | `codex-baseline.json` re-derived by `attribute-input-delta.py` in a fresh clone under umask 022; the launcher is `100755` in the index; the generated members' modes are compared by `tests/test_antigravity_codex_parity.py` (green on pretest50, which runs under umask 022) |
| Home and temporary paths | passed | throwaway HOME throughout; the launcher reached through one and five symlink hops; a HOME kept in git |
| Tool discovery | passed | fake `uv`, `python`, `python3`, `env`, `readlink`, `bash` and `sh` first on an in-tree, relative, `.` and empty `PATH` entry, with one positive control per fake; a missing trusted `uv`, `env`, `readlink`, `python3` or `bash` refused by name; `--system` on a `PATH` with no uv |
| CI environment | not applicable | no `CI=true` branching |
| Reader: `scripts/codex-skill-sync.py` | tested against real output | real generation of the ten mirrors; bundled launcher byte-identical to the source |
| Reader: `lib/antigravity_commands.py` | tested against real output | real build; the generated block executed |
| Reader: `lib/qwen_commands.py` | tested against real output | real build of `security-quick`; its block executed |
| Reader: `lib/cicd/__main__.py` (the four `CPP_RUNNER_TARGET_*` handoffs; added after the plan) | tested against real output | a real `-m lib.cicd detect --json` through the launcher; the reader refuses a `PATH` that does not match the handoff |
| Reader: `lib/creds/run.py` (the `CPP_CALLER_*` handoffs; added after the plan, native review) | tested against real output | `lib.creds run -- <command>` through the launcher: the command sees the caller's values, no handoff variable, and the stored secret |
| Reader: `tests/test_antigravity_codex_parity.py` and `tests/test_host_update_command.py` (generated members against the baseline; added after the plan) | tested against real output | full suite on pretest50 |
| Reader: `scripts/verify-coverage-check.py`, `scripts/instrument-census-check.py`, the scripts inventory check | tested against real output | their `make` targets |
| Reader: `tests/test_security_secrets_docs.py` | tested against real output | reads the real documents against `claims.json` |
| Reader: `scripts/check-claude-md-budget.py` | tested against real output | `make command-docs-budget-check` |
| Reader: harness allowed-tools matcher | not covered | matching of the quoted launcher path is unmeasured; the owner verifies that `/secrets:get`, `/secrets:validate` and `/security:quick` run without a new permission prompt |

Not exercised, stated rather than implied: the launcher's own 40-hop bound on
its readlink loop. Linux refuses to open a path through more than 40 links, so
a longer chain fails before the script's first line.

Changed after approval, on the orchestrator's ruling after Codex pass 3 (the
acceptance was amended on the issue): the launcher no longer inspects `-c` code.
`-c` goes to `python -c` unchanged; the `-m` argument is still checked. The
installers `/cpp:init` and `/cpp:update` are readers of `scripts/` as a whole
(they link every executable there); they are unchanged and not exercised here.

Corrected after approval: the gate condition that the launcher is not installed
into `~/.claude/scripts` could not hold, because the installers link every
executable under `scripts/`. The reference now says it is linked like the
others and that the link resolves back to the checkout (orchestrator ruling).

What the run actually exercised, against the lanes the plan record promised.
Written before the pull request opens; "CI shape identity" is demonstrated by
the PR pipeline and recorded in the PR body, with no commit after CI.
