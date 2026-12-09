---
description: Codex synthetic delegated commands overview
---

# Codex delegated commands

The held Stage 2 routes use a credential-free synthetic provider. The trusted supervisor supplies a run ID for the exact checkout, input, and mode. Each command invokes its fixed launcher with one run ID.

| Command | Result |
| --- | --- |
| `/codex:ask` | Private answer to the captured question |
| `/codex:exec` | Validated synthetic proposal for the captured implementation task |
| `/codex:auto` | Validated synthetic proposal for the admitted issue attempt |
| `/codex:code_review` | Private diff-only synthetic report |
| `/codex:status` | Local CLI readiness diagnostics |

A supervisor-issued run for the exact checkout and mode is the precondition. Capability (issue #783) is limited to the synthetic result listed above. A missing launcher or unavailable run ends the command. Synthetic review cannot satisfy a full or required review. Use the regular `/flow:auto` route for issue shipping.

See the [delegated launcher reference](../../../docs/scripts/delegated-launch.md).
