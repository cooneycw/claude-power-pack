# Antigravity 1.5.30 not-signed-in signals (2026-12-14, #2060)

Live headless and static measurements for CPP #2060 against the pinned
Antigravity CLI **1.5.30** Linux binary. No operator credentials were read,
copied, modified, or moved; every unsigned-in probe ran inside a throwaway
temporary directory with isolated `HOME` and `XDG_*` variables.

## Artifact

- Version: `1.5.30` (`agy --version` exits 0 in `0.13s` even when unsigned in)
- Size: `344,859,624` bytes
- SHA-256: `54665b3dac7445b08a0c2807e6db12de03ff5872e3d3adb59f8a0a8b1ead9c78`

## Live measurement 1 - `agy login --status`

`agy login --help` documents:

```text
--status  Check current authentication status and exit (0 if signed in, 1 otherwise)
```

| Environment | Exit code | Duration | stdout shape | stderr |
|---|---:|---:|---|---|
| Signed in (operator `HOME`, allowlisted env, `AGY_CLI_DISABLE_AUTO_UPDATE=true`) | `0` | `0.29s` | Single line naming the signed-in account (redacted; never logged or echoed by `agy-run`) | empty |
| Empty `HOME` + empty `XDG_CONFIG_HOME`/`DATA`/`CACHE`/`STATE`, **default `XDG_RUNTIME_DIR`** | `0` | `0.25s` | Single line naming the signed-in account via the running shared host server | empty |
| Empty `HOME` + empty `XDG_*` **including isolated `XDG_RUNTIME_DIR`** | `1` | `0.13s` | empty | `Error: not signed in; run 'agy login' to sign in` |

**Shared-daemon nuance.** On Linux, when a signed-in shared Antigravity server
is already running under the default `XDG_RUNTIME_DIR`, both `agy login --status`
and `agy -p` connect to that shared server even when `HOME` points to an empty
directory. Isolating `XDG_RUNTIME_DIR` reproduces a genuinely unsigned-in host
without touching operator credentials.

## Live measurement 2 - headless `agy -p` when not signed in

Command (same shape as `lib/agy_run.py`, against an empty workspace, `stdin`
closed, isolated `HOME` and `XDG_*` including `XDG_RUNTIME_DIR`):

```text
agy -p "Reply with ok" --output-format stream-json --disable-slash-commands --sandbox --print-timeout 3s --settings <settings.json>
```

| Observation | Measured on `1.5.30` |
|---|---|
| First stderr output | `+0.18s`: `Authentication required. Please visit the URL to log in:` followed by an indented HTTPS OAuth authorization URL (query parameters omitted here; never echoed by `agy-run`) |
| Behavior under `--print-timeout 3s` | **Hangs past `--print-timeout`** (did not exit within an 8s cap or a separate 20s cap without `--print-timeout`); waits for browser callback (`Waiting for authentication (timeout 60s)...` in the binary) |
| Stdout while waiting | empty |
| Behavior on `SIGTERM` | Exits cleanly; emits one `stream-json` `result` event on stdout with `status: "ERROR"`, `error: "authentication failed or timed out"`, `finished_reason: "error"`, and stderr lines `Error: authentication interrupted.` and `error: authentication failed or timed out` |

## Static byte search (`1.5.30`)

Read-only byte search against the verified `1.5.30` binary above (same method
as `2026-12-12-auto-update-flag-static.md`) confirmed the exact adjacent auth
diagnostic strings in this build:

| String | Zero-based offset |
|---|---:|
| `not signed in; run '%s login' to sign in` | `141879605` |
| `Authentication required. Please visit the URL to log in:` (adjacent to `Waiting for authentication (timeout 60s)...`) | `142844034` |
| `Error: authentication required. Run '%s' to log in.` | `142232262` |
| `Error: authentication required. Run '%s' to log in, then retry.` | `142482174` |
| `authentication failed or timed out` | `141665382` |
| `Error: authentication interrupted.` | `141706003` |
| `auth: token expired and refresh token is not set` | `142142808` |
| `oauth2: token expired and refresh token is not set` | `142178362` |
| `billing plan selection is required; run 'agy login' or launch interactively to select a plan` | `142776192` |

## Runner implication

1. Run `agy login --status` right after `agy --version` (same allowlisted child
   environment and `AGY_CLI_DISABLE_AUTO_UPDATE=true`), inspecting only the exit
   code and closed static stderr markers and **never** logging or echoing stdout
   (which contains the signed-in account) or raw stderr.
2. Stream `agy -p` stdout/stderr so if an expired or revoked login triggers an
   interactive auth prompt mid-run, the runner terminates the child immediately
   instead of waiting out the timeout, still drains stdout for `search_web`
   egress observation, and refuses with the fixed message
   `agy is not signed in on this host; sign in interactively with agy, then retry`.
3. Never echo raw `agy` stderr on non-zero exits; map stderr only to a closed
   set of fixed diagnostics (or omit raw stderr).
