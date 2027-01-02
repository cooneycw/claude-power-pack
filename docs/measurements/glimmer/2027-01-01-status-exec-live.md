# glimmer-run.py: live status and exec evidence (issue #2256)

Date: 2027-01-01 (UTC). Claude Code 2.1.358. Part of epic #2253; follows
[the harness qualification](2027-01-01-qualification.md) and
[the read-only runner live evidence](2027-01-01-runner-live.md).

Every live invocation here went through `scripts/glimmer-run.py` itself at
commit `69d7456b` of the issue branch. All temporary directories lived outside
every git checkout at mode `0700`. Model-written files in the two `exec`
invocations were inspected as text and parsed with `ast.parse` only - no
model-written code was imported or executed on the host. Post-Pass-1 review
hardenings (disposable `GIT_OBJECT_DIRECTORY` + `GIT_INDEX_FILE`, unborn-HEAD
and `GIT_DIR`-isolated checkout discovery, `exec` endpoint-echo withholding,
local tool-call correlation IDs in `--stream-output`, four-state `status`
network posture, and schema-preserving `status --json` scratch refusals) are
exercised offline in `tests/test_glimmer_run.py` and `controls/glimmer-run`.
The scrubbed per-invocation metadata log is
`tests/fixtures/delegated-streams/glimmer-status-exec-live-request-log.jsonl`.

## Grades

| Grade | Meaning |
|---|---|
| live | measured here, through `scripts/glimmer-run.py`, against the Glimmer endpoint |
| offline | shown by `tests/test_glimmer_run.py` and `controls/glimmer-run` against a fake child and a loopback stub |
| not measured | stated, with the reason |

## Budget

| | Allowed | Used |
|---|---|---|
| CLI invocations | 6 | 6 (4 `status` probes across closed/open/post-close states, 2 `exec` model runs) |
| Wall time | 15 minutes | < 1 minute (`22:13Z` to `22:13Z`, 23.8 seconds total) |
| Concurrency | one at a time | one at a time |
| Runner commit | - | `69d7456b` |

The ephemeral SSH local forward on `127.0.0.1` was opened immediately after
invocation 1, closed immediately after invocation 5, and confirmed unreachable
by invocation 6. Nothing on the serving machine was modified.

## Invocations

| # | Command | Scenario | Exit | Seconds | Result |
|---|---|---|---|---|---|
| 1 | `status --json` | SSH local forward closed (pre-batch) | 3 | 0.20 | `ready: false`, `reasons: ["unreachable"]`, `endpoint.state: "unreachable"`, `model.state: "unknown"` (never `"missing"`), no URL or port in output |
| 2 | `status --json` | SSH local forward open | 0 | 0.40 | `ready: true`, `reasons: []`, `endpoint.state: "reachable"`, `model.state: "present"` (`endpoint_listed_count: 1`), `cli.version: "2.1.358"`, no URL or port in output |
| 3 | `status` | SSH local forward open (plain text) | 0 | 0.16 | Printed `[x]` readiness checklist and `GLIMMER_STATUS: ready` on stdout with `GLIMMER_RUN_EXIT=0` on stderr; no URL or port in output |
| 4 | `exec` | Brand-new empty non-git `0700` directory (`acceptEdits`) | 0 | 9.19 | Created `clamp.py` (`Write` called once, 5 model replies, `28,644` input / `306` output tokens); `source: null`; `requested_permission_mode == observed_permission_mode == "acceptEdits"`; `sandbox: false`; `clamp.py` parsed with `ast.parse` without execution; `0600` packet rejected by read-only `validate` (exit 3) and accepted by `validate-exec` (exit 0); `0600` redacted stream held 37 structural JSONL records with no prompt, prose, tool payload or address |
| 5 | `exec` | Disposable `0700` git repository with planted arithmetic bug in `tax.py` (`acceptEdits`) | 0 | 13.69 | Called `ToolSearch`, `Read`, `Edit` (9 model replies, `58,128` input / `453` output tokens); fixed `tax.py` arithmetic bug (verified as text + `ast.parse`); bound `source` (`dirty_before: false`, `dirty_after: true`, `head_before == head_after`, 40-hex `tree_after`); `0600` packet rejected by read-only `validate` (exit 3) and accepted by `validate-exec` (exit 0) |
| 6 | `status --json` | SSH local forward closed (post-batch teardown confirmation) | 3 | 0.18 | `ready: false`, `reasons: ["unreachable"]`, `endpoint.state: "unreachable"`, `model.state: "unknown"`, confirming the local forward was closed |

## What was measured live vs offline

- **Live:**
  - `status` distinguishing a closed SSH local forward (`unreachable`, exit 3,
    `model.state: "unknown"`) from an open forward serving `glimmer` (`ready`,
    exit 0, `model.state: "present"`), in both `--json` and plain-text modes,
    with zero URL or port output, plus post-teardown tunnel-closed confirmation.
  - `exec` creating a file in an empty non-git directory (`source: null`) and
    editing a file in a git repository (`source` bound), both under default
    `--permission-mode acceptEdits`, emitting valid `0600` `glimmer-exec/1`
    packets and `0600` structurally redacted stream traces, and cross-checked
    against `validate` (exit 3) and `validate-exec` (exit 0).
- **Offline (`tests/test_glimmer_run.py` and `controls/glimmer-run`):**
  - Every closed `status` reason (`claude-absent`, `claude-too-old`,
    `scratch-inside-checkout`, `scratch-unavailable`, `model-invalid`,
    `endpoint-unset`, `endpoint-invalid`, `endpoint-not-loopback`,
    `endpoint-unresolved`, `unreachable`, `not-ready` HTTP 503 / empty /
    malformed `/v1/models`, and `model-not-served` reporting
    `model.state: "missing"`), plus all four `status` network posture labels.
    Producing `not-ready` or `model-not-served` live would require restarting
    or reconfiguring the shared serving machine, which is out of scope.
  - Process-group `SIGTERM` + `SIGKILL` cleanup on `exec` timeout against a
    `SIGTERM`-ignoring background grandchild, pre-argparse `--timeout` refusal
    (exit 3 `timeout-invalid`), preventive `--disallowedTools` argv check and
    stream web-tool refusal, permission-mode mismatch refusal, disposable
    `GIT_OBJECT_DIRECTORY` + `GIT_INDEX_FILE` non-persistence of uncommitted
    blobs, unborn-HEAD and `GIT_DIR`-isolated checkout discovery, `exec`
    endpoint-echo withholding, and local tool-call correlation IDs in
    `--stream-output`.
- **Not measured:** `--allow-non-loopback` against a real remote non-loopback
  endpoint, `--permission-mode bypassPermissions` live against Glimmer, and
  Claude Code versions other than `2.1.358`.
