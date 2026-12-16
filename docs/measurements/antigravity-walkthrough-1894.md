# Bounded Offline Walkthrough: Antigravity Option B Setup and Verification (#1894)

- **Date:** 2026-12-14
- **Base commit exercised:** `2baad71b2765b96263de38e2c323a1b63b1db322` (`#1893` receipted on top of `origin/main` `fec049c4`)
- **Environment:** Disposable `$TMP_HOME`, disposable `$TMP`, clean cloned CPP checkout snapshot `$CPP_SRC` at `$SNAP_REV`, and an unrelated empty git repository `$UNRELATED` (`unrelated-repo/`). Zero writes to the operator's real `$HOME`, zero network calls, and zero live paid-model invocations.
- **Reference guide:** [`docs/ANTIGRAVITY_SETUP.md`](../ANTIGRAVITY_SETUP.md)

## Sandbox Preconditions

Every fenced `bash` block below is directly runnable in order once these variables and fixtures are initialized in a disposable directory:

- `CPP_SRC`: clean checkout snapshot of CPP (`SNAP_REV="$(git -C "$CPP_SRC" rev-parse HEAD)"`).
- `TMP`: disposable scratch directory (`TMPDIR="$TMP"`).
- `TMP_HOME`: disposable `$HOME` containing `$TMP_HOME/.claude/CLAUDE.md` (`# Global rules\nKeep edits scoped.\n`), `$TMP_HOME/.gemini/config/GEMINI.local.md` (`Prefer focused checks.\n`), and no pre-existing `mcp_config.json`.
- `UNRELATED`: disposable empty git repository (`git init -b main "$UNRELATED"`).
- Isolated Git config: `GIT_CONFIG_NOSYSTEM=1`, `GIT_CONFIG_GLOBAL=/dev/null`, and unset `GIT_CONFIG_PARAMETERS` / `GIT_CONFIG_COUNT` so host Git settings (`core.hooksPath`, `cpp.stashGuard=false`) cannot leak into the fixture repo.

## Executed Walkthrough Steps and Observed Outputs

### 1. Fresh Option B install (`--select antigravity --only-selected`)

```bash
python3 -B "$CPP_SRC/scripts/cpp-host-update.py" refresh \
  --source-root "$CPP_SRC" --home "$TMP_HOME" --revision "$SNAP_REV" \
  --select antigravity --only-selected --json
```

- **Observed:** `exit=0`, `action=refreshed`, `after.state=current`, `expected_packages=31`, `examined_members=45/45`.

### 2. Verify self-contained Option B packaging from an unrelated repository

```bash
cd "$UNRELATED"
test -f "$TMP_HOME/.gemini/config/skills/boot/SKILL.md"
test -f "$TMP_HOME/.gemini/config/skills/best-practices/SKILL.md"
test -d "$TMP_HOME/.gemini/config/skills/code-quality/references"
test "$(find "$TMP_HOME/.gemini/config/skills" -type l | wc -l)" -eq 0
```

- **Observed:** `exit=0`; `boot/SKILL.md` and `best-practices/SKILL.md` exist as regular files, multi-file topic skills bundle their external guides self-contained under `references/` (12 topic packages including `cicd-verification`, `code-quality`, `idd-workflow`, `spec-driven-dev`), and zero symlinks exist under `$TMP_HOME/.gemini/config/skills/` (`symlinks=0`).
- **Scope limit (unexercised):** This offline check verifies Option B filesystem packaging and zero checkout links from an unrelated repository; **live Antigravity CLI runtime skill discovery and loading from an unrelated repository is unexercised here and pending bounded runtime evidence**.

### 3. Foreign skill preservation across stale managed refresh

1. Plant a foreign skill, delete a managed skill (`boot/SKILL.md`) to create a real drift input, and run the read-only host check from `$UNRELATED`:

```bash
mkdir -p "$TMP_HOME/.gemini/config/skills/my-foreign-skill"
printf '%s\n' '---' 'name: my-foreign-skill' '---' 'Personal.' \
  > "$TMP_HOME/.gemini/config/skills/my-foreign-skill/SKILL.md"
sha256sum "$TMP_HOME/.gemini/config/skills/my-foreign-skill/SKILL.md" > "$TMP/foreign.sha256"
rm -f "$TMP_HOME/.gemini/config/skills/boot/SKILL.md"
cd "$UNRELATED"
python3 -B "$CPP_SRC/scripts/antigravity-skill-sync.py" --host-check \
  --source-root "$CPP_SRC" --revision "$SNAP_REV" --home "$TMP_HOME" --selected yes --json
```

- **Observed failure detection:** `exit=1`, `after.state=absent`, `conflicts=1`.

