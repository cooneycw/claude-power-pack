# `cpp-harness-probe` - script reference

Per-script history, indexed from [the scripts inventory](../scripts.md).

## `cpp-harness-probe` (#2111)

A mode-0644 checkout helper called with `python3` by `cpp:init` and by
`cpp-install-receipt.py write`. It is not linked into `~/.claude/scripts`.

`detect <codex|qwen|gemma|agy|copilot>` prints one
`HARNESS_PROBE: present|absent <label>` line and, only when absent,
`HARNESS_INSTALL:` guidance, and exits 0 in both states: an absent harness is a supported install. It looks
only on the caller's PATH, so a CLI installed outside that PATH reads as
absent. For `agy` it shows the owner's install text (Google's official installer for
macOS/Linux, the Windows docs URL, the sign-in step) and never runs an
installer; its qualified version is formatted in from `AGY_PINNED_VERSION` in
`lib/agy_run.py`, the pin the agy status check uses. Copilot is present when `claude` is on
PATH and the variable NAMES `ANTHROPIC_BASE_URL` and `ANTHROPIC_AUTH_TOKEN`
are set; their values are never read into output.

`copilot-endpoint` prints `COPILOT_ENDPOINT: https|loopback|other host=<host>`
or `COPILOT_ENDPOINT: unset`. Loopback is the literal `localhost` or an IP
literal whose `ipaddress` form is loopback; there is no DNS resolution, so
`localhost.example.invalid` and `127.0.0.1.example.invalid` read as other. Only
the host is printed, never the path, query or credential.

The receipt writer runs `detect` itself for every `absent` claim and records
the claim `FAILED` unless the probe's own absent line names that step's
harness. `controls/cpp-install-receipt` holds the claimed-absent BAD case and
the hidden-agy GOOD case; `tests/test_cpp_harness_probe.py` holds the hermetic
present/absent, canary and endpoint cases.
