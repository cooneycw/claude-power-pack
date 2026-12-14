<!-- flow-run n=1 id=d6683b4465bb40d6a392a77895c7ec74 -->
## Run 1 - issue #2062 as read

EVIDENCE OF WHAT THIS RUN READ, not a second statement of the contract.
The issue is the authority; read it. This copy exists so a later check can
report that the source moved. It does not graduate.

- Issue:        #2062
- Read at:      2026-12-14T04:21:54Z
- updatedAt:    2026-12-13T17:18:23Z   (context only - moves on comments and labels)
- Body digest:  1ac361519380db7f49a89bd9e0df7ae11698bd17e60c2bbddc0ab775ee69f9f3   (sha256 of the FULL body; the verdict keys on this)
- Stored bytes: 2253 of 2253 (cap 16384)

### Body as read
## Goal

Add **`/qwen:ask`** and **`/qwen:code_review`**, read-only counterparts to `/codex:ask` and `/codex:code_review` and to `/agy:ask` and `/agy:code_review` (#2023 / PR #2058), backed by the local Qwen model. Today the `qwen` family has only `/qwen:auto`, `/qwen:exec`, `/qwen:status` and `/qwen:help`. `/qwen:exec` is one-shot execution that can act, not a read-only question.

Owner request, 2026-12-12: "claude:ask + claude:code_review + qwen:ask + qwen:code_review - these should all be things."

## Scope

1. **A runner** (following `agy-run` and `codex-review-run`) that drives Qwen Code against the configured `QWEN_OLLAMA_URL` / `QWEN_MODEL` **read-only**: no write/edit tools, scratch outside the checkout, snapshot-and-compare before and after, refusal on any observed write. Local only: no web (Qwen's driver fence is already `no-web`), and say so in the answer.
2. **`/qwen:ask`**: a question plus optional file context; answer relayed verbatim with provenance (model tag, server, read-only proof).
3. **`/qwen:code_review`**: findings on the branch diff in the SAME schema as `/codex:code_review`, so the counter-model receipt can record Qwen as a reviewer (needs a Qwen runtime-evidence adapter under the generic interface, #1929).
4. **Server health**: refuse by name when the Ollama server or model is unreachable (reuse `/qwen:status` checks). Note the known shared-server contention: a long-context prefill can stall when other lanes share the same Ollama.
5. **Gemma**: if the runner is generic over Ollama-backed harnesses, `/gemma:ask` and `/gemma:code_review` should come nearly free. Decide at Step 3; don't silently include or exclude them.

## Acceptance

- [ ] Read-only proven: a planted write attempt is refused, with a negative control.
- [ ] `/qwen:code_review` output validates against the `/codex:code_review` findings schema.
- [ ] An unreachable server or missing model is refused by name, quickly (no long timeout).
- [ ] Live evidence against the real local Qwen server, within a stated call cap.
- [ ] Docs, census and command-docs budget updated.

## Related

#2023 / PR #2058 (agy pair, the template), #2038 (copilot pair), the `/claude:ask` issue filed alongside, #1929 (generic runtime-evidence adapter).


<!-- end of body -->
