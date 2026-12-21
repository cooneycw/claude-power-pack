# Flow run record - issue #2109

HISTORICAL RECORD of what was agreed BEFORE the code was written, at the base SHA
each run below names. It is not a description of the shipped system, it is not a
second statement of the issue contract or of a Tier 3 spec, and it does not
graduate. APPEND-ONLY (#1320): each /flow:auto run adds its own `## Run <n>`
section; nothing earlier is edited, and every check reads only its own run.

<!-- flow-run n=1 id=902ab467e5df46f4b25d4f0305f65b78 -->
## Run 1

- Run-id:            902ab467e5df46f4b25d4f0305f65b78
- Run-start:         9b0615938312450d48ef064f5b86f371d5642053
- Salvage:           9b0615938312450d48ef064f5b86f371d5642053
- Salvage-Reason:    adopted unmodified: 87b674a7 was written by an Antigravity (Gemini) session (conversation d5899fa4-fae2-471c-97f8-7206f528beb9); 9b061593 commits that session's uncommitted run-case.py PATHS edit byte-for-byte
- Issue:             #2109
- Base SHA:          2079b9ebd99632ddf4a48e74673fdd626c794bbc
- Necessity verdict: Still needed
- Approval:          granted
- Approver:          owner, via the Kyle master job K1385 assignment relayed by the fleet orchestrator
- Recorded at:       2026-12-15T11:05:50Z

### Section B evidence
none - at the base, lib/antigravity_commands.py does not package flow-{auto,start,finish,merge} or codex-{ask,code_review} as AGY skills.

### Section C - the approved plan
1. `lib/antigravity_commands.py` - add flow-{auto,start,finish,merge} and codex-{ask,code_review} to the packaged AGY command set with their marker allowances
2. `antigravity/skills/README.md` - list the newly packaged commands
3. `tests/test_antigravity_command_skills.py` - the ruled set, deterministic build and README agree with the new inventory
4. `controls/antigravity-command-skill-build/run-case.py` - copy charters/ into the control's source snapshot so the packaged flow skills' CHARTER.md resolves

Scope: small. Risk: widening the control's PATHS changes what it sees; shown red before and green after, with its BAD cases still BAD. Risk: a newly packaged command carrying an unmapped Claude-only construct; the build refuses it.

### Lanes for this change

| Lane | Disposition |
|---|---|
| Checkout | will test - linked worktree; main checkout not covered (no install path changes) |
| Harness | will test - Codex install not covered (no Codex mirror change); Claude install not covered - AGY packaging only (`make antigravity-skills-check`, strict antigravity controls) |
| Driver | not applicable - no delegated auto-driver changes |
| Coordination | not applicable - packaging only |
| CI provider | not covered - local checks only until PR CI |
| Project state | not applicable - no adopted-file behaviour |
| Toolchain version | will test - the host or container's installed versions; CI's pinned uv and Python not covered until PR CI |
| Clone shape | not applicable - the control archives HEAD, no history reads |
| Run location | will test - invoked from the CPP root; from another directory not covered |
| Gate target | not applicable - no runner changes |
| Wave role state | not applicable - no wave registry changes |
| CI shape identity | not applicable - no CI shape changes |
| Source permissions | will test - ordinary umask; umask 000 not covered |
| Home and temporary paths | not applicable - no child env changes |
| Tool discovery | not applicable - no PATH lookups |
| CI environment | not covered - local checks only until PR CI |

<!-- flow-run n=2 id=4d9b975799d04ef0ab43460b30b3a223 -->
## Run 2

- Run-id:            4d9b975799d04ef0ab43460b30b3a223
- Run-start:         ed3116005933ed71bc712497da0ecfcc4e3ca2e4
- Base SHA:          ed3116005933ed71bc712497da0ecfcc4e3ca2e4
- Necessity verdict: Still needed
- Approval:          granted
- Approver:          owner (session authorization for CPP AGY Option-B wave #2115/#2117/#2109/#2137/#2138, 2026-12-17)

### Section B evidence
none - at ed3116005933ed71bc712497da0ecfcc4e3ca2e4, both prerequisites (#2115 AGY session identity in flow helpers via PR #2142 and #2117 stream-attributed `/codex:ask` + guarded `CLAUDE_PLUGIN_ROOT` fallbacks via PR #2143) are merged on `main`, while `lib/antigravity_commands.py` still lists `codex/ask`, `flow/auto`, `flow/start`, `flow/finish`, and `flow/merge` in `UNAVAILABLE`.

### Section C - the approved plan
1. `lib/antigravity_commands.py` - promote `codex/ask`, `flow/auto`, `flow/start`, `flow/finish`, and `flow/merge` from `UNAVAILABLE` to `PACKAGED` with explicit measured construct acknowledgements (`claude-plugin-root`, `claude-session-id`, `claude-tool-name`, `native-worktree`), remove obsolete `_AGY_IDENTITY`, and update `FAMILY_UNAVAILABLE["codex"]` to state that `codex/ask` and `codex/code_review` are packaged on AGY
2. `antigravity/skills/README.md` - add `codex-ask`, `flow-auto`, `flow-finish`, `flow-merge`, and `flow-start` to `<!-- agy-packaged:begin -->...<!-- agy-packaged:end -->` and remove the resolved #2115/#2117 bullets from `Not available in AGY, and why`
3. `controls/antigravity-command-skill-build/run-case.py` - add `"charters"` to `PATHS` so `flow/auto.md`'s relative link to `charters/flow/auto/CHARTER.md` resolves in the control's clean archived snapshot (demonstrated RED before adding `"charters"`, GREEN after, with BAD and UNKNOWN cases still detected)
4. `tests/test_antigravity_command_skills.py` - update `RULED`, unavailability assertions, preamble excluded-command negative control (`codex-exec` replacing `codex-ask`), shared-updater installation checks, manifest digest coverage across newly packaged skills, and `flow-auto`/`flow-finish` build assertions against `commands.PACKAGED` directly
5. `docs/ANTIGRAVITY_SETUP.md` - update Option B packaged command/member counts (`41` packages: `18` topic + `23` command-derived, `55` members) to match measured `cpp-host-update.py` / `antigravity-skill-sync.py` output
6. `docs/flow-runs/issue-2109.lanes-demonstrated.md` - record Run 2 demonstrated lanes and changed-output reader dispositions

### Lanes for this change

Reader search: `git grep -l "antigravity_commands\|agy-packaged\|codex-code_review\|ANTIGRAVITY_SETUP" -- lib scripts tests controls docs antigravity` (positive hits: `lib/antigravity_skills.py`, `scripts/antigravity-skill-sync.py`, `lib/host_update/antigravity.py`, `lib/host_update/store.py`, `controls/antigravity-command-skill-build/run-case.py`, `controls/antigravity-skill-build/run-case.py`, `controls/antigravity-skill-install-fidelity/run-case.py`, `antigravity/skills/README.md`, `docs/ANTIGRAVITY_SETUP.md`, `tests/test_antigravity_command_skills.py`, `tests/test_antigravity_codex_parity.py`, `tests/test_antigravity_docs_1894.py`, `tests/test_codex_ask.py`, `tests/test_cross_harness_update.py`, `tests/test_host_update_adapters.py`, `tests/test_host_update_ci_shape.py`, `tests/test_host_update_command.py`).

| Lane | Disposition |
|---|---|
| Checkout | will test - linked worktree (`claude-power-pack-issue-2109-agy-flow-and-codex-ask-skills`); main checkout not covered separately |
| Harness | will test - Claude install and Codex install verified unaffected via parity tests alongside Antigravity Option B build/install (`make antigravity-skills && make antigravity-skills-check`) |
| Driver | will test - `/flow:auto` (packaged as AGY `flow-auto` alongside `flow-start`, `flow-finish`, `flow-merge`, and `codex-ask`); delegated drivers (`/codex:auto`, `/qwen:auto`, `/gemma:auto`, `/copilot:auto`) not covered (remain unpackaged on AGY) |
| Coordination | not applicable - packaging inventory and negative control snapshot paths only |
| CI provider | not covered - local verification until PR Woodpecker CI |
| Project state | will test - a repository that has adopted a feature's file or record and one that has not (adopted vs fresh `~/.gemini/config/skills/` trees in `test_antigravity_command_skills.py` and `test_antigravity_docs_1894.py`) |
| Toolchain version | will test - the host or container's installed versions (Python 3.11, Git, tar, `ruff`, `mypy`); CI's pinned uv and Python not covered until PR CI |
| Clone shape | will test - a full clone with all refs and `ci-shape-check` `depth-1` / `depth-1-tree-0` clone lanes |
| Run location | will test - invoked from the CPP root and from another directory (unrelated scratch repository in `test_antigravity_docs_1894.py`) |
| Gate target | will test - CPP itself (`scripts/antigravity-skill-sync.py` against `controls/antigravity-command-skill-build`); a consumer with its own interpreter and PATH not covered |
| Wave role state | not applicable - `flow/register` and `flow/wave` remain `UNAVAILABLE` |
| CI shape identity | will test - non-root local `ci-shape-check`; real uid 0 container not covered locally until PR CI |
| Source permissions | will test - ordinary umask (`0022` and `0002`); umask 000 covered by `ci-shape-check` |
| Home and temporary paths | will test - isolated `tmp_path` `HOME` and output roots; symlink TMPDIR not covered |
| Tool discovery | not applicable - no binary lookup changes |
| CI environment | not covered - local checks until PR Woodpecker CI |
| Reader: `lib/antigravity_skills.py` and `scripts/antigravity-skill-sync.py` | will test - `make antigravity-skills && make antigravity-skills-check`, `tests/test_antigravity_command_skills.py`, `controls/antigravity-command-skill-build`, and `controls/antigravity-skill-build` |
| Reader: `lib/host_update/antigravity.py` and `lib/host_update/store.py` | will test - `tests/test_antigravity_command_skills.py`, `tests/test_host_update_adapters.py`, `tests/test_host_update_command.py`, `tests/test_cross_harness_update.py`, `tests/test_host_update_ci_shape.py`, and `controls/antigravity-skill-install-fidelity` |
| Reader: `antigravity/skills/README.md` | will test - `test_readme_lists_exactly_the_packaged_commands` in `tests/test_antigravity_command_skills.py` |
| Reader: `docs/ANTIGRAVITY_SETUP.md` and `docs/measurements/antigravity-walkthrough-1894.md` | will test - `tests/test_antigravity_docs_1894.py` and `scripts/check-md-relative-links.py` |
| Reader: `tests/test_codex_ask.py` and `tests/test_antigravity_codex_parity.py` | will test - both pytest suites executed against updated `lib/antigravity_commands.py` |