2. Recover via the shared updater and verify `boot/SKILL.md` is restored while the foreign skill stays byte-identical:

```bash
cd "$UNRELATED"
python3 -B "$CPP_SRC/scripts/cpp-host-update.py" refresh \
  --source-root "$CPP_SRC" --home "$TMP_HOME" --revision "$SNAP_REV" \
  --select antigravity --only-selected --json
test -f "$TMP_HOME/.gemini/config/skills/boot/SKILL.md"
sha256sum -c "$TMP/foreign.sha256"
```

- **Observed recovery:** `exit=0`, `action=refreshed`, `after.state=current`, `boot/SKILL.md` restored, and `sha256sum -c` passes (`foreign_preserved=True`).

### 4. Global rules positive check and oversize failure inputs

1. Positive check on the installed `GEMINI.md`:

```bash
cd "$UNRELATED"
python3 -B "$CPP_SRC/scripts/antigravity-global-rules.py" --check \
  --home "$TMP_HOME" --selected yes --json
```

- **Observed positive:** `exit=0`, `verdict=current`, `target_bytes<=23800`, host-local `GEMINI.local.md` content merged under `## Antigravity-only additions`.

2. Demonstrated failure input (oversize `>23,800` bytes) on read-only `--check`:

```bash
mkdir -p "$TMP/home-oversize/.claude"
python3 -c 'import pathlib, sys; pathlib.Path(sys.argv[1]).write_text("x" * 24500 + "\n", encoding="utf-8")' \
  "$TMP/home-oversize/.claude/CLAUDE.md"
python3 -B "$CPP_SRC/scripts/antigravity-global-rules.py" --check \
  --home "$TMP/home-oversize" --selected yes --json
```

- **Observed check refusal:** `exit=3`, `verdict=oversize`, `expected_bytes=24992` (hard ceiling 23,800 bytes).

3. Demonstrated failure input (oversize `>23,800` bytes) on `--write`:

```bash
python3 -B "$CPP_SRC/scripts/antigravity-global-rules.py" --write \
  --home "$TMP/home-oversize" --selected yes --json
```

- **Observed write refusal:** `exit=3`, `verdict=refused-oversize`, `expected_bytes=24992` (hard ceiling 23,800 bytes; zero silent truncation).

### 5. Global MCP key-scoped merge and unsupported-transport failure input

1. Pre-seed `$TMP_HOME/.gemini/config/mcp_config.json` with a foreign `foreign-tool` server, run `--agy-merge`, then run the read-only check:

```bash
printf '%s\n' '{"mcpServers": {"foreign-tool": {"command": "echo", "args": ["mine"]}}}' \
  > "$TMP_HOME/.gemini/config/mcp_config.json"
cd "$UNRELATED"
python3 -B "$CPP_SRC/scripts/mcp-drift.py" --antigravity --agy-merge --agy-home "$TMP_HOME" --json
python3 -B "$CPP_SRC/scripts/mcp-drift.py" --antigravity --agy-home "$TMP_HOME" --json
```

- **Observed positive:** `merge_rc=0`, `check_rc=0`, resulting `mcpServers=['foreign-tool', 'playwright', 'second-opinion']`, foreign server preserved untouched.

2. Demonstrated failure input (legacy `/sse` transport):

```bash
mkdir -p "$TMP/home-sse/.gemini/config"
printf '%s\n' '{"mcpServers": {"second-opinion": {"url": "http://127.0.0.1:8080/sse"}}}' \
  > "$TMP/home-sse/.gemini/config/mcp_config.json"
python3 -B "$CPP_SRC/scripts/mcp-drift.py" --antigravity \
  --agy-home "$TMP/home-sse" --agy-select --json
```

- **Observed refusal:** `exit=1`, `verdict=unsupported-transport`.

### 6. Receipt-backed install and counter-model flow

