# Bounded Live Walkthrough: Antigravity Option B Setup and Verification (#1894)

- **Date:** 2026-12-14
- **Base commit exercised:** `2baad71b2765b96263de38e2c323a1b63b1db322` (`#1893` receipted on top of `origin/main` `fec049c4`)
- **Environment:** Disposable `$HOME`, disposable `TMPDIR`, clean cloned CPP checkout snapshot, and an unrelated empty git repository (`unrelated-repo/`). Zero writes to the operator's real `$HOME`, zero network calls, and zero live paid-model invocations.
- **Reference guide:** [`docs/ANTIGRAVITY_SETUP.md`](../ANTIGRAVITY_SETUP.md)

## Executed Walkthrough Steps and Observed Outputs

### 1. Fresh Option B install (`--select antigravity --only-selected`)

```bash
python3 -B "$CPP_SRC/scripts/cpp-host-update.py" refresh \
  --source-root "$CPP_SRC" --home "$TMP_HOME" --revision "$SNAP_REV" \
  --select antigravity --only-selected --json
```

- **Preconditions:** `$TMP_HOME/.claude/CLAUDE.md` present (40 bytes), `$TMP_HOME/.gemini/config/GEMINI.local.md` present (`Prefer focused checks.`), no pre-existing `mcp_config.json`.
- **Observed:** `exit=0`, `action=refreshed`, `after.state=current`, `expected_packages=31`, `examined_members=45/45`.

### 2. Load published topic skills from an unrelated repository

From `cwd=$TMP/unrelated-repo` (unrelated git repository with no CPP checkout in working directory):

- Verified `$TMP_HOME/.gemini/config/skills/boot/SKILL.md` and `$TMP_HOME/.gemini/config/skills/best-practices/SKILL.md` exist as regular files.
- Verified zero symlinks anywhere under `$TMP_HOME/.gemini/config/skills/` (`symlinks=0`).
- Verified multi-file topic skills bundle their external guides self-contained under `references/` (12 topic packages including `cicd-verification`, `code-quality`, `idd-workflow`, `spec-driven-dev`).

### 3. Foreign skill preservation across stale managed refresh

1. Planted foreign skill `$TMP_HOME/.gemini/config/skills/my-foreign-skill/SKILL.md` (SHA-256 prefix `1e35681fc2f0`).
2. Deleted managed `$TMP_HOME/.gemini/config/skills/boot/SKILL.md` to create a real drift input.
3. Ran read-only host check from `unrelated-repo`:

```bash
python3 -B "$CPP_SRC/scripts/antigravity-skill-sync.py" --host-check \
  --source-root "$CPP_SRC" --revision "$SNAP_REV" --home "$TMP_HOME" --selected yes --json
```

- **Observed failure detection:** `exit=1`, `after.state=absent`, `conflicts=1`.
4. Refreshed via the shared updater:

```bash
python3 -B "$CPP_SRC/scripts/cpp-host-update.py" refresh \
  --source-root "$CPP_SRC" --home "$TMP_HOME" --revision "$SNAP_REV" \
  --select antigravity --only-selected --json
```

- **Observed recovery:** `exit=0`, `action=refreshed`, `after.state=current`, `boot/SKILL.md` restored (`True`), foreign skill SHA-256 identical (`1e35681fc2f0`, `foreign_preserved=True`).

### 4. Global rules positive check and oversize failure input

```bash
python3 -B "$CPP_SRC/scripts/antigravity-global-rules.py" --check \
  --home "$TMP_HOME" --selected yes --json
```

- **Observed positive:** `exit=0`, `verdict=current`, `target_bytes=648/23800`, host-local `GEMINI.local.md` content merged under `## Antigravity-only additions`.
- **Demonstrated failure input (oversize >23,800 bytes):** Seeded a 24,501-byte `CLAUDE.md` in an isolated `$TMP/home-oversize` and ran `scripts/antigravity-global-rules.py --write --home "$TMP/home-oversize" --selected yes --json`.
- **Observed refusal:** `exit=3`, `verdict=refused-oversize`, `expected_bytes=24992` (hard ceiling 23,800 bytes; zero silent truncation).

