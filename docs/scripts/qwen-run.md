# qwen-run

`scripts/qwen-run.py` (library: `lib/qwen_run.py`) owns `/qwen:ask` and
`/qwen:code_review` (#2062). It runs Qwen Code CLI headless against the
configured local Ollama server (`QWEN_OLLAMA_URL`, value withheld; `QWEN_MODEL`,
default `qwen4-code:latest`) as a strictly read-only, offline (`no-web`) second
opinion and writes a packet (`qwen-run/1`). The `qwen` command family is
Claude-only (no generated Codex or AGY skill).

```bash
qwen-run.py ask         --root REPO --output PACKET [--file REL ...] < question
qwen-run.py code-review --root REPO --base REF --output PACKET       < context
qwen-run.py validate    --input PACKET
```

Exit 0: answered, packet written (new `0600` file created via `O_NOFOLLOW | O_EXCL`
outside the checkout and its git metadata). Exit 3: unavailable or refused
(`QWEN_RUN: refused (...)` on stderr), nothing claimed. Exit 2: usage.

## Fast server health and endpoint privacy

Before materializing a snapshot or launching `qwen`, the runner performs a
bounded 5-second health check against `/api/version` and `/api/tags`. An
unreachable server or missing `QWEN_MODEL` tag is refused fast by name (listing
served tags when `/api/tags` is readable). The raw `QWEN_OLLAMA_URL` value is
withheld from all stdout, stderr, refusal messages, and packet fields.

**Shared-server contention:** when multiple lanes share the same Ollama host,
long-context prefills can stall. Use `--timeout` to bound the turn and narrow
diff or `--file` context when needed.

## Read-only: five independent layers

1. **Policy (`policy`)** - `--bare --chat-recording=false --approval-mode plan`
   with `--core-tools read_file list_directory glob grep_search`, explicit
   `--exclude-tools` for write/edit/shell/web/task/memory tools, and
   `--mcp-config '{"mcpServers":{}}'`.
2. **Snapshot (`snapshot`)** - private copy of committed `HEAD` blobs (`0444`
   files, `0500` directories) under a verified scratch parent outside the
   checkout and its git/common-git dirs (checked via physical-first `realpath`
   and lexical `normpath` before any temp probe). Committed symlinks and
   submodules are omitted and listed in `source.omitted`.
3. **Sandbox (`sandbox`)** - `--sandbox` enabled automatically for loopback
   Ollama endpoints (`127.0.0.1`, `localhost`, `::1`), skipped for remote
   endpoints where Docker cannot reach LAN/Tailscale (#749), overrideable via
   `QWEN_FORCE_SANDBOX=1|0`.
4. **Observation (`observation`)** - pre/post `source_fingerprint` (HEAD, refs,
   index, status, tracked bytes) and `tree_fingerprint` of the snapshot; any
   mutation refuses.
5. **Stream (`stream`)** - single-conversation JSONL validation requiring
   `permission_mode == "plan"`, matching model tag, paired `tool_use` /
   `tool_result` entries, and refusal on any unknown tool or completed non-read
   tool.

## Provenance and Gemma scope

Every packet carries `provenance: "local-ollama-advisory"`, `network: "local-only (no-web)"`,
the verified `model` tag, and `read_only_proof`. `/qwen:code_review` uses
`/codex:code_review`'s exact `## Findings` schema, while `--receipt` is refused
by name until a Qwen runtime-evidence adapter lands under #1929. Gemma
(`/gemma:ask`, `/gemma:code_review`) uses OpenCode rather than Qwen Code CLI and
is intentionally outside #2062.
