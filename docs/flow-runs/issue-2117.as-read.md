<!-- flow-run n=1 id=524fb18bb23a4390a558a5cffffd329e -->
## Run 1 - issue #2117 as read

EVIDENCE OF WHAT THIS RUN READ, not a second statement of the contract.
The issue is the authority; read it. This copy exists so a later check can
report that the source moved. It does not graduate.

- Issue:        #2117
- Read at:      2026-12-17T16:48:48Z
- updatedAt:    2026-12-16T11:22:51Z   (context only - moves on comments and labels)
- Body digest:  8eb61aeebc400bbbec21a38589facf2a05826a28ef070a3cbd0575cd698050df   (sha256 of the FULL body; the verdict keys on this)
- Stored bytes: 2450 of 2450 (cap 16384)

### Body as read
Found by the Codex review (pass 2, gpt-6.3-astra, scope full) of #2109, at branch head 76218e37. Packaging `/codex:ask` as an Antigravity (AGY) skill exposed this, but the defect is in the canonical `.claude/commands/codex/ask.md`. It is a live correctness defect for Claude-side `/codex:ask` too. By the orchestrator's ruling, #2109 is narrowed to `codex-code_review`, and `codex/ask` stays unavailable on AGY with a reason that names this issue.

## 1. codex/ask cannot attribute its answering model

The procedure requires the answer to be attributed to the model that actually answered. But its default invocation (`.claude/commands/codex/ask.md`, around lines 53-60) neither passes `--json` nor captures a stream:

```bash
codex exec --sandbox read-only --color never --skip-git-repo-check \
    --output-last-message "$ANSWER" "$QUESTION" < /dev/null
```

The attribution step (around lines 131-132) then runs `counter-model-receipt.py rollout-model --exec-log "$STREAM" ...`, and `$STREAM` must hold the current invocation's thread id. Nothing in the procedure sets `$STREAM`, and the long-running variant captures only ordinary output. Even on a fully provisioned host, a session that follows the procedure has no evidence for the model lookup. It must either fail closed with an empty model or guess.

Reviewer's suggestion, verbatim: "Update the canonical Ask procedure to capture `--json` output in a per-invocation stream alongside the answer file. Feed that stream to `rollout-model` and test the generated procedure with a recorded Codex stream."

## 2. The fallback path expands an unset CLAUDE_PLUGIN_ROOT

At `.claude/commands/codex/ask.md:123`:

```bash
[ -f "$CM_RECEIPT" ] || CM_RECEIPT="${CLAUDE_PLUGIN_ROOT}/scripts/counter-model-receipt.py"
```

With `CLAUDE_PLUGIN_ROOT` unset, this becomes `/scripts/counter-model-receipt.py`, an absolute path at the filesystem root. The link is meant to be skipped instead. Guard it with `${CLAUDE_PLUGIN_ROOT:+...}`. Any other `${CLAUDE_PLUGIN_ROOT}/...` fallback with the same shape needs the same guard.

## Done when

- `/codex:ask` writes a per-invocation `--json` stream next to the answer file, and the attribution step reads that stream.
- A test runs the procedure against a recorded Codex stream and gets the model, and it fails on the current procedure.
- An unset `CLAUDE_PLUGIN_ROOT` skips the fallback, with a test.
- After that, `codex/ask` can be packaged as an AGY skill.


<!-- end of body -->
