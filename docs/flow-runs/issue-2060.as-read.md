<!-- flow-run n=1 id=94c4137a03b444c49912e1119ca44967 -->
## Run 1 - issue #2060 as read

EVIDENCE OF WHAT THIS RUN READ, not a second statement of the contract.
The issue is the authority; read it. This copy exists so a later check can
report that the source moved. It does not graduate.

- Issue:        #2060
- Read at:      2026-12-14T08:41:14Z
- updatedAt:    2026-12-13T17:18:07Z   (context only - moves on comments and labels)
- Body digest:  2981a4ea3bfd1f096ac87601f712e556eb7eacc9a682e2cb95af9acaa1892157   (sha256 of the FULL body; the verdict keys on this)
- Stored bytes: 1890 of 1890 (cap 16384)

### Body as read
## Problem

`lib/agy_run.py` (as of PR #2058, head 423ecafd) does not refuse a missing or expired Antigravity login **by name**. The runner rightly never reads agy's credential, but the "not signed in / sign-in required" case surfaces only generically:

- `Refused(f"agy exited {proc.returncode}: {proc.stderr.strip()[:300]}")` (around `lib/agy_run.py:570`), which also copies up to 300 characters of agy's raw stderr into the refusal. That can include agy's interactive sign-in prompt and URL. It isn't a token, but it is raw upstream text in a diagnostic.
- `agy did not finish within the time limit` (around `:534`), after up to `timeout + 60` s (960 s by default), when headless agy waits on its own sign-in flow with stdin at `/dev/null`.

This is UX, not safety: CPP never starts a sign-in and never touches the credential. A downstream keeper non-interference review accepted it as a follow-up rather than a merge blocker, provided it's tracked.

## Scope

1. **Measure** agy's not-signed-in signal headless: exit code, a stream event, or a stderr marker. Version-stamp it.
2. If a reliable signal exists, refuse with a **fixed** message, e.g. `agy is not signed in on this host; sign in interactively with agy, then retry`, with **no stderr echo**, and fail fast instead of waiting out the timeout.
3. Stop echoing raw agy stderr in the generic refusal (or reduce it to a fixed set of recognised diagnostics).
4. A fake-agy case for each: not-signed-in refused by name quickly; generic failure without raw stderr. Each red on the current code.

## Operator constraint to keep

Never point `HOME` or any `XDG_*` variable used by `/agy:*` at a downstream keeper's credential store; the runner must keep using the operator's own agy login.

## Origin

Nit Store #1957 (comment 7650817268), promoted on request during the 2026-12-12 cicd wave. Related: #2023 (PR #2058), #2055, #2057.


<!-- end of body -->

<!-- flow-run n=2 id=a40c04ad992742b3a3b7d39083aca7a9 -->
## Run 2 - issue #2060 as read

EVIDENCE OF WHAT THIS RUN READ, not a second statement of the contract.
The issue is the authority; read it. This copy exists so a later check can
report that the source moved. It does not graduate.

- Issue:        #2060
- Read at:      2026-12-14T09:14:58Z
- updatedAt:    2026-12-13T17:18:07Z   (context only - moves on comments and labels)
- Body digest:  2981a4ea3bfd1f096ac87601f712e556eb7eacc9a682e2cb95af9acaa1892157   (sha256 of the FULL body; the verdict keys on this)
- Stored bytes: 1890 of 1890 (cap 16384)

### Body as read
## Problem

`lib/agy_run.py` (as of PR #2058, head 423ecafd) does not refuse a missing or expired Antigravity login **by name**. The runner rightly never reads agy's credential, but the "not signed in / sign-in required" case surfaces only generically:

- `Refused(f"agy exited {proc.returncode}: {proc.stderr.strip()[:300]}")` (around `lib/agy_run.py:570`), which also copies up to 300 characters of agy's raw stderr into the refusal. That can include agy's interactive sign-in prompt and URL. It isn't a token, but it is raw upstream text in a diagnostic.
- `agy did not finish within the time limit` (around `:534`), after up to `timeout + 60` s (960 s by default), when headless agy waits on its own sign-in flow with stdin at `/dev/null`.

This is UX, not safety: CPP never starts a sign-in and never touches the credential. A downstream keeper non-interference review accepted it as a follow-up rather than a merge blocker, provided it's tracked.

## Scope

1. **Measure** agy's not-signed-in signal headless: exit code, a stream event, or a stderr marker. Version-stamp it.
2. If a reliable signal exists, refuse with a **fixed** message, e.g. `agy is not signed in on this host; sign in interactively with agy, then retry`, with **no stderr echo**, and fail fast instead of waiting out the timeout.
3. Stop echoing raw agy stderr in the generic refusal (or reduce it to a fixed set of recognised diagnostics).
4. A fake-agy case for each: not-signed-in refused by name quickly; generic failure without raw stderr. Each red on the current code.

## Operator constraint to keep

Never point `HOME` or any `XDG_*` variable used by `/agy:*` at a downstream keeper's credential store; the runner must keep using the operator's own agy login.

## Origin

Nit Store #1957 (comment 7650817268), promoted on request during the 2026-12-12 cicd wave. Related: #2023 (PR #2058), #2055, #2057.


<!-- end of body -->
