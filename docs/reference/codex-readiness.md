# Codex CLI readiness and synthetic eligibility

[/codex:status](../../.claude/commands/codex/status.md) checks standalone
installation, configuration, and MCP registrations. Its CLI readiness result
reports local prerequisites. The doctor output describes the standalone
client's diagnostics.

[Tier 5 of /cpp:init](../../.claude/commands/cpp/init.md#tier-5-disclosure-codex)
links the Codex command documents. Installing the npm package adds a host-wide
executable. The authentication check reads existing state, and a separate
`codex login` invocation manages the standalone client's credentials.

Synthetic delegation requires a run issued by a separate trusted supervisor for
the exact checkout and mode. The supervisor establishes eligibility independently
of the standalone client's installation, login, configuration, and diagnostics.
