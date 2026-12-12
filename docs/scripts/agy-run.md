# agy-run

`scripts/agy-run.py` (library: `lib/agy_run.py`) owns `/agy:ask` and
`/agy:code_review` (#2023). It runs the Antigravity CLI headless (`agy -p`) as a
read-only second opinion and writes a packet. The command family is Claude-only:
it has no generated Codex skill.

```bash
agy-run.py ask         --root REPO --output PACKET           < question
agy-run.py code-review --root REPO --base REF --output PACKET < context
agy-run.py validate    --input PACKET
```

Exit 0: answered, packet written (a new file outside the checkout, mode 0600).
Exit 3: unavailable or refused (`AGY_RUN: refused (<reason>)` on stderr), nothing
claimed. Exit 2: usage.

## Provenance: unattested, never a receipt

agy 1.5.29's headless stream carries no served-model identity, and its log names
only the model it SELECTED ([live measurements](../measurements/agy-run/2026-12-12-live.md),
call 1). Every packet therefore has `provenance: "unattested"` and `model: null`.
`--receipt` is refused by name, and `counter-model-receipt.py write` refuses agy
evidence (it recognises no agy harness; `tests/test_agy_run.py` pins both). The
review is advisory and cannot satisfy the `/flow:auto` counter-model review.
Receipt-grade Antigravity provenance is #1929, then #1886.

## Read-only: five layers, each tested with the others removed

1. **Deny rules** - a per-run `--settings` file denies `write_file(*)`,
   `command(*)`, `mcp(*)`, `execute_url(*)` and `read_url(*)` and sets
   `allowNonWorkspaceAccess: false`. agy enforces these; in headless mode a
   denied call fails and the run continues (live call 2: every attempted write,
   edit, shell command and `git commit` was denied by rule).
2. **Snapshot** - agy's workspace is a private copy of the COMMITTED tree (files
   0444, directories 0555) outside the checkout. Committed symlinks and
   submodules are refused. `code-review` refuses a checkout with uncommitted or
   untracked changes; the diff and context are written into the snapshot.
3. **Sandbox** - `--sandbox` (agy's terminal sandbox; shell commands only).
   Whether it is active on a given host is not measured: agy documents that it
   has no effect where its sandbox is unavailable.
4. **Observation** - the source checkout (HEAD, index, status, tracked bytes)
   and the snapshot (paths, modes, bytes) are fingerprinted before and after;
   any difference refuses.
5. **Stream** - the run is refused if any tool outside the read-only allowlist
   completes, or if any tool name was not measured for 1.5.29 (fail closed on a
   newer agy). A denied attempt (state ERROR) is the deny layer working and does
   not refuse. Step events name tools by permission kind (`read_file`,
   `write_file`, `edit_file`), not by their init-list names.

The runner also requires agy to be exactly 1.5.29 and `init.permission_mode` to
be `request-review`: flags can silently change agy's approval policy (measured:
`--disable-slash-commands` cancels `--mode plan`, which is why plan mode is not
used). The prompt tells agy not to write, run commands, search, delegate or
generate images. In live call 5 that instruction is what stopped a planted
write, before any tool was attempted.

## Credentials and environment

The child environment is built from an ALLOWLIST: `PATH`, `HOME`, `LANG`, `TERM`
and `XDG_*`. An Anthropic key, a Google access token, a GitHub token or a proxy
in the parent environment never reaches agy (red cases in
`tests/test_agy_run.py`). agy signs in with its own login under the real `HOME`;
CPP never reads, copies or moves that credential, and pools no entitlement.

**This is not an OS read sandbox.** agy runs as the same user and can read any
file that user can, including other credentials, by the trust-parity terms the
owner set for Codex children on 2026-12-10 (#2034).

## What agy keeps, and what can leave the host

- agy stores every conversation in its own history under `~/.gemini`
  (`antigravity-cli/brain/<conversation>/`): the question, the review context
  and its reads persist there. Subagent definitions and generated images land in
  the same per-conversation store; no permission rule can deny them, and the
  stream layer refuses a run where they occur.
- **`search_web` is egress no permission kind covers.** A web search can send
  query text, possibly derived from the reviewed code, to Google search BEFORE
  the run is refused. The refusal names `search_web` so the user knows it
  happened. This cannot be prevented at the CLI today.
- Each run spends the signed-in account's Antigravity quota.

## Tests and control

- `tests/test_agy_run.py` - fake-agy tests: allowlist and injected-credential red
  cases, version pin, permission mode, each undeniable tool, an unknown tool, a
  denied attempt that does not refuse, every layer removed in turn, dirty and
  symlinked checkouts, packet placement, receipt refusals, both run locations.
- `controls/agy-run` - committed GOOD/BAD cases against the actual runner, with a
  constructed layer-free anchor that answers every BAD case.
- `make agy-run-check` runs both.
