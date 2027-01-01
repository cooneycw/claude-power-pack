<!-- flow-run n=1 id=2cc694509b32412795d32f3f1c760b57 -->
## Run 1 - issue #2254 as read

EVIDENCE OF WHAT THIS RUN READ, not a second statement of the contract.
The issue is the authority; read it. This copy exists so a later check can
report that the source moved. It does not graduate.

- Issue:        #2254
- Read at:      2027-01-01T02:19:03Z
- updatedAt:    2027-01-01T00:09:34Z   (context only - moves on comments and labels)
- Body digest:  909a346846ec46b9f05c7f5fe3f4675e3d2477adf40313b94e2e33f75c007d44   (sha256 of the FULL body; the verdict keys on this)
- Stored bytes: 2667 of 2667 (cap 16384)

### Body as read
Part of #2253. **Blocks the rest of the series.**

## Goal

Settle, with recorded evidence, how CPP drives Glimmer headless before any runner is written. The only evidence so far is a handful of small tests from the serving-side session.

## Questions to answer

1. **Harness.** Claude Code on `/v1/messages` (tested, 2.1.352) or OpenCode on the OpenAI-compatible endpoint? Record the decision and the reason. Default if nothing argues otherwise: Claude Code, because it reuses the `/copilot:*` child launcher.
2. **Minimum Claude Code version** and the exact headless argv that CPP will pin.
3. **Context cap.** Does `CLAUDE_CODE_MAX_CONTEXT_TOKENS=262144` stop Claude Code from assuming 1M for the id `glimmer`? What happens at the limit without it?
4. **The HTTP 400s.** 4 of 78 requests failed with 400 in earlier use. Capture one, name the cause (suspects: a fixed thinking budget, an unsupported beta header or field), and say whether the runner must retry, strip something, or refuse.
5. **Thinking and effort.** Which `CLAUDE_CODE_EFFORT_LEVEL` values are accepted, and what the read-only verbs and `exec`/`auto` should default to. Never set `MAX_THINKING_TOKENS`.
6. **Structured output.** Can the model reliably produce the shared `## Findings` schema as plain text? Is `--output-format stream-json` complete and well-formed against this endpoint (paired `tool_use`/`tool_result`, a terminal result record, a model field)?
7. **Longer work.** One multi-file task, one session that passes auto-compact, one run that uses a subagent. Record pass/fail.
8. **Read-only enforcement.** With `--allowedTools Read Grep Glob` and the `/copilot:*` deny list, does a planted write attempt fail? Include the unrestricted control.
9. **Reachability.** Which machines are expected to call Glimmer, and how each gets its local forward. Record only variable names and the shape of the command; no addresses.
10. **The existing interactive launcher** on the second caller VM: read it (with its owning session or the owner) and list any setting it carries that this issue has not covered.

## Deliverable

`docs/measurements/glimmer/<date>-qualification.md` with the answers, the pinned argv and env allowlist, and captured stream fixtures under `tests/fixtures/delegated-streams/` for later issues. No addresses, hostnames or tokens in anything committed.

## Acceptance

- [ ] Each question has an answer backed by a captured run, or is marked "could not test" with the reason.
- [ ] Harness decision recorded with the owner's agreement.
- [ ] A bounded live-call budget is stated and kept.
- [ ] Follow-up issues in the series are amended where the findings change them.


<!-- end of body -->
