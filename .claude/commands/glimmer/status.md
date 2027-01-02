---
description: Check Glimmer local-endpoint reachability, /v1/models readiness, and Claude Code CLI version
allowed-tools: Bash(python3 scripts/glimmer-run.py status:*)
---

# Glimmer Status: Readiness Check

Check whether the self-hosted Glimmer stack is ready for `/glimmer:ask`,
`/glimmer:code_review`, and `/glimmer:exec`: Claude Code CLI present at or
above the qualified version (`2.1.358`), `GLIMMER_BASE_URL` set to a loopback
address, the endpoint reachable, and the requested model id listed by
`GET /v1/models`.

**Until #2259 this runs from a CPP checkout only.** Run it from the root of the
Claude Power Pack checkout. Never print `GLIMMER_BASE_URL` or raw endpoint
response bodies:

```bash
python3 scripts/glimmer-run.py status
```

Pass `--json` for machine-readable output (`schema: "glimmer-run-status/1"`):

```bash
python3 scripts/glimmer-run.py status --json
```

Optional `--model ID` overrides `GLIMMER_MODEL` (default `glimmer`), and
`--preflight-timeout SECONDS` bounds the probe deadline (`0 < s <= 60`, default
`5`). Do not pass `--allow-non-loopback` unless the user asks for it by name.

On exit 0 (`GLIMMER_STATUS: ready`), report the verified Claude Code version,
model state (`present`), and network posture (`local endpoint, unattested` or
the explicit non-loopback override label).

On exit 3 (`GLIMMER_STATUS: not_ready` or `GLIMMER_RUN: refused (...)`), report
the closed reason list and do not start `/glimmer:exec`, `/glimmer:ask`, or
`/glimmer:code_review`:

- `claude-absent`, `claude-too-old`: install or upgrade Claude Code (`>= 2.1.358`).
- `scratch-inside-checkout`, `scratch-unavailable`: set `TMPDIR` to a writable
  directory outside every git checkout.
- `model-invalid`: fix `GLIMMER_MODEL` or `--model` to a plain model identifier.
- `endpoint-unset`, `endpoint-invalid`, `endpoint-not-loopback`,
  `endpoint-unresolved`: set `GLIMMER_BASE_URL=http://127.0.0.1:<port>`.
- `unreachable`: tunnel down or nothing listening within the deadline; open the
  SSH local forward. Model state is reported as `unknown`, never `missing`.
- `not-ready`: endpoint answered without a usable `/v1/models` list (for
  example HTTP 503 while vLLM is still loading after a reboot; cold start takes
  about 5.5 minutes). Model state stays `unknown`.
- `model-not-served`: `/v1/models` answered cleanly without the requested model
  id (`model.state: "missing"`).
