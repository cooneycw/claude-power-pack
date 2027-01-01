# Flow run record - issue #2254

HISTORICAL RECORD of what was agreed BEFORE the code was written, at the base SHA
each run below names. It is not a description of the shipped system, it is not a
second statement of the issue contract or of a Tier 3 spec, and it does not
graduate. APPEND-ONLY (#1320): each /flow:auto run adds its own `## Run <n>`
section; nothing earlier is edited, and every check reads only its own run.

<!-- flow-run n=1 id=2cc694509b32412795d32f3f1c760b57 -->
## Run 1

- Run-id:            2cc694509b32412795d32f3f1c760b57
- Run-start:         be074bf4bbb5d4d57104e902feb66130de61d38f
- Issue:             #2254
- Base SHA:          be074bf4
- Necessity verdict: Still needed
- Approval:          granted
- Approver:          wave orchestrator (claude-power-pack wave, authority model orchestrator-only), GATE: GO-WITH-CONDITIONS, mailbox rev 6, 2026-12-31T21:21:34-05:00
- Recorded at:       2027-01-01T02:25:00Z

### Section B evidence
Commits since filing (2026-12-31T23:05:36Z): none on origin/main. Merged PRs since 2026-12-31: none. Duplicate or superseding issues inspected: #2253, #2255, #2256, #2257, #2258, #2259, #2260, #2261, #2262, #2063 - none supersede. Sibling worktrees (#2191, #2192, #2209): no unpushed commits on the lane paths.

### Section C - the approved plan
1. `docs/measurements/glimmer/2027-01-01-qualification.md` - answers to the ten questions, each graded measured-against-stub, measured-live or could-not-test; pinned argv; env allowlist actually used; live-call budget; scrub grep commands and result
2. `docs/measurements/glimmer/messages-stub.py` - loopback stub for /v1/messages used for the captures; binds 127.0.0.1 on an ephemeral port
3. `tests/fixtures/delegated-streams/glimmer-claude-code-2.1.358.stub.readonly.stream.jsonl` - read-only argv capture
4. `tests/fixtures/delegated-streams/glimmer-claude-code-2.1.358.stub.exec.stream.jsonl` - exec argv capture
5. `tests/fixtures/delegated-streams/glimmer-claude-code-2.1.358.stub.write-refused.stream.jsonl` - planted write under the read-only argv
6. `tests/fixtures/delegated-streams/glimmer-claude-code-2.1.358.stub.write-control.stream.jsonl` - the same planted write under the unrestricted argv (negative control)
7. `tests/fixtures/delegated-streams/glimmer-claude-code-2.1.358.stub.http400.stream.jsonl` - how the harness reports an HTTP 400 with retries at 0
8. `tests/fixtures/delegated-streams/glimmer-stub-request-shapes.json` - request headers and fields the harness sends, with and without the context cap and per effort level
9. `tests/fixtures/delegated-streams/glimmer-README.md` - what each glimmer file is and what a stub capture does not prove

Scope: 9 new files, no existing file modified; about 250 lines of prose and 150 lines of stub, fixtures as captured.
Conditions of approval: "stub" in every stub-captured filename; per-question grade; no epic "known behaviour" row repeated as fact unless measured; scrub and record the grep; stub on 127.0.0.1 ephemeral port; no thinking budget; child environment built from empty; Q8 negative control with an observable that is not the model's statement; forward-not-allowed branch; PR says Refs #2254; existing README.md untouched; amendments to #2255-#2260 go to the orchestrator as a list.
Risks: the repo is public and captures carry paths, session ids and possibly a hostname, so every fixture is scrubbed and the diff grepped; a repository gate may object to unknown new files; the stub may not satisfy the harness on the first try.

### Lanes for this change
| Lane | Plan |
|---|---|
| Checkout | not applicable - no code path changes; captures run in a temporary directory |
| Harness | not covered - captures use the Claude Code binary only; Codex mirrors untouched |
| Driver | not applicable - no driver surface changes until #2257 |
| Coordination | not applicable - no coordination path touched |
| CI provider | not applicable - nothing reads CI |
| Project state | not applicable - no adopted file or record involved |
| Toolchain version | not covered - one Claude Code version (2.1.358) on this host |
| Clone shape | not applicable - nothing reads history |
| Run location | will test - from another directory (stub and child run from a temporary directory outside the checkout) |
| Gate target | not applicable - no gate changes |
| Wave role state | not applicable - no registry changes |
| CI shape identity | not covered - captured as a non-root local user only |
| Source permissions | not applicable - no permission-sensitive code |
| Home and temporary paths | will test - private HOME (0700 HOME and config directory for the child) |
| Tool discovery | not covered - host PATH only |
| CI environment | not covered - captured with CI unset |

### Readers
- Reader: the tests of later issues in the series (#2255 onward); no existing test reads the new files
