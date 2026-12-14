# qwen-run

`scripts/qwen-run.py` (library: `lib/qwen_run.py`) owns `/qwen:ask`,
`/qwen:code_review` (#2062), `/qwen:exec`, and `/qwen:status` (#2079). It runs
Qwen Code CLI headless against the configured local Ollama server
(`QWEN_OLLAMA_URL`, value withheld; `QWEN_MODEL`, default `qwen4-code:latest`).
The `qwen` command family stays in `UNPACKAGED_FAMILIES` / `FAMILY_UNAVAILABLE`
(Claude-only, no generated Codex or AGY skill).

```bash
qwen-run.py ask         --root REPO --output PACKET [--file REL ...] < question
qwen-run.py code-review --root REPO --base REF --output PACKET       < context
qwen-run.py exec        [--cwd DIR] --output PACKET [--stream-output JSONL] [--timeout SEC] < prompt
qwen-run.py status      [--json] [--health-timeout SEC]
qwen-run.py validate    --input PACKET
```

CLI parsing uses `allow_abbrev=False` across all parsers and validates
`--timeout` (`1..3600` int) and `--health-timeout` (`0 < t <= 60` finite float)
with unified exit code `3` on invalid values (no flag swallowing).

Exit 0: answered/ready (new `0600` `O_NOFOLLOW | O_EXCL` packet written for
`ask`, `code-review`, and `exec`). Exit 3: unavailable, not ready, or refused
(`QWEN_RUN: refused (...)` on stderr; valid JSON on stdout for `status --json`),
nothing claimed. Exit 2: usage.

## Status (`status [--json]`)

Checks Ollama `/api/version` reachability, dynamic `/api/tags` JSON
`models[].name` presence (#2045; reports `unknown` when Ollama is unreachable
or `/api/tags` is unreadable, never falsely `missing`), and local `qwen` CLI
version and `--output-format` support under one shared monotonic deadline
(`_DeadlineSocket`, `max_bytes + 1` cap, `strict_json_loads`). Raw
`QWEN_OLLAMA_URL` and raw child stderr are never echoed. Emits schema
`qwen-run-status/1` in `--json` mode and exits `0` when ready or `3` when not
ready.

## One-shot Execution (`exec`)

Runs headless Qwen Code (`--approval-mode yolo`) in `--cwd` (works in any
existing directory, including empty non-git directories):

- **Allowlisted child environment** - keeps only `PATH`, `HOME`, `LANG`,
  `TERM`, and `XDG_*` (same allowlist as read-only mode).
- **Dynamic `/api/tags` preflight** - verifies Ollama reachability and exact
  `QWEN_MODEL` presence before launching `qwen`, listing served tags when
  missing and withholding `QWEN_OLLAMA_URL`.
- **Bounded stdin prompt transport** - sends prompts over stdin
  (`--input-format text`, up to `MAX_EXEC_PROMPT_BYTES = 256,000` bytes),
  avoiding `MAX_ARG_STRLEN` limits and `/proc/<pid>/cmdline` exposure.
- **Process-group cleanup** - runs `qwen` with `start_new_session=True` and
  always cleans up the entire process group via `SIGTERM` then `SIGKILL` in
  `finally`, independent of leader liveness.
- **Bounded output and artifacts** - selector-drained stdout (`16 MiB` cap) and
  stderr (`256 KiB` cap), closed non-echoing stderr diagnostics (reports byte
  count only, never raw child stderr), incomplete stdin delivery refusal,
  anchored terminal `[API Error...]` stream detection (#798), structural JSONL
  redaction (preserving JSON keys/types), and atomic `0600` (`O_NOFOLLOW | O_EXCL`
  via sibling temp + `os.link`) writes for `--output` (`qwen-run-exec/1`) and
  optional redacted `--stream-output`.
- **Honest execution posture and strict packet isolation** - `qwen-run-exec/1`
  records both `requested_approval_mode` and `observed_permission_mode`,
  declares `network: "unrestricted (exec)"` (plus `web_tools_used`), is
  validated by `validate_exec_packet()`, and is rejected by read-only
  `qwen-run.py validate` (`validate_packet()` accepts only `qwen-run/1`).

## Read-only (`ask` and `code-review`): five independent layers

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

Every read-only packet (`ask`, `code-review`) and `status` payload carries
`provenance: "local-ollama-advisory"` and `network: "local-only (no-web)"`;
`exec` packets carry `provenance: "local-ollama-advisory"` and
`network: "unrestricted (exec)"` because `exec` does not fence shell/web egress.
`/qwen:code_review` uses `/codex:code_review`'s exact `## Findings` schema,
while `--receipt` is refused by name until a Qwen runtime-evidence adapter
lands under #1929. Gemma (`/gemma:ask`, `/gemma:code_review`) uses OpenCode
rather than Qwen Code CLI and is outside this runner's scope.
