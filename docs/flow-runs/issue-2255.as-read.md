<!-- flow-run n=1 id=a56cc8c69c7449c5a70bc20a3b389cbc -->
## Run 1 - issue #2255 as read

EVIDENCE OF WHAT THIS RUN READ, not a second statement of the contract.
The issue is the authority; read it. This copy exists so a later check can
report that the source moved. It does not graduate.

- Issue:        #2255
- Read at:      2027-01-01T09:01:10Z
- updatedAt:    2027-01-01T08:19:00Z   (context only - moves on comments and labels)
- Body digest:  2f2d4fab67b7cbe889e4de144b8bcc08e9816d738dbea5a578259fcb9f8a2866   (sha256 of the FULL body; the verdict keys on this)
- Stored bytes: 3193 of 3193 (cap 16384)

### Body as read
Part of #2253. Depends on #2254.

## Goal

`/glimmer:ask` and `/glimmer:code_review`: read-only, env-scrubbed, backed by a new `scripts/glimmer-run.py` (library `lib/glimmer_run.py`). Contract as in #2063.

## Design

- **Template:** `scripts/copilot-run.py` / `lib/copilot.py` for the Claude Code child; `scripts/qwen-run.py` for endpoint preflight and local-model provenance. Share code where it is already shared; do not fork the copilot gateway-evidence logic, which does not apply.
- **Endpoint variable:** `GLIMMER_BASE_URL` (value never echoed), model `GLIMMER_MODEL` defaulting to `glimmer`. The runner must **not** read the session's `ANTHROPIC_BASE_URL`; see the collision note in #2253.
- **Child environment built from empty.** Allowlist only: `PATH`, `LANG`, `TERM`, a fresh private `HOME` and `CLAUDE_CONFIG_DIR` outside any checkout, `ANTHROPIC_BASE_URL=$GLIMMER_BASE_URL`, a placeholder `ANTHROPIC_AUTH_TOKEN`, the model variables, `CLAUDE_CODE_DISABLE_NONESSENTIAL_TRAFFIC=1`, the context cap and effort settings fixed by #2254. No parent API keys, no `MAX_THINKING_TOKENS`.
- **Loopback only by default.** Refuse a non-loopback `GLIMMER_BASE_URL` unless explicitly overridden: with a placeholder token, a wrong URL would send the prompt and source to whoever answers.
- **Preflight:** `GET /v1/models` must list the model id, under one deadline. Unreachable, loading (cold start is about 5 minutes) and "model not served" are three distinct named refusals.
- **Read-only by invocation:** `--allowedTools Read Grep Glob`; deny Edit, Write, NotebookEdit, Bash, WebFetch, WebSearch; empty `--mcp-config` with `--strict-mcp-config`; hooks and slash commands off; prompt on stdin.
- **Snapshot and compare:** committed `HEAD` blobs materialised read-only outside the checkout; before/after fingerprints of source and snapshot; any change refuses.
- **Stream validation:** single conversation, matching model id, paired tool records, refusal on any non-read tool. Treat an HTTP 400 as #2254 decides.
- **`code_review`:** output in `/codex:code_review`'s `## Findings` schema, parsed and validated by the runner. Do not rely on `response_format` or forced tool choice.
- **Packet:** new `0600` file, schema `glimmer-run/1`, with honest provenance: served model id as reported by `/v1/models`, Claude Code version, read-only layers, `network: local endpoint, unattested`. The served id is self-reported by an endpoint the operator controls; say so and claim no more.

## Acceptance

- [ ] Planted write attempt refused; negative control fails when the guard is removed.
- [ ] Planted parent env names (`ANTHROPIC_API_KEY` and two others) are not visible to the child.
- [ ] Non-loopback URL refused; unreachable, loading and missing-model each refuse by name within the deadline.
- [ ] `code_review` output validates against the shared findings schema; a malformed model answer refuses instead of passing through.
- [ ] Offline tests run against captured fixtures; bounded live evidence recorded under `docs/measurements/glimmer/`.
- [ ] `docs/scripts/glimmer-run.md`, command docs, word budgets and census updated; control added under `controls/glimmer-run/`.


- Blocked by #2254


<!-- end of body -->
