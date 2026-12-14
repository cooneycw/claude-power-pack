---
description: Check Copilot gateway reachability, /v1/status schema, quota, and Claude CLI readiness
allowed-tools: Bash(python3 ~/.claude/scripts/copilot-run.py:*)
---

# Copilot Status: Gateway and Readiness Check

Check that the session's Copilot gateway is configured, reachable, enabled, and
has remaining request quota, that `/v1/status` matches the verified schema, and
that the local Claude CLI and managed-policy hook check pass.

Use the paired CPP helper directly. Never print `ANTHROPIC_AUTH_TOKEN`,
`ANTHROPIC_BASE_URL`, or raw gateway response bodies:

```bash
python3 ~/.claude/scripts/copilot-run.py status
```

Pass `--json` for structured output (`schema: "copilot-status/1"`):

```bash
python3 ~/.claude/scripts/copilot-run.py status --json
```

The helper performs one direct, proxy-free, redirect-free, retry-free `GET /v1/status`
with the session bearer token and validates unique-key JSON, scope fields
(`environment`, `session_id`, `generation`, `registration_id`), `enabled`, and
integer quota (`usedRequests`, `remainingRequests >= 1`).

On exit zero (`COPILOT_STATUS: ready`), report the verified environment, session
scope, and remaining request allowance.

On exit 3 (`COPILOT_STATUS: refused; ...`), report the named refusal reason and
do not proceed with `/copilot:exec` or `/copilot:auto`:

- Missing or malformed `ANTHROPIC_BASE_URL` / `ANTHROPIC_AUTH_TOKEN`
- Gateway unreachable, non-200 HTTP response, or `enabled: false`
- Exhausted quota (`remainingRequests == 0` or `premium.state == "exhausted"`)
- Unverified or malformed `/v1/status` schema (including duplicate JSON keys)
- Missing `claude` CLI or unreadable/hook-declaring managed policy

Live `/v1/status` capture remains pending owner-enabled Kyle #3009 gateway
access; local fake-gateway controls do not imply deployed service qualification.
