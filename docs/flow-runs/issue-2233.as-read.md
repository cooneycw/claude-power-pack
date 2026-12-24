<!-- flow-run n=1 id=a463cad51f0a472da572cdcbb0519d00 -->
## Run 1 - issue #2233 as read

EVIDENCE OF WHAT THIS RUN READ, not a second statement of the contract.
The issue is the authority; read it. This copy exists so a later check can
report that the source moved. It does not graduate.

- Issue:        #2233
- Read at:      2026-12-24T14:54:55Z
- updatedAt:    2026-12-24T14:54:11Z   (context only - moves on comments and labels)
- Body digest:  b87ab790408b625935ea2a6d56f944ec3a2abfd60a2522574f7e948c4db0b8fa   (sha256 of the FULL body; the verdict keys on this)
- Stored bytes: 2924 of 2924 (cap 16384)

### Body as read
## Owner decision (2026-12-24)

Import isolation for CPP module launches in command docs goes into ONE audited launcher that the docs call, instead of repeating the inline shape (`PYTHONPATH="$CPP_DIR" env -u ... uv run --project "$CPP_DIR" python -P -m lib.<x>`) on about 68 lines in 33 command docs. The inline shape put #2208 217 words over its command-doc budgets and would put #2223 about 734 over. The owner chose the launcher over raising the budgets.

## What to build

A single launcher, called by absolute path from the docs (for example `"$CPP_DIR/scripts/cpp-python.sh" -m lib.creds get "$@"`), that:

- scrubs the same environment #2148 scrubs (`UV_PROJECT_ENVIRONMENT`, `VIRTUAL_ENV`, `UV_PROJECT`, `UV_WORKING_DIR`, `UV_WORKING_DIRECTORY`, `UV_CONFIG_FILE`, `PYTHONHOME`), pins `PYTHONPATH` to the CPP root only (never the caller's value, never `$PWD`), and runs Python with `-P`;
- derives the CPP root from its OWN location, not from `$CPP_DIR`, the cwd or `PYTHONPATH`, so a consumer cannot redirect it;
- covers every launch form the docs use today: `-m lib.<x> ...` through `uv run --project`, the `python -c` blocks that import `lib.*`, and the system-`python3 -B` form `/cpp:init` uses before uv is available;
- passes through the target handoffs (`CPP_RUNNER_TARGET_PATH`, `_PRESENT`, `CPP_RUNNER_TARGET_UV_PROJECT_ENVIRONMENT`) that #2148 and #2208 preserve, so `make deploy` and target queries still see the consumer's environment;
- refuses anything that is not a CPP module launch (it is not a general command runner), and exits with the child's status.

## Acceptance

- A doc line calling the launcher is SHORTER than today's unisolated line; the affected command docs end at or under their current budgets, with no cap raised.
- The consumer-shadowing reproductions (a consumer `lib/creds.py` intercepting `/secrets:get`; a consumer `lib/security.py` forging PASS) are red on main and green through the launcher.
- A doc-scan test fails on any `-m lib.` or `-c` import of `lib.*` in `.claude/commands/**` and `.claude/skills/**` that does not go through the launcher (scope starts at whatever this issue converts; #2208 and #2223 widen it).
- Generated copies work: say how Codex skill mirrors, and the AGY and Qwen packaged copies, reach the launcher (bundled into the skill, or resolved from the installed CPP checkout), and prove it with a test per harness. If bundling needs a change to the byte-frozen `scripts/codex-skill-sync.py`, stop and report: that needs an owner ruling.
- The launcher's own hijack surface is tested: a consumer `PATH` with a fake `uv` or `python`, a consumer `CPP_DIR`, a symlinked launcher path.

## Sequencing

This lands FIRST. Then #2208 (flow docs) and #2223 (non-flow docs and skills) convert their docs to call it. `scripts/flow-finish-gate.sh` and `lib/cicd/*` keep the #2148 inline shape.

Blocks #2208 and #2223. Part of the release set gated by #2231.


<!-- end of body -->