### 5. Global MCP key-scoped merge and unsupported-transport failure input

Pre-seeded `$TMP_HOME/.gemini/config/mcp_config.json` with a foreign `foreign-tool` server, then ran:

```bash
python3 -B "$CPP_SRC/scripts/mcp-drift.py" --antigravity --agy-merge --agy-home "$TMP_HOME" --json
python3 -B "$CPP_SRC/scripts/mcp-drift.py" --antigravity --agy-home "$TMP_HOME" --json
```

- **Observed positive:** `merge_rc=0`, `check_rc=0`, resulting `mcpServers=['foreign-tool', 'playwright', 'second-opinion']`, foreign server preserved untouched.
- **Demonstrated failure input (legacy `/sse` transport):** Seeded `{"mcpServers": {"second-opinion": {"url": "http://127.0.0.1:8080/sse"}}}` in `$TMP/home-sse` and ran `scripts/mcp-drift.py --antigravity --agy-home "$TMP/home-sse" --agy-select --json`.
- **Observed refusal:** `exit=1`, `verdict=unsupported-transport`.

### 6. Receipt-backed install and counter-model flow

1. **Install receipt (`plan -> write -> status`):**

```bash
python3 "$CPP_SRC/scripts/cpp-install-receipt.py" plan --capabilities '["antigravity"]'
python3 "$CPP_SRC/scripts/cpp-install-receipt.py" write --project-dir "$UNRELATED" \
  --revision "$SNAP_REV" --capabilities '["antigravity"]' --profile not-selected \
  --offered-steps '["commands","stash-guard","agy-skills","agy-global-rules"]'
python3 "$CPP_SRC/scripts/cpp-install-receipt.py" status --project-dir "$UNRELATED" --revision "$SNAP_REV"
```

- **Observed positive:** `write_rc=0`, `status_rc=0`, `CPP_INSTALL_RECEIPT: receipt complete`.
- **Demonstrated failure input (incomplete AGY setup):** Omitting `agy-global-rules` from observed steps produced `status_rc=1`, `CPP_INSTALL_RECEIPT: receipt incomplete`.

2. **Counter-model schema-5 AGY+Codex receipt validation:**

```bash
python3 "$CPP_SRC/scripts/counter-model-receipt.py" validate --dir "$TMP/cm-ok"
```

- **Observed positive (committed receipt `docs/measurements/counter-model/2026-12-14T173235Z-issue-1893.json`):** `exit=0`, `COUNTER_MODEL_EXAMINED: 1`, `COUNTER_MODEL_RECEIPTS: ok`.
- **Demonstrated failure input (same-model reviewer/implementer overlap):** Setting `reviewer = implementer` in a temp copy produced `exit=1`, `COUNTER_MODEL_RECEIPTS: invalid` (`reviewer and implementer are the same model` and `reviewer evidence models disagree with receipt identities`).

## Explicit Unexercised and Deferred Lanes

- **Live AGY CLI execution / paid model calls:** Not executed in this offline walkthrough or in Woodpecker CI; automated verification relies on deterministic Option B file/lock/JSON assertions and registered negative controls.
- **AGY orchestration commands (`/agy:auto`, `/agy:exec`, `/agy:status`, `/agy:help`):** Tracked separately in #2064; this walkthrough covers the Option B setup baseline on `2baad71b`.
- **20,000-token aggregate rules budget:** Remains unmeasured per ADR 0014.
- **Live MCP server nonce-backed tool invocation:** Static config fidelity is exercised here; live server health probes are covered separately in [`antigravity-mcp-1891.md`](antigravity-mcp-1891.md) and `tests/test_antigravity_mcp.py`.
- **Kyle container dispatch & non-AGY deferred host-update adapters:** Tracked in `cooneycw/kyle` and #1900 (Pi shared updater enrollment) / Gemma adapter follow-ups; parent epic #1876 stays open until all child deliveries merge.
