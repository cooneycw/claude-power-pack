<!-- flow-run n=1 id=73c690cb2eb14b6ead156e8ea3cc44e3 -->
## Run 1 - issue #2256 as read

EVIDENCE OF WHAT THIS RUN READ, not a second statement of the contract.
The issue is the authority; read it. This copy exists so a later check can
report that the source moved. It does not graduate.

- Issue:        #2256
- Read at:      2027-01-01T21:27:03Z
- updatedAt:    2027-01-01T20:53:57Z   (context only - moves on comments and labels)
- Body digest:  ab4d0bd1bfb763543d0352327853797dc47b1882c7db77a1a1369881d14f4a9c   (sha256 of the FULL body; the verdict keys on this)
- Stored bytes: 1763 of 1763 (cap 16384)

### Body as read
Part of #2253. Depends on #2255.

## Goal

Complete the non-lifecycle verbs on `glimmer-run.py`.

- **`/glimmer:status`** (`glimmer-run.py status [--json]`, schema `glimmer-run-status/1`): Claude CLI present and at or above the pinned version; `GLIMMER_BASE_URL` set and loopback; endpoint reachable; model id listed by `/v1/models`. Report `unknown`, never `missing`, when the endpoint cannot be read. Distinguish "tunnel down" from "server still loading". Exit 0 ready, 3 not ready, with a closed set of named reasons. Never echo the URL or raw response bodies.
- **`/glimmer:exec`**: one-shot execution in the current directory. Same empty-environment allowlist and private `HOME`/`CLAUDE_CONFIG_DIR` as the read-only pair; prompt on stdin; process-group cleanup; bounded stdout/stderr; redacted stream artifact; packet schema `glimmer-exec/1` that records requested and observed permission mode and declares network honestly (child Bash is not OS-sandboxed). Web tools denied. Timeout validated like `copilot-run.py exec`, with a default that allows for local speed (about 50 tok/s).
- **`/glimmer:help`**: family overview: what Glimmer is, the tunnel requirement, the variables, cold start, the local-model calibration notes, and when to escalate to `/codex:auto` or `/flow:auto`.

## Acceptance

- [ ] `status` refusal reasons each covered by a test; no URL or body in any output.
- [ ] `exec` kills the whole process group on timeout; packet rejected by the read-only validator and accepted by its own.
- [ ] `exec` works in an empty non-git directory.
- [ ] Bounded live evidence for `status` and `exec`.
- [ ] Symmetry check from #2063 lists `glimmer` with five of six verbs until the auto issue lands, or is updated in that issue.


- Blocked by #2255


<!-- end of body -->
