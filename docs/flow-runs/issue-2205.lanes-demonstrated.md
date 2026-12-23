<!-- lanes-demonstrated run=fb99c9d4bdcd449d9ad2da2f441bc97e plan=afe2855257cfa5f51f12ee29858d63940a35d7061fbdfa7c9f0b3013ed2c2bb2 -->

| Lane | Result | Evidence |
|---|---|---|
| Checkout | passed | Linked worktree `/home/cooneycw/Projects/claude-power-pack-issue-2205-fix-claude-run-native-claude-reviews-refused-rate` plus disposable repos in `controls/claude-run` (`linked_worktree: true`) and `tests/test_claude_run.py` |
| Harness | passed | Live `scripts/claude-run.py code-review` on Claude Code `2.1.356` against this `#2205` branch + `lib/claude_run.MANIFEST.sha256` integrity checks (`tests/test_claude_run.py`, `tests/test_flow_helpers_install.py`); Codex baseline sync is deferred until `#2197` merges per wave serialization |
| Project state | passed | Adopted git checkout with `lib/claude_run.MANIFEST.sha256` (`tests/test_claude_run.py`, live `code-review`) and disposable non-CPP fake-Claude repos (`controls/claude-run`) |
| Toolchain version | passed | Host Python 3.11 + live Claude Code `2.1.356` CLI (`rate_limit_event` with `written_at` + `usageScopes.others.<hex>`) and backward-compatible `2.1.322` fixture; CI pinned uv/Python runs in Woodpecker CI |
| Run location | passed | Invoked from `#2205` worktree root and against `--root` target checkouts in `controls/claude-run` and live `code-review` |
| Gate target | passed | CPP worktree checkout (live `code-review`) and disposable fake-Claude repos in `controls/claude-run` and `tests/test_claude_run.py` |
| CI shape identity | passed | Non-root local qualification via `codex-review-run.sh` after `#2197` rebase/baseline sync; uid 0 image runs in Woodpecker CI |
| Source permissions | passed | `umask 022` for `lib/claude_run.py`, `lib/claude_run.MANIFEST.sha256`, and fixtures (post-`#2197` `codex-skill-sync.py` baseline sync deferred until `#2197` merges) |
| Home and temporary paths | passed | Default `HOME`/`TMPDIR` for live `claude-run.py code-review` and isolated `tmp_path`/`TemporaryDirectory` in unit and negative-control runs |
| Tool discovery | passed | Host `PATH` resolving live `claude` (`2.1.356`) and fixture `PATH` prepending fake `claude` shim in `controls/claude-run` |

### Readers of changed outputs

| Reader | Verification |
|---|---|
| `scripts/claude-run.py` | Loads `lib/claude_run.py`, verifies `lib/claude_run.MANIFEST.sha256`, prints `CLAUDE_RUN: refused (<msg>)`; verified by `tests/test_claude_run.py`, `controls/claude-run`, and live `code-review` |
| `scripts/flow-helpers-install.sh` | Installs and `--check`s `claude_run.py` + `claude_run.MANIFEST.sha256`; verified by `tests/test_flow_helpers_install.py` |
| `controls/claude-run/run-case.py` | Evaluates updated `good-rate-limit-event` (with emission witness) and new `bad-unexpected-rate-limit-key`; verified by `scripts/check-negative-controls.py --strict --control controls/claude-run` |
| `tests/test_claude_run.py::test_rate_limit_control_witness_counts_only_emitted_rate_limit_frames` | Reads and mutates `controls/claude-run/cases/good-rate-limit-event/case.fixture`; verified green in `pytest tests/test_claude_run.py` |
| `scripts/codex-skill-sync.py` / `tests/test_antigravity_codex_parity.py` | Mirrors `claude_run.py` + `MANIFEST.sha256` into `codex/skills/flow-{doctor,repair}/lib/` and `controls/antigravity-skill-build/codex-baseline.json`; deferred until `#2197` merges per wave serialization |
