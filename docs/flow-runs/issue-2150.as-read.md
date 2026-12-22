<!-- flow-run n=1 id=0893f95a71014adb8a608b216eeaf6c5 -->
## Run 1 - issue #2150 as read

EVIDENCE OF WHAT THIS RUN READ, not a second statement of the contract.
The issue is the authority; read it. This copy exists so a later check can
report that the source moved. It does not graduate.

- Issue:        #2150
- Read at:      2026-12-22T05:47:19Z
- updatedAt:    2026-12-19T16:30:47Z   (context only - moves on comments and labels)
- Body digest:  da45ea2fad027d0c14a122f268cdc74b73cb154f919fa321bf11daeb4f633de2   (sha256 of the FULL body; the verdict keys on this)
- Stored bytes: 1053 of 1053 (cap 16384)

### Body as read
## Summary
Found during #2109 Pass-10 counter-model review.

`.claude/commands/codex/ask.md` (and the AGY-packaged `codex-ask` skill derived from it) invokes `codex exec` directly with the parent shell's full environment. Inside Antigravity (`agy`), `run_command` exports `ANTIGRAVITY_CSRF_TOKEN` and `ANTIGRAVITY_LS_ADDRESS` (#2057), which are inherited by the delegated `codex exec` process despite its read-only filesystem sandbox.

## Scope
- Route `codex exec` invocations in `.claude/commands/codex/ask.md` (foreground, resume, background, and network variants) through `scripts/codex-child-env.sh` (or an explicit env-scrubbed wrapper matching `scripts/codex-review-run.sh`) so AGY/Claude session credentials are never exposed to the Codex child.
- Add regression tests with synthetic `ANTIGRAVITY_CSRF_TOKEN` and `ANTIGRAVITY_LS_ADDRESS` verifying they are absent in the child's environment.

(Filed as a dedicated security issue rather than a Nit Store comment because it crosses a session-credential boundary outside #2109's packaging scope.)

<!-- end of body -->
