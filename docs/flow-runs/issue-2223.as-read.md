<!-- flow-run n=1 id=1ed3669df8f447c5bead6d3221ddfb85 -->
## Run 1 - issue #2223 as read

EVIDENCE OF WHAT THIS RUN READ, not a second statement of the contract.
The issue is the authority; read it. This copy exists so a later check can
report that the source moved. It does not graduate.

- Issue:        #2223
- Read at:      2026-12-24T12:58:24Z
- updatedAt:    2026-12-24T00:28:13Z   (context only - moves on comments and labels)
- Body digest:  f8eae06a10a0d4f4b8edfa387790690725abdeb1dbf9ba7148b587e441924ae1   (sha256 of the FULL body; the verdict keys on this)
- Stored bytes: 2102 of 2102 (cap 16384)

### Body as read
## Problem

`python -m` puts the current working directory first on `sys.path`. Every CPP command doc outside `.claude/commands/flow/` that runs a CPP module from the consumer's working directory therefore lets a consumer repository's `lib/<module>.py` shadow CPP's own module. #2208 closes this for the `flow/` command docs; this issue covers the rest.

Inventory at 861b7713 (from the #2208 Step-3 audit): 26 command docs, 40 executable invocations, none with `-P`:

- **`secrets/*.md` (9 files, 15 invocations of `-m lib.creds`): highest severity.** A consumer `lib/creds.py` receives the secret name and arguments, and can return or exfiltrate credentials. Example: `.claude/commands/secrets/get.md:59` `PYTHONPATH="${HOME}/Projects/claude-power-pack" uv run --project ... python -m lib.creds get "$@"`.
- **`security/{deep,explain,quick,scan}.md`:** a consumer `lib/security.py` can forge a scan PASS.
- **`cicd/*.md` (11 files), `cpp/{init,status}.md`, `project/init.md`:** `lib.cicd`. Some docs put `$PWD:` FIRST on PYTHONPATH (`cicd/container.md`, `cicd/pipeline.md`, `cicd/woodpecker.md`).
- Also `.claude/skills/{cicd-verification,secrets}/SKILL.md` (4 invocations).

Pinned-literal readers that must move with the fix: `tests/test_pythonpath_lib_depth.py:268`, `tests/test_security_secrets_docs.py` plus `tests/fixtures/security-secrets-docs/claims.json`, and `scripts/check-cpp-init-cicd-args.py:331` with `controls/cpp-init-cicd-args`.

## Fix

Use the #2148/#2208 isolated shape everywhere: `PYTHONPATH="$CPP_DIR"` (never `:$PYTHONPATH` or `$PWD:`), the env scrub, and `python -P`. Regenerate the Codex, AGY and Qwen copies.

## Acceptance

- #2208's doc-scan test widens from `flow/**` to all of `.claude/commands/**` and `.claude/skills/**`, with zero exemptions, and is red on main.
- A consumer-shadowing reproduction for `lib.creds` (forged secret / exfiltration) and for `lib.security` (forged PASS) is red before the fix and green after.

Blocked by #2208, which lands the doc-scan test and the canonical shape.

Found by the #2208 Step-3 audit, claude-complete wave, 2026-12-23.


<!-- end of body -->