1. **Install receipt (`plan -> real prerequisite steps -> write -> status`):** Runs every required step for `["antigravity"]` (`commands`, `stash-guard`, `scripts`, `permission-profile`, `agy-cli`, `agy-skills`, `agy-global-rules`; since #2111 antigravity needs `scripts`, which links the `agy-run.py` the `/agy:*` commands call), pipes the real observed exit codes on stdin to `cpp-install-receipt.py write`, and verifies `status`:

```bash
cd "$UNRELATED"
python3 "$CPP_SRC/scripts/cpp-install-receipt.py" plan --capabilities '["antigravity"]'
rc_commands=0
CPP_COMMANDS_LINK_HOME="$TMP_HOME" bash "$CPP_SRC/scripts/cpp-commands-link.sh" >/dev/null || rc_commands=$?
rc_stash=0
stash_out="$(env -u GIT_CONFIG_PARAMETERS -u GIT_CONFIG_COUNT \
  GIT_CONFIG_NOSYSTEM=1 GIT_CONFIG_GLOBAL=/dev/null \
  bash "$CPP_SRC/scripts/stash-worktree-guard.sh" --install "$UNRELATED")" || rc_stash=$?
stash_verdict="$(printf '%s\n' "$stash_out" | awk -F': ' '/^STASH_GUARD: /{v=$2} END{print v}')"
if [ "$rc_stash" -eq 0 ] && [ "$stash_verdict" = "installed" ]; then
  stash_outcome="installed"
elif [ "$rc_stash" -eq 0 ] && [ "$stash_verdict" = "current" ]; then
  stash_outcome="already"
else
  stash_outcome="FAILED"
  [ "$rc_stash" -eq 0 ] && rc_stash=1
fi
# scripts: link every executable helper through the declaring seam, as Step 3 does.
rc_scripts=0
mkdir -p "$TMP_HOME/.claude/scripts"
for script in "$CPP_SRC"/scripts/*; do
  [ -f "$script" ] && [ -x "$script" ] || continue
  HOME="$TMP_HOME" bash "$CPP_SRC/scripts/cpp-host-write.sh" link-into "$script" \
    "$TMP_HOME/.claude/scripts" "$(basename "$script")" >/dev/null 2>&1 || rc_scripts=1
done
# The same runner verification the Step 3 fence runs (one implementation, #2111 pass 6).
HOME="$TMP_HOME" python3 "$CPP_SRC/scripts/cpp-harness-probe.py" runner-links --cpp-dir "$CPP_SRC" || rc_scripts=1
# permission-profile: the Cautious profile into the project's settings.local.json (Step 3b).
rc_profile=0
mkdir -p .claude
[ -e .claude/settings.local.json ] || printf '%s\n' \
  '{"permissions": {"allow": ["Read", "Glob", "Grep"], "deny": ["Bash(rm -rf:*)", "Bash(git push --force:*)"]}}' \
  > .claude/settings.local.json || rc_profile=$?
rc_skills=0
python3 -B "$CPP_SRC/scripts/antigravity-skill-sync.py" --host-check \
  --source-root "$CPP_SRC" --revision "$SNAP_REV" --home "$TMP_HOME" --selected yes --json >/dev/null || rc_skills=$?
rc_rules=0
python3 -B "$CPP_SRC/scripts/antigravity-global-rules.py" --check \
  --home "$TMP_HOME" --selected yes --json >/dev/null || rc_rules=$?
# agy-cli became a required step in #2111: observe it with the probe and read the verdict with
# the probe's own grammar (`classify`), as /cpp:init does. A failed probe is unverified.
agy_probe="$(python3 "$CPP_SRC/scripts/cpp-harness-probe.py" detect agy)" \
  && agy_verdict="$(printf '%s\n' "$agy_probe" | python3 "$CPP_SRC/scripts/cpp-harness-probe.py" classify agy)" \
  || agy_verdict=unverified
case "$agy_verdict" in
  present) agy_outcome="already" ;;
  absent) agy_outcome="absent" ;;
  *) agy_outcome="unverified" ;;
esac
python3 -c 'import json, sys; print(json.dumps([
  {"step": "commands", "outcome": "installed" if int(sys.argv[1]) == 0 else "FAILED", "exit_code": int(sys.argv[1])},
  {"step": "stash-guard", "outcome": sys.argv[2], "exit_code": int(sys.argv[3])},
  {"step": "scripts", "outcome": "installed" if int(sys.argv[7]) == 0 else "FAILED", "exit_code": int(sys.argv[7])},
  {"step": "permission-profile", "outcome": "installed" if int(sys.argv[8]) == 0 else "FAILED",
   "exit_code": int(sys.argv[8])},
  {"step": "agy-cli", "outcome": sys.argv[6]},
  {"step": "agy-skills", "outcome": "already" if int(sys.argv[4]) == 0 else "FAILED", "exit_code": int(sys.argv[4])},
  {"step": "agy-global-rules", "outcome": "already" if int(sys.argv[5]) == 0 else "FAILED", "exit_code": int(sys.argv[5])},
]))' "$rc_commands" "$stash_outcome" "$rc_stash" "$rc_skills" "$rc_rules" "$agy_outcome" "$rc_scripts" "$rc_profile" \
  | python3 "$CPP_SRC/scripts/cpp-install-receipt.py" write --project-dir "$UNRELATED" \
      --revision "$SNAP_REV" --capabilities '["antigravity"]' --profile Cautious \
      --offered-steps '["commands","stash-guard","scripts","permission-profile","agy-cli","agy-skills","agy-global-rules"]'
python3 "$CPP_SRC/scripts/cpp-install-receipt.py" status --project-dir "$UNRELATED" --revision "$SNAP_REV"
```

- **Observed positive:** `exit=0`, `CPP_INSTALL_RECEIPT: receipt complete`.

2. **Demonstrated failure input (incomplete AGY install receipt):** Omitting `agy-global-rules` from observed steps on stdin causes `status` to fail closed (since #2111 the block also observes `agy-cli`, `scripts` and `permission-profile`, so `agy-global-rules` is the only missing step):

```bash
mkdir -p "$TMP/unrelated-incomplete"
printf '%s\n' '[
  {"step": "commands", "outcome": "installed", "exit_code": 0},
  {"step": "stash-guard", "outcome": "installed", "exit_code": 0},
  {"step": "scripts", "outcome": "installed", "exit_code": 0},
  {"step": "permission-profile", "outcome": "installed", "exit_code": 0},
  {"step": "agy-cli", "outcome": "already"},
  {"step": "agy-skills", "outcome": "already", "exit_code": 0}
]' | python3 "$CPP_SRC/scripts/cpp-install-receipt.py" write --project-dir "$TMP/unrelated-incomplete" \
    --revision "$SNAP_REV" --capabilities '["antigravity"]' --profile Cautious \
    --offered-steps '["commands","stash-guard","scripts","permission-profile","agy-cli","agy-skills","agy-global-rules"]'
python3 "$CPP_SRC/scripts/cpp-install-receipt.py" status --project-dir "$TMP/unrelated-incomplete" --revision "$SNAP_REV"
```

- **Observed failure detection:** `exit=1`, `CPP_INSTALL_RECEIPT: receipt incomplete`.

3. **Counter-model schema-5 AGY+Codex stored receipt validation (offline):**

```bash
mkdir -p "$TMP/cm-ok"
cp "$CPP_SRC/docs/measurements/counter-model/2026-12-14T173235Z-issue-1893.json" "$TMP/cm-ok/"
python3 "$CPP_SRC/scripts/counter-model-receipt.py" validate --dir "$TMP/cm-ok"
```

- **Observed positive (committed receipt `docs/measurements/counter-model/2026-12-14T173235Z-issue-1893.json`):** `exit=0`, `COUNTER_MODEL_EXAMINED: 1`, `COUNTER_MODEL_RECEIPTS: ok`.

4. **Demonstrated failure input (same-model reviewer/implementer overlap):**

```bash
mkdir -p "$TMP/cm-bad"
python3 -c 'import json, pathlib, sys
doc = json.loads(pathlib.Path(sys.argv[1]).read_text(encoding="utf-8"))
doc["reviewer"] = doc["implementer"]
pathlib.Path(sys.argv[2]).write_text(json.dumps(doc), encoding="utf-8")' \
  "$CPP_SRC/docs/measurements/counter-model/2026-12-14T173235Z-issue-1893.json" \
  "$TMP/cm-bad/2026-12-14T173235Z-issue-1893.json"
python3 "$CPP_SRC/scripts/counter-model-receipt.py" validate --dir "$TMP/cm-bad"
```

- **Observed failure detection:** `exit=1`, `COUNTER_MODEL_RECEIPTS: invalid` (`reviewer and implementer are the same model` and `reviewer evidence models disagree with receipt identities`).

## Explicit Unexercised and Deferred Lanes

- **Live AGY CLI runtime skill discovery/loading and paid model calls:** Not executed in this offline walkthrough or in Woodpecker CI; live AGY runtime loading from an unrelated repository remains pending bounded runtime evidence, while automated verification covers deterministic Option B file/lock/JSON assertions and registered negative controls.
- **AGY orchestration commands (`/agy:auto`, `/agy:exec`, `/agy:status`, `/agy:help`):** Tracked separately in #2064; this walkthrough covers the Option B setup baseline on `2baad71b`.
- **20,000-token aggregate rules budget and exact 24,000-byte truncation boundary:** Remain unmeasured per ADR 0014.
- **Live MCP server nonce-backed tool invocation:** Static config fidelity is exercised here; live server health probes are covered separately in [`antigravity-mcp-1891.md`](antigravity-mcp-1891.md) and `tests/test_antigravity_mcp.py`.
- **Kyle container dispatch and non-AGY deferred host-update adapters:** Tracked in `cooneycw/kyle` and #1900 (Pi shared updater enrollment) / Gemma adapter follow-ups; parent epic #1876 stays open until all child deliveries merge.
