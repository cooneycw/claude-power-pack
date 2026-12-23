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
installer; its qualified versions are formatted in from `AGY_MEASURED_VERSIONS`
in `lib/agy_run.py`, the measured version set the agy status check uses. Copilot is present when `claude` is on
PATH and the variable NAMES `ANTHROPIC_BASE_URL` and `ANTHROPIC_AUTH_TOKEN`
are set; their values are never read into output.

`classify <harness>` reads `detect` output on stdin and prints `present`,
`absent` or `unverified`. It is the one verdict grammar: `/cpp:init`'s gates,
the receipt writer and the #1894 walkthrough all call it. Exactly one
`HARNESS_PROBE:` line in the producer's own form counts:
- `present agy` followed by `unknown` or a version token;
- a bare `present copilot-gateway`;
- `absent <label>`.

Anything else, and a probe that exits nonzero, is `unverified`.

`runner-links --cpp-dir DIR` checks that `~/.claude/scripts/agy-run.py` and
`copilot-run.py` resolve strictly (every component, in Python, with no GNU
`readlink`) to DIR's own executable runners. It exits 1 and names each one
that does not. The scripts step and the walkthrough both run it.

`/cpp:init` no longer contacts a Copilot gateway: the endpoint auto-probe
(`copilot-endpoint`) was removed from #2111's slice and is tracked as #2127.

Known limitations, shipped with #2111 and tracked separately:
- #2128: the one-verdict rule counts only lines that begin `HARNESS_PROBE: `
  with the space, so a contradictory line written `HARNESS_PROBE:absent` or
  with a tab is not counted. Bash command substitution drops NUL bytes before
  `classify` sees the output. A name-only Copilot detection is reported as
  "configured".
- #2129: some harness-probe tests cannot fail for the reason they name. They
  call `/bin/bash` directly, the failing-probe fixture prints no valid verdict,
  and the no-contact test never inspects the fake gateway's requests.
- #2130: the permission-profile step accepts an existing non-empty
  `.claude/settings.local.json` that is not valid JSON.
- #2131: Step 7 builds its offered steps from the status rows it observed, so
  a lost `agy-status` or `copilot-status` row goes unnoticed.

The receipt writer runs `detect` itself for every `absent` claim and records
the claim `FAILED` unless the probe's own absent line names that step's
harness. `controls/cpp-install-receipt` holds the claimed-absent BAD case and
the hidden-agy GOOD case; `tests/test_cpp_harness_probe.py` holds the hermetic
present/absent, canary and endpoint cases.
