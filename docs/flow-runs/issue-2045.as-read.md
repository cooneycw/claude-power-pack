<!-- flow-run n=1 id=a08ee6450c1d4abba222eef80c4379be -->
## Run 1 - issue #2045 as read

EVIDENCE OF WHAT THIS RUN READ, not a second statement of the contract.
The issue is the authority; read it. This copy exists so a later check can
report that the source moved. It does not graduate.

- Issue:        #2045
- Read at:      2026-12-14T02:57:41Z
- updatedAt:    2026-12-13T11:24:12Z   (context only - moves on comments and labels)
- Body digest:  b4e180bc015dad05edfa26959f60d60a1c47ce88df80033771c34ee980c9d6d0   (sha256 of the FULL body; the verdict keys on this)
- Stored bytes: 3504 of 3504 (cap 16384)

### Body as read
Tier: 2

## Outcome

The qwen lane's model-presence checks stop depending on one baked-in model version. When the configured `QWEN_MODEL` is not served, every check names the models the endpoint *does* serve and tells the operator to set `QWEN_MODEL`, instead of telling them to `ollama pull` a specific historical model.

## Problem (at `7cf22cfb`)

The default `QWEN_MODEL="${QWEN_MODEL:-qwen3.8-code:latest}"` and its install advice (`ollama pull qwen3.8:27b` + an `ollama create qwen3.8-code` recipe) are hard-coded in:

- `.claude/commands/cpp/update.md:1037` (5d.2 Tier 6 refresh) and `:1049-1050`
- `.claude/commands/cpp/init.md:2264`, `:2284-2285` (and prose at `:765`, `:774`, `:2411`)
- `.claude/commands/cpp/status.md:572` (example output `:735`)
- `.claude/commands/qwen/status.md:55`, `:62`
- `.claude/commands/qwen/auto.md:25`, `:545` and prose; `.claude/commands/qwen/exec.md:22`, `:40`; `.claude/commands/qwen/help.md:29-42`
- `templates/delegated-driver-values/qwen.md` (the slot source that `scripts/delegated-core-vendor.py` renders into `/qwen:auto`)

A serving host that has moved to a newer model (observed 2026-12-11: the endpoint serves only `qwen4-code:latest` and `qwen4:35b-a3b`) makes `/cpp:update`, `/cpp:status` and `/qwen:status` report `Model 'qwen3.8-code:latest' missing` and recommend pulling a model the operator deliberately retired. The fix advice is wrong, and replacing the string with `qwen4-code` only moves the same breakage to the next model change.

## Constraints

- `/cpp:update` and `/cpp:init` must keep identical variable names, defaults and diagnosis (the existing "mirror the Tier 6 ... checks from `/cpp:init`" rule in `cpp/update.md`).
- Do NOT edit pinned historical copies: `controls/driver-parity/base-tree/**` and `controls/delegated-qwen-plan-lanes/anchors/**` are frozen inputs; neither is `tests/fixtures/npm_global_upgrade/update_5d_pre_fix.md`.
- Edit `templates/delegated-driver-values/qwen.md` and re-render, not the generated `/qwen:auto` text directly.
- Do not change the default model tag in this issue unless the `/qwen:auto` lane (Qwen Code CLI headless) has been shown end to end on the new model; the 2026-12-11 qwen4 evidence came from Claude Code pointed at Ollama's `/v1/messages`, which is a different harness. If the default is not changed, say so in the PR.
- Absence handling stays honest: an unreadable `/api/tags` is still `[?] unknown`, never "missing" (#1263).

## Acceptance

- When `QWEN_MODEL` is absent from a readable `/api/tags`, each check prints the served model names (at minimum those whose name contains `qwen`, or all if none do) and a `set QWEN_MODEL=<one of these>` instruction; the version-specific `ollama pull`/`ollama create` recipe moves to `/qwen:help` as one example, not the remedy.
- Committed cases against a stub `/api/tags`: (a) configured model present → `[x] Model present`; (b) configured model absent, other qwen models served → `[ ]` line that lists them; (c) unreadable tags → `[?] unknown`. Case (b) is the negative control: run it on the pre-change text and show it does not list the served models.
- The `/cpp:update` ↔ `/cpp:init` parity holds (existing parity tests, or a new one if none covers this block).
- `make verify` passes.

## Related

- Nit Store #1957 comment (2026-12-11): `lane-serveability-check.sh` mislabels a 404 "model not found" as "in its catalogue but cannot be served" — same root symptom, separate script; out of scope here unless trivially shared.


<!-- end of body -->
