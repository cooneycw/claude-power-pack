<!-- flow-run n=1 id=36ff24934d45479c82c251ea6952ee1a -->
## Run 1 - issue #2208 as read

EVIDENCE OF WHAT THIS RUN READ, not a second statement of the contract.
The issue is the authority; read it. This copy exists so a later check can
report that the source moved. It does not graduate.

- Issue:        #2208
- Read at:      2026-12-24T00:21:32Z
- updatedAt:    2026-12-23T10:51:05Z   (context only - moves on comments and labels)
- Body digest:  3a5a8c43beb9a7a5046df3c43379b86f120270afebf292b0877a0ec89ba0f003   (sha256 of the FULL body; the verdict keys on this)
- Stored bytes: 1388 of 1388 (cap 16384)

### Body as read
## Problem

#2148 runs CPP's own `lib.security` and `lib.cicd` in Python safe-path mode (`-P`), so a consumer repository's `lib/security.py` or `lib/cicd.py` cannot shadow them inside the finish gate and the built-in plans. The **fallback** paths in the command docs still run `-m lib.security` without `-P`, from the consumer's working directory: `.claude/commands/flow/finish.md`, `deploy.md` and `check.md`. Through those paths, a consumer `lib/security.py` can still forge a PASS or force the scan to be skipped, which is the same bypass #2148 closes elsewhere.

Found by the native Claude second review of #2148 (claude-complete wave, 2026-12-23, MEDIUM M3). It was out of that PR's lane, so it is filed here instead of going to the Nit Store, because it is a security bypass, not a nit.

## Fix

Add `-P` (plus the same `PYTHONPATH=<CPP root>` pinning #2148 uses) to every `-m lib.security` / `-m lib.cicd` invocation in those command docs, and in their generated Antigravity and Codex skill copies. Assert this with a doc-command test, so that no flow command doc runs a CPP module without `-P`.

## Acceptance

- A test scans `.claude/commands/**` for `-m lib.` invocations and fails on any without `-P`; it is red on main.
- A consumer-shadowing reproduction through each fallback path is red before the fix and green after.

Blocked by #2148, which lands the `-P` conventions.


<!-- end of body -->

<!-- flow-run n=2 id=6d01dadee8ad4371b3b79b2d1a400444 -->
## Run 2 - issue #2208 as read

EVIDENCE OF WHAT THIS RUN READ, not a second statement of the contract.
The issue is the authority; read it. This copy exists so a later check can
report that the source moved. It does not graduate.

- Issue:        #2208
- Read at:      2026-12-24T20:09:24Z
- updatedAt:    2026-12-24T14:54:12Z   (context only - moves on comments and labels)
- Body digest:  227913c0e9cf99c4324492f16d3550ad4e4a83bde75112d49f62c956b0f46039   (sha256 of the FULL body; the verdict keys on this)
- Stored bytes: 1407 of 1407 (cap 16384)

### Body as read
## Problem

#2148 runs CPP's own `lib.security` and `lib.cicd` in Python safe-path mode (`-P`), so a consumer repository's `lib/security.py` or `lib/cicd.py` cannot shadow them inside the finish gate and the built-in plans. The **fallback** paths in the command docs still run `-m lib.security` without `-P`, from the consumer's working directory: `.claude/commands/flow/finish.md`, `deploy.md` and `check.md`. Through those paths, a consumer `lib/security.py` can still forge a PASS or force the scan to be skipped, which is the same bypass #2148 closes elsewhere.

Found by the native Claude second review of #2148 (claude-complete wave, 2026-12-23, MEDIUM M3). It was out of that PR's lane, so it is filed here instead of going to the Nit Store, because it is a security bypass, not a nit.

## Fix

Add `-P` (plus the same `PYTHONPATH=<CPP root>` pinning #2148 uses) to every `-m lib.security` / `-m lib.cicd` invocation in those command docs, and in their generated Antigravity and Codex skill copies. Assert this with a doc-command test, so that no flow command doc runs a CPP module without `-P`.

## Acceptance

- A test scans `.claude/commands/**` for `-m lib.` invocations and fails on any without `-P`; it is red on main.
- A consumer-shadowing reproduction through each fallback path is red before the fix and green after.

Blocked by #2148, which lands the `-P` conventions.
- Blocked by #2233


<!-- end of body -->
