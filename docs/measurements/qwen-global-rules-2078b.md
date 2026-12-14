# Live Measurement: Qwen Code `0.15.10` Global Rules (`~/.qwen/QWEN.md`) (#2078 Slice 2)

- **Tool version measured:** `@qwen-code/qwen-code` `0.15.10`
- **Environment:** Isolated disposable `HOME` (`mktemp -d`), zero writes or reads against any operator `~/.qwen/` or credential store; local loopback OpenAI-compatible mock server (`127.0.0.1:<ephemeral>/v1`) capturing outbound model requests with no external network traffic.

## Controlled Probes

Two unrelated temporary git repositories (`repo-alpha` and `repo-beta`, neither containing a repo-level `QWEN.md`) were invoked via `qwen -o json -p "Say ACK"` with a fresh random sentinel token in `$HOME/.qwen/QWEN.md`:

| Probe Case | Repository | `~/.qwen/QWEN.md` | `~/.qwen/AGENTS.md` | Exit Code | Captured Requests | `QWEN.md` Sentinel in Prompt | `AGENTS.md` Sentinel in Prompt |
| --- | --- | --- | --- | --- | --- | --- | --- |
| 1. Sentinel present (repo A) | `repo-alpha` | present (sentinel A) | absent | `0` | 3 | `True` | n/a |
| 2. Sentinel present (repo B) | `repo-beta` | present (sentinel A) | absent | `0` | 3 | `True` | n/a |
| 3. Sentinel removed | `repo-alpha` | absent | absent | `0` | 3 | `False` | n/a |
| 4. Coexisting `AGENTS.md` | `repo-alpha` | present (sentinel A) | present (sentinel B) | `0` | 3 | `True` | `True` |

## Conclusions Driving `#2078-B`

1. `qwen 0.15.10` reliably loads `~/.qwen/QWEN.md` across unrelated git repositories when present and omits it when removed.
2. Unlike Codex's `AGENTS.override.md` (which replaces `~/.codex/AGENTS.md`), `~/.qwen/AGENTS.md` in `qwen 0.15.10` loads **alongside** `~/.qwen/QWEN.md`. Accordingly, `scripts/qwen-global-rules.py` surfaces non-empty `~/.qwen/AGENTS.md` as an informational coexistence warning (`coexisting_agents_md: true`) rather than blocking `current`.
3. Static configuration checks (`scripts/qwen-global-rules.py --check`) verify file fidelity only and explicitly report `runtime_effectiveness: "unknown (static config check only; live Qwen session not probed)"`.
