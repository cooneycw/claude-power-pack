---
description: Check Claude Power Pack installation state
allowed-tools: Bash(ls:*), Bash(test:*), Bash(readlink:*), Bash(uv:*), Bash(python3:*), Bash(PYTHONPATH=*), Bash(claude mcp list:*), Bash(systemctl:*), Bash(grep:*), Bash(docker ps:*), Bash(docker inspect:*)
---

# CPP Installation Status

Check the current installation state of Claude Power Pack components.

## Step 1: Detect CPP Source Location

Find where claude-power-pack is installed:

```bash
# Check common locations
CPP_DIR=""
for dir in ~/Projects/claude-power-pack /opt/claude-power-pack ~/.claude-power-pack; do
  if [ -d "$dir" ] && [ -f "$dir/CLAUDE.md" ]; then
    CPP_DIR="$dir"
    break
  fi
done

if [ -z "$CPP_DIR" ]; then
  echo "ERROR: claude-power-pack not found"
  echo "Expected locations: ~/Projects/claude-power-pack, /opt/claude-power-pack, ~/.claude-power-pack"
fi
```

## Step 1b: Check Checkout Freshness

`~/.claude/scripts` links into this checkout, so a stale checkout leaves every session on superseded helpers (#1282). **`/cpp:status` now fetches** `origin/main` without touching the working tree.

```bash
if [ -n "$CPP_DIR" ]; then
  "$CPP_DIR/scripts/cpp-checkout-freshness.sh" --path "$CPP_DIR"
fi
```

The last line is the verdict. Report it as written:

- `current` - `[x]`
- `behind N` - `[~]`, with the listed commits; suggest `/cpp:update`
- `ahead N` / `diverged (...)` - `[~]`: local commits on the checkout that
  `origin/main` does not have, a different warning from being behind
- `unknown: <reason>` - `[~]` with the reason. **Never render it as current.**
  A read-only checkout (a kyle container's view) reads
  `unknown: fetch failed (checkout not writable)`, because counting against
  whatever `origin/main` the host last fetched would be a stale number

A `Branch:` line naming anything other than `main` is its own warning: a primary
checkout left on a feature branch serves that branch's helpers to every session.

## Step 1c: Read this project's install receipt

```bash
if [ -n "$CPP_DIR" ]; then
  python3 "$CPP_DIR/scripts/cpp-install-receipt.py" status --project-dir "$PWD" --cpp-dir "$CPP_DIR"
else
  echo "CPP_INSTALL_RECEIPT: unverified - CPP checkout unavailable"
fi
```

Report its verdict literally and separately from the live component checks:

- `no receipt`: no installation record for this project; it does not prove
  components are absent. Suggest `/cpp:init` to record them.
- `unreadable or invalid receipt`: an existing record could not be examined;
  do not describe it as absent or installed.
- `receipt says failed`: at least one recorded step is `FAILED`.
- `receipt stale (CPP revision differs)`: the recorded CPP revision differs
  from this checkout. This can appear alongside failed/incomplete outcomes;
  retain both. Suggest `/cpp:init` to re-observe and refresh the record.
- `receipt incomplete` / `receipt complete`: describe recorded outcomes only,
  not present-day connectivity or readiness. Read-only status never rewrites it.

The schema-versioned project record contains only selections, offered step IDs, fixed step and
reference identifiers, outcomes, timestamps and permission counts. User-scope
components are references to shared installations, not copies of settings or
credentials. Keep the receipt verdict in the final status summary even if a
later live probe reports a different result; identify the two observations.

## Step 2: Check Commands capability (Minimal)

Check if commands and skills are symlinked:

```bash
# Check commands symlink
if [ -L ".claude/commands" ]; then
  COMMANDS_TARGET=$(readlink -f .claude/commands)
  echo "[x] Commands symlinked → $COMMANDS_TARGET"
elif [ -d ".claude/commands" ]; then
  echo "[~] Commands directory exists (not symlinked)"
else
  echo "[ ] Commands: not installed"
fi
```

## Step 3: Check Scripts capability (Standard)

Check scripts, hooks, and shell prompt:

```bash
# Check scripts
SCRIPTS_INSTALLED=0
SCRIPTS_TOTAL=0
for script in prompt-context.sh worktree-remove.sh secrets-mask.sh hook-mask-output.sh; do
  SCRIPTS_TOTAL=$((SCRIPTS_TOTAL + 1))
  if [ -f ~/.claude/scripts/$script ] || [ -L ~/.claude/scripts/$script ]; then
    SCRIPTS_INSTALLED=$((SCRIPTS_INSTALLED + 1))
  fi
done
echo "Scripts: $SCRIPTS_INSTALLED/$SCRIPTS_TOTAL installed in ~/.claude/scripts/"

# Check hooks.json
if [ -f ".claude/hooks.json" ]; then
  echo "[!] Leftover .claude/hooks.json from an older install (#1206)."
  echo "    Claude Code does not load this path, so nothing in it runs."
  echo "    /cpp:update Step 4.7 offers to remove it."
else
  echo "[x] No .claude/hooks.json - correct since #1206; CPP registers no hooks here"
fi

# Check shell prompt integration (look for prompt-context.sh in bashrc/zshrc)
if grep -q "prompt-context.sh" ~/.bashrc 2>/dev/null || grep -q "prompt-context.sh" ~/.zshrc 2>/dev/null; then
  echo "[x] Shell prompt: configured"
else
  echo "[ ] Shell prompt: not configured"
fi

# Check the opt-in session-open pending-retro reminder (issue #530)
if [ -f ~/.claude/settings.json ] && command -v jq >/dev/null 2>&1 && \
   [ "$(jq -r '[.hooks.SessionStart[]? | (.hooks // [])[]? | select(.command | test("hook-pending-retro"))] | length' ~/.claude/settings.json 2>/dev/null || echo 0)" -gt 0 ]; then
  echo "[x] Pending-retro reminder: enabled (SessionStart hook in ~/.claude/settings.json)"
else
  echo "[ ] Pending-retro reminder: off (opt-in; enable via /cpp:update Step 7.7)"
fi
```

## Step 3b: Check Permission Profile (Tier 2+)

Check auto-approval settings in `.claude/settings.local.json`:

```bash
# Check permission profile
if [ -f ".claude/settings.local.json" ]; then
  # Try to detect profile type from allow rules
  ALLOW_COUNT=$(grep -c '"allow"' .claude/settings.local.json 2>/dev/null || echo "0")

  if grep -q '"Write"' .claude/settings.local.json 2>/dev/null; then
    if grep -q '"Bash(git:\*)"' .claude/settings.local.json 2>/dev/null; then
      PROFILE="Trusted"
    else
      PROFILE="Custom"
    fi
  elif grep -q '"Bash(git status:\*)"' .claude/settings.local.json 2>/dev/null; then
    PROFILE="Standard"
  elif grep -q '"Read"' .claude/settings.local.json 2>/dev/null; then
    if grep -q '"Bash(' .claude/settings.local.json 2>/dev/null; then
      PROFILE="Custom"
    else
      PROFILE="Cautious"
    fi
  else
    PROFILE="Custom"
  fi

  echo "[x] Permission profile: $PROFILE (.claude/settings.local.json)"

  # Count rules
  ALLOW_RULES=$(grep -oE '"[^"]+"\s*,' .claude/settings.local.json 2>/dev/null | wc -l || echo "0")
  DENY_RULES=$(grep -A100 '"deny"' .claude/settings.local.json 2>/dev/null | grep -c '"' || echo "0")
  echo "    Auto-approve rules: ~$ALLOW_RULES"
else
  echo "[ ] Permission profile: not configured"
  echo "    Run /cpp:init to set up auto-approvals"
fi
```

## Step 3c: Check Workstation Tuning (bash-prep)

Check if Linux kernel and swap parameters are optimally configured:

```bash
# Only check on Linux
if [ "$(uname)" = "Linux" ]; then
  echo ""
  echo "Workstation Tuning (bash-prep):"

  TUNING_ISSUES=0

  # Swap
  SWAP_MB=$(awk '/SwapTotal/ { printf "%d", $2 / 1024 }' /proc/meminfo)
  if (( SWAP_MB >= 2048 )); then
    echo "  [x] Swap: ${SWAP_MB} MB"
  else
    echo "  [ ] Swap: ${SWAP_MB} MB (recommended: 2048+ MB)"
    TUNING_ISSUES=$((TUNING_ISSUES + 1))
  fi

  # Swappiness
  VAL=$(sysctl -n vm.swappiness 2>/dev/null || echo "unknown")
  if [ "$VAL" = "10" ]; then
    echo "  [x] vm.swappiness = $VAL"
  else
    echo "  [ ] vm.swappiness = $VAL (recommended: 10)"
    TUNING_ISSUES=$((TUNING_ISSUES + 1))
  fi

  # VFS cache pressure
  VAL=$(sysctl -n vm.vfs_cache_pressure 2>/dev/null || echo "unknown")
  if [ "$VAL" = "50" ]; then
    echo "  [x] vm.vfs_cache_pressure = $VAL"
  else
    echo "  [ ] vm.vfs_cache_pressure = $VAL (recommended: 50)"
    TUNING_ISSUES=$((TUNING_ISSUES + 1))
  fi

  # Inotify watches
  VAL=$(sysctl -n fs.inotify.max_user_watches 2>/dev/null || echo "0")
  if (( VAL >= 524288 )); then
    echo "  [x] fs.inotify.max_user_watches = $VAL"
  else
    echo "  [ ] fs.inotify.max_user_watches = $VAL (recommended: 524288)"
    TUNING_ISSUES=$((TUNING_ISSUES + 1))
  fi

  # Inotify instances
  VAL=$(sysctl -n fs.inotify.max_user_instances 2>/dev/null || echo "0")
  if (( VAL >= 512 )); then
    echo "  [x] fs.inotify.max_user_instances = $VAL"
  else
    echo "  [ ] fs.inotify.max_user_instances = $VAL (recommended: 512)"
    TUNING_ISSUES=$((TUNING_ISSUES + 1))
  fi

  if (( TUNING_ISSUES > 0 )); then
    echo "  Status: $TUNING_ISSUES issue(s) - run: bash ~/.claude/scripts/bash-prep.sh"
  else
    echo "  Status: Optimal"
  fi
fi
```

## Step 4: Check MCP capability (Full)

Check MCP servers and dependencies:

```bash
# Check uv
if command -v uv &>/dev/null; then
  UV_VERSION=$(uv --version 2>/dev/null || echo "unknown")
  echo "[x] uv: $UV_VERSION"
else
  echo "[ ] uv: not installed"
fi

# External MCP wiring only (#1256).
echo ""
echo "MCP Server Projects:"
echo "  [-] none bundled (second-opinion is external, user scope; playwright and tavily via npx/stdio)"

# Check MCP servers registered
echo ""
echo "MCP Servers (Claude Code):"
MCP_LIST=$(claude mcp list 2>/dev/null || echo "")
for server in second-opinion playwright tavily; do
  if echo "$MCP_LIST" | grep -q "$server"; then
    echo "  [x] $server: registered"
  else
    echo "  [ ] $server: not registered"
  fi
done
if echo "$MCP_LIST" | grep -q "playwright-persistent"; then
  echo "  [!] playwright-persistent: legacy registration (retired #423) - run /cpp:update to tear down"
fi

# Check Codex MCP registrations
echo ""
echo "MCP Servers (Codex):"
if command -v codex &>/dev/null; then
  CODEX_LIST=$(codex mcp list 2>/dev/null || echo "")
  for server in second-opinion playwright tavily; do
    if echo "$CODEX_LIST" | grep -q "$server"; then
      echo "  [x] $server: registered"
    else
      echo "  [ ] $server: not registered"
    fi
  done
else
  echo "  [ ] Codex CLI: not installed"
fi

# Capability readiness (#1290): registered does not prove reachable/usable.
echo ""
echo "Capability Readiness:"
if [ -n "$CPP_DIR" ]; then
  python3 "$CPP_DIR/scripts/capability-readiness.py" --project-dir "$PWD"
else
  echo "  [~] not examined - no CPP checkout found"
fi
echo "  [-] tavily: upstream tavily-mcp over npx/stdio (not probed)"

# Check legacy systemd services
echo ""
echo "Legacy Systemd:"
KNOWN_LEGACY_SYSTEMD_UNITS=$(cat <<'EOF'
mcp-second-opinion
second-opinion
mcp-playwright
mcp-playwright-persistent
playwright-persistent
mcp-evaluate
evaluate
mcp-coordination
coordination
EOF
)
DISCOVERED_LEGACY_SYSTEMD_UNITS="$(
  {
    printf '%s\n' "$KNOWN_LEGACY_SYSTEMD_UNITS"
    find "$HOME/.config/systemd/user" /etc/systemd/system -maxdepth 1 -type f \
      \( -name 'mcp-*.service' -o -name 'nano-*.service' -o -name '*coordination*.service' \) \
      -printf '%f\n' 2>/dev/null || true
    systemctl --user list-units --type=service --all --no-legend --no-pager 2>/dev/null | awk '{print $1}' || true
    systemctl list-units --type=service --all --no-legend --no-pager 2>/dev/null | awk '{print $1}' || true
  } | sed 's/\.service$//' | grep -E '^(mcp-|nano-|.*coordination|second-opinion|playwright-persistent|evaluate|coordination)$' | sort -u
)"
LEGACY_SYSTEMD_FOUND=0
for unit in $DISCOVERED_LEGACY_SYSTEMD_UNITS; do
  USER_PATH="$HOME/.config/systemd/user/${unit}.service"
  SYSTEM_PATH="/etc/systemd/system/${unit}.service"

  USER_ACTIVE=$(systemctl --user is-active "$unit" 2>/dev/null || true)
  USER_ENABLED=$(systemctl --user is-enabled "$unit" 2>/dev/null || true)
  if [ -f "$USER_PATH" ] || [ "$USER_ACTIVE" = "active" ] || [ "$USER_ENABLED" = "enabled" ]; then
    LEGACY_SYSTEMD_FOUND=1
    if [ "$USER_ACTIVE" = "active" ]; then
      echo "  [!] user:$unit active, enabled=${USER_ENABLED:-unknown} - run /cpp:update to remove the legacy unit"
    else
      echo "  [~] user:$unit active=${USER_ACTIVE:-inactive}, enabled=${USER_ENABLED:-unknown} - run /cpp:update to remove legacy unit"
    fi
  fi

  SYSTEM_ACTIVE=$(systemctl is-active "$unit" 2>/dev/null || true)
  SYSTEM_ENABLED=$(systemctl is-enabled "$unit" 2>/dev/null || true)
  if [ -f "$SYSTEM_PATH" ] || [ "$SYSTEM_ACTIVE" = "active" ] || [ "$SYSTEM_ENABLED" = "enabled" ]; then
    LEGACY_SYSTEMD_FOUND=1
    if [ "$SYSTEM_ACTIVE" = "active" ]; then
      echo "  [!] system:$unit active, enabled=${SYSTEM_ENABLED:-unknown} - run /cpp:update to remove the legacy unit"
    else
      echo "  [~] system:$unit active=${SYSTEM_ACTIVE:-inactive}, enabled=${SYSTEM_ENABLED:-unknown} - run /cpp:update to remove legacy unit"
    fi
  fi
done
if [ "$LEGACY_SYSTEMD_FOUND" -eq 0 ]; then
  echo "  none (ok)"
fi

# Check orphaned Docker MCP servers against .claude/deprecated-mcps.yaml (#405).
echo ""
echo "Orphaned Docker MCP (teardown available via /cpp:update):"
if command -v docker &>/dev/null && [ -f "$CPP_DIR/scripts/mcp-drift.py" ]; then
  # Capture exit code (exit 3 = unreadable docker inventory, not clean; #673).
  ORPHAN_MCPS="$(python3 "$CPP_DIR/scripts/mcp-drift.py" --list-orphans 2>/dev/null)"
  ORPHAN_RC=$?
  if [ "$ORPHAN_RC" -eq 3 ]; then
    echo "  NOT ASSESSED - docker unreadable (not clean); run: python3 $CPP_DIR/scripts/mcp-drift.py --check"
  elif [ -n "$ORPHAN_MCPS" ]; then
    while IFS= read -r m; do
      [ -n "$m" ] && echo "  [!] $m: removed from docker-compose.yml - run /cpp:update to tear down"
    done <<< "$ORPHAN_MCPS"
  else
    echo "  none (ok)"
  fi
else
  echo "  skipped (docker or mcp-drift.py unavailable)"
fi

echo ""
echo "Antigravity MCP (~/.gemini/config/mcp_config.json):"
if [ -f "$CPP_DIR/scripts/mcp-drift.py" ]; then
  python3 "$CPP_DIR/scripts/mcp-drift.py" --antigravity >/dev/null 2>&1
  AGY_MCP_RC=$?
  case "$AGY_MCP_RC" in
    0) echo "  [x] current (static config only; live server not probed)" ;;
    5) echo "  [-] not-applicable" ;;
    4) echo "  [!] UNKNOWN - unreadable (not clean); run: python3 $CPP_DIR/scripts/mcp-drift.py --antigravity" ;;
    *) echo "  [!] drift ($AGY_MCP_RC) - run: python3 $CPP_DIR/scripts/mcp-drift.py --antigravity" ;;
  esac
else
  echo "  skipped (mcp-drift.py unavailable)"
fi
```

**Capability Readiness table (#1290).** Report each row's state as written (flow, second-opinion, browser-qa):

- `ready` - `[x]` only for TESTED; name `unexamined` layers (second-opinion never sends a review request)
- `disabled` - `[-]`: optional, not installed/registered
- `unexamined` - `[~]`: installed, unprobed. **Never render as ready.**
- `stale-or-unknown` / `conflicting` / `unreachable` - `[!]` with `next:`. Never run `claude mcp remove` without user consent

Last line: `CAPABILITY_READINESS: ready|degraded|unknown` (`--json` emits rows). Probes call no model, install nothing, and report npx/uvx servers `unexamined`.

## Step 5: Check Project CI/CD observations capability (CI/CD)

These read-only project configuration observations are separate from the host-only
`cicd` installation capability. They do not prove that host CI was selected or
recorded; use the install receipt for that verdict. Inspect the project build
system, health checks, pipeline and container configuration:

```bash
echo ""
echo "Project CI/CD observations:"

# Check cicd.yml
if [ -f ".claude/cicd.yml" ]; then
  echo "  [x] cicd.yml: configured"
else
  echo "  [ ] cicd.yml: not found"
fi

# Check framework detection
if [ -n "$CPP_DIR" ] && [ -f "$CPP_DIR/lib/cicd/__init__.py" ]; then
  FRAMEWORK=$(PYTHONPATH="$CPP_DIR:$PYTHONPATH" uv run --project "$CPP_DIR" python -m lib.cicd detect --json 2>/dev/null | python3 -c "import sys,json; d=json.load(sys.stdin); print(f\"{d.get('framework','unknown')} ({d.get('package_manager','unknown')})\")" 2>/dev/null || echo "detection unavailable")
  echo "  [x] Framework detected: $FRAMEWORK"
else
  echo "  [ ] Framework detection: lib/cicd not available"
fi

# Check Makefile
if [ -f "Makefile" ]; then
  TARGET_COUNT=$(grep -cE '^[a-zA-Z_-]+:' Makefile 2>/dev/null || echo "0")
  echo "  [x] Makefile: $TARGET_COUNT targets"
else
  echo "  [ ] Makefile: not found"
fi

# Check CI workflow
if [ -f ".github/workflows/ci.yml" ] || [ -f ".github/workflows/ci.yaml" ]; then
  echo "  [x] CI pipeline: .github/workflows/ci.yml"
elif ls .github/workflows/*.yml 2>/dev/null | head -1 > /dev/null 2>&1; then
  WF_COUNT=$(ls .github/workflows/*.yml 2>/dev/null | wc -l)
  echo "  [~] CI pipeline: $WF_COUNT workflow(s) found (no ci.yml)"
else
  echo "  [ ] CI pipeline: no workflows found"
fi

# Check Dockerfile
if [ -f "Dockerfile" ]; then
  echo "  [x] Dockerfile: present"
else
  echo "  [ ] Dockerfile: not found"
fi

# Check docker-compose
if [ -f "docker-compose.yml" ] || [ -f "docker-compose.yaml" ]; then
  echo "  [x] docker-compose: present"
else
  echo "  [ ] docker-compose: not found"
fi
```

## Step 6: Check Codex capability (Codex Orchestration)

Check Codex CLI installation, configuration, and MCP registrations:

```bash
echo ""
echo "Codex:"

# Check Codex CLI
if command -v codex &>/dev/null; then
  CODEX_VERSION=$(codex --version 2>/dev/null || echo "unknown")
  echo "  [x] Codex CLI: $CODEX_VERSION"
else
  echo "  [ ] Codex CLI: not installed"
fi

# Check codex doctor
if command -v codex &>/dev/null; then
  DOCTOR_OUTPUT=$(codex doctor 2>&1 || true)
  if echo "$DOCTOR_OUTPUT" | grep -qi "error\|fail\|missing"; then
    echo "  [!] codex doctor: issues detected"
  else
    echo "  [x] codex doctor: passed"
  fi
fi

# Check OpenAI API key
CODEX_CONFIG="$HOME/.codex/config.toml"
if [ -n "$OPENAI_API_KEY" ]; then
  echo "  [x] OpenAI API key: set in environment"
elif [ -f "$CODEX_CONFIG" ]; then
  echo "  [x] OpenAI API key: configured in $CODEX_CONFIG"
else
  echo "  [ ] OpenAI API key: not configured"
fi

# Codex's global instructions vs Claude's (#1441; read-only, relay NOTE, never call unknown/not-applicable in sync).
if [ -f "$CPP_DIR/scripts/codex-global-agents.py" ]; then
  GLOBAL_AGENTS_OUT=$(python3 "$CPP_DIR/scripts/codex-global-agents.py" --check 2>&1)
  GLOBAL_AGENTS_VERDICT=$(printf '%s\n' "$GLOBAL_AGENTS_OUT" | sed -n 's/^CODEX_GLOBAL_AGENTS: //p')
  case "$GLOBAL_AGENTS_VERDICT" in
    current) echo "  [x] ~/.codex/AGENTS.md: current copy of ~/.claude/CLAUDE.md (file freshness, not proof Codex loads it)" ;;
    not-applicable) echo "  [-] Codex global instructions: no ~/.codex on this host" ;;
    "") echo "  [?] Codex global instructions: check produced no verdict" ;;
    *) echo "  [!] Codex global instructions: ${GLOBAL_AGENTS_VERDICT}"
       printf '%s\n' "$GLOBAL_AGENTS_OUT" | grep -E '^NOTE:' | sed 's/^/      /' ;;
  esac
  # Always relay workspace AGENTS.md files.
  printf '%s\n' "$GLOBAL_AGENTS_OUT" | grep -E '^WORKSPACE_AGENTS_MD:' | sed 's/^/      /' || true
else
  echo "  [?] Codex global instructions: codex-global-agents.py not in this checkout"
fi

# Check Codex MCP registrations
if command -v codex &>/dev/null; then
  CODEX_MCP=$(codex mcp list 2>/dev/null || echo "")
  for server in second-opinion playwright tavily; do
    if echo "$CODEX_MCP" | grep -q "$server"; then
      echo "  [x] Codex MCP: $server registered"
    else
      echo "  [ ] Codex MCP: $server not registered"
    fi
  done
fi

# Check Codex commands available
if [ -d ".claude/commands/codex" ] || [ -L ".claude/commands" ]; then
  CODEX_CMDS=0
  for cmd in auto exec status help; do
    if [ -f ".claude/commands/codex/${cmd}.md" ]; then
      CODEX_CMDS=$((CODEX_CMDS + 1))
    fi
  done
  echo "  [x] Codex commands: $CODEX_CMDS/4 available"
else
  echo "  [ ] Codex commands: not installed"
fi
```

## Step 7: Check Qwen capability (Local Qwen Orchestration)

Qwen is independently selectable. If the receipt selects it, report absent
requirements as missing selected components; otherwise label absence optional
(or selection unknown if the receipt is unreadable). It needs the Qwen Code CLI as a harness
(no cloud API key) plus a reachable Ollama server holding the Qwen model.

```bash
echo ""
echo "Qwen (independently selectable):"

QWEN_ENDPOINT="${QWEN_OLLAMA_URL:-http://127.0.0.1:11434}"
QWEN_MODEL="${QWEN_MODEL:-qwen4-code:latest}"

# Harness
if command -v qwen &>/dev/null && qwen --help 2>&1 | grep -q -- "--output-format"; then
  echo "  [x] Qwen Code CLI harness with headless stream-json support"
else
  echo "  [ ] Qwen Code CLI harness: missing or outdated (npm install -g @qwen-code/qwen-code)"
fi

# Server
if curl -sf --max-time 5 "$QWEN_ENDPOINT/api/version" > /dev/null 2>&1; then
  echo "  [x] Ollama server reachable at configured QWEN_OLLAMA_URL (value withheld)"
  # Model (#1263, #2045)
  if TAGS=$(curl -sf --max-time 5 "$QWEN_ENDPOINT/api/tags" 2>/dev/null) \
     && OUT=$(printf %s "$TAGS" | python3 -c 'import json,sys;d=json.load(sys.stdin);ms=d.get("models") if isinstance(d,dict) else None;ns=[m["name"] for m in ms] if isinstance(ms,list) and all(isinstance(m,dict) and isinstance(m.get("name"),str) and m["name"] for m in ms) else sys.exit(1);t=sys.argv[1];q=[n for n in ns if "qwen" in n.lower()];print("PRESENT" if t in ns else "MISSING "+(", ".join(q or ns) or "(none)"))' "$QWEN_MODEL" 2>/dev/null); then
    if [ "$OUT" = PRESENT ]; then
      echo "  [x] Model present: $QWEN_MODEL"
    else
      echo "  [ ] Model '$QWEN_MODEL' missing; served: ${OUT#MISSING } (set QWEN_MODEL=<one of these>; see /qwen:help)"
    fi
  else
    echo "  [?] Model '$QWEN_MODEL' unknown (the model list could not be read from configured QWEN_OLLAMA_URL (value withheld))"
  fi
else
  echo "  [ ] Ollama server not reachable at configured QWEN_OLLAMA_URL (value withheld)"
  echo "      (serving: start Ollama; consumer: set QWEN_OLLAMA_URL)"
  echo "  [?] Model '$QWEN_MODEL' unknown (endpoint unreachable - not checked)"
fi

# Commands
QWEN_CMDS=0
for cmd in auto exec status help; do
  [ -f ".claude/commands/qwen/${cmd}.md" ] && QWEN_CMDS=$((QWEN_CMDS + 1))
done
echo "  [x] Qwen commands: $QWEN_CMDS/4 available"

# Retired Codex-harness env var (issue #745)
if [ -n "$QWEN_CODEX_PROFILE" ]; then
  echo "  [~] QWEN_CODEX_PROFILE set but no longer used (Codex harness retired,"
  echo "      issue #745) - remote machines need only QWEN_OLLAMA_URL. Unset it."
fi
```

## Step 8: Check Gemma capability (Local Gemma Orchestration)

Gemma is independently selectable. If the receipt selects it, report absent
requirements as missing selected components; otherwise label absence optional
(or selection unknown if the receipt is unreadable). It needs the OpenCode CLI as a harness
(no cloud API key), a reachable Ollama server holding the Gemma model, and the
`gemma-implementer` agent profile that carries the mechanical fence.

```bash
echo ""
echo "Gemma (independently selectable):"

GEMMA_ENDPOINT="${GEMMA_OLLAMA_URL:-http://127.0.0.1:11434}"
GEMMA_MODEL="${GEMMA_MODEL:-gemma4-code:latest}"

# Harness
if command -v opencode &>/dev/null; then
  echo "  [x] OpenCode harness: $(opencode --version 2>/dev/null)"
else
  echo "  [ ] OpenCode harness: not installed (npm install -g opencode-ai)"
fi

# Server
if curl -sf --max-time 5 "$GEMMA_ENDPOINT/api/version" > /dev/null 2>&1; then
  echo "  [x] Ollama server reachable at $GEMMA_ENDPOINT"
  # Model
  if curl -sf --max-time 5 "$GEMMA_ENDPOINT/api/tags" 2>/dev/null | grep -qF "\"$GEMMA_MODEL\""; then
    echo "  [x] Model present: $GEMMA_MODEL"
  else
    echo "  [ ] Model '$GEMMA_MODEL' not on server"
  fi
else
  echo "  [ ] Ollama server not reachable at $GEMMA_ENDPOINT"
  echo "      (serving machine: start Ollama; consumer machine: set GEMMA_OLLAMA_URL)"
  echo "      A shared-GPU host may simply have the card claimed by another VM."
fi

# Provider + mechanical fence. The agent profile is not cosmetic: without it
# /gemma:auto runs on the textual fence alone, which is a silent downgrade.
if grep -q '"gemma-ollama"' ~/.config/opencode/opencode.json 2>/dev/null; then
  echo "  [x] Provider 'gemma-ollama' configured (native /api/chat)"
else
  echo "  [ ] Provider 'gemma-ollama' not in ~/.config/opencode/opencode.json"
fi
if grep -q '"gemma-implementer"' ~/.config/opencode/opencode.json 2>/dev/null; then
  echo "  [x] Agent profile 'gemma-implementer' configured (mechanical fence)"
else
  echo "  [ ] Agent 'gemma-implementer' missing - install templates/opencode-gemma.json"
fi

# Commands
GEMMA_CMDS=0
for cmd in auto exec status help; do
  [ -f ".claude/commands/gemma/${cmd}.md" ] && GEMMA_CMDS=$((GEMMA_CMDS + 1))
done
echo "  [x] Gemma commands: $GEMMA_CMDS/4 available"
```

For the full readiness smoke test, run `/gemma:status`.

## Step 8b: Check Managed Install Drift and Antigravity Option B

```bash
AGY_SELECTED=auto
if [ -f ".claude/cpp-install.json" ] && python3 -c 'import json,sys;d=json.load(open(sys.argv[1],encoding="utf-8"));L=lambda o,k:o.get(k) if isinstance(o,dict) and isinstance(o.get(k),list) and all(isinstance(x,str) for x in o.get(k)) else [];s=d.get("selected") if isinstance(d,dict) else None;c=d.get("capabilities") if isinstance(d,dict) else None;v={x for a in (L(s,"capabilities"),L(s,"requested"),L(c,"resolved"),L(c,"requested")) for x in a};sys.exit(0 if "antigravity" in v else 1)' ".claude/cpp-install.json" 2>/dev/null; then
  AGY_SELECTED=yes
fi
if [ -n "$CPP_DIR" ] && [ -x "$CPP_DIR/scripts/install-drift.sh" ]; then
  AGY_ARGS=()
  [ -z "${CPP_INSTALL_DRIFT_AGY_SELECTED:-}" ] && [ "$AGY_SELECTED" = yes ] && AGY_ARGS=(--agy-selected yes)
  "$CPP_DIR/scripts/install-drift.sh" "${AGY_ARGS[@]}"
fi
if [ -n "$CPP_DIR" ] && [ -f "$CPP_DIR/scripts/antigravity-global-rules.py" ]; then
  AGY_RULES_OUT=$(python3 -B "$CPP_DIR/scripts/antigravity-global-rules.py" --check --selected "$AGY_SELECTED" --quiet 2>&1)
  AGY_RULES_RC=$?
  AGY_RULES_VERDICT=$(printf '%s\n' "$AGY_RULES_OUT" | sed -n 's/^ANTIGRAVITY_GLOBAL_RULES: //p')
  case "$AGY_RULES_RC:$AGY_RULES_VERDICT" in
    0:current) echo "  [x] ~/.gemini/config/GEMINI.md: current" ;;
    5:not-applicable) echo "  [-] Antigravity global rules: not-applicable" ;;
    4:*) echo "  [!] Antigravity global rules: UNKNOWN (${AGY_RULES_VERDICT:-unreadable})" ;;
    *) echo "  [!] Antigravity global rules: ${AGY_RULES_VERDICT:-drift} (exit $AGY_RULES_RC)" ;;
  esac
fi
if [ -n "$CPP_DIR" ] && [ -d "$CPP_DIR/.claude/commands/agy" ]; then
  AGY_TOTAL=0; AGY_FOUND=0; AGY_USER=0; AGY_PROJ=0
  for src in "$CPP_DIR/.claude/commands/agy"/*.md; do
    [ -f "$src" ] || continue
    cmd=$(basename "$src"); AGY_TOTAL=$((AGY_TOTAL + 1))
    u=0; p=0
    [ -f "$HOME/.claude/commands/agy/$cmd" ] && u=1 && AGY_USER=$((AGY_USER + 1))
    [ -f ".claude/commands/agy/$cmd" ] && p=1 && AGY_PROJ=$((AGY_PROJ + 1))
    [ "$u" -eq 1 ] || [ "$p" -eq 1 ] && AGY_FOUND=$((AGY_FOUND + 1))
  done
  if [ "$AGY_TOTAL" -eq 0 ]; then
    echo "  [?] Antigravity commands: unknown (no shipped commands in $CPP_DIR/.claude/commands/agy)"
  elif [ "$AGY_FOUND" -eq "$AGY_TOTAL" ]; then
    echo "  [x] Antigravity commands: $AGY_FOUND/$AGY_TOTAL available (user=$AGY_USER, project=$AGY_PROJ)"
  elif [ "$AGY_FOUND" -gt 0 ]; then
    echo "  [~] Antigravity commands: $AGY_FOUND/$AGY_TOTAL available (user=$AGY_USER, project=$AGY_PROJ)"
  else
    echo "  [ ] Antigravity commands: 0/$AGY_TOTAL installed (user=0, project=0)"
  fi
else
  echo "  [?] Antigravity commands: unknown (CPP checkout unavailable)"
fi
```

Report `antigravity skills` and `ANTIGRAVITY_GLOBAL_RULES` verdicts verbatim (`current`, `DRIFT`/`absent`/`stale`, `UNKNOWN`, or `not-applicable`; never collapse `UNKNOWN` into clean, #1890/#1892).

## Step 9: Summary

Based on the checks above, report:

1. **Selected capabilities and preset** - Read the install receipt; keep requested/resolved capabilities and optional preset distinct from observed outcomes. Without a readable receipt, report selection unknown rather than infer a cumulative tier
2. **MCP wiring** - second-opinion is external (cooneycw/mcp-second-opinion), registered at user scope; there is no CPP-managed container runtime
3. **Missing selected components** - What the selected installation still requires; show unrelated project observations separately, and do not treat an unselected capability as an installation failure
4. **Recommendation** - Suggest running `/cpp:init` if incomplete, or `/cpp:update` if legacy systemd units remain

Example output format:

```
=================================
CPP Installation Status
=================================
Checkout: ~/Projects/claude-power-pack (branch main)
  [~] Freshness: behind 3 (run /cpp:update)
Commands: [x] symlinked (Complete)
Scripts: [x] 5/5 installed, profile Standard; [ ] Shell prompt (Partial)
MCP: [x] uv, second-opinion (external user scope), playwright, tavily; Legacy Systemd: none
Project CI/CD observations: [x] cicd.yml, python (uv), Makefile; [ ] CI pipeline, Dockerfile
Codex: [x] CLI, doctor, auth, MCP, 4/4 commands (Complete)
Qwen: [x] harness, Ollama, model, 4/4 commands (Complete)
Gemma: [x] harness, Ollama, model, provider/fence, 4/4 commands (Complete)
Antigravity: [x] skills, GEMINI.md, MCP, {FOUND}/{TOTAL} commands (or [-] not-applicable when unadopted)
---------------------------------
Install receipt: {literal receipt verdict(s) from Step 1c}
Selected capabilities: {requested/resolved capabilities from the receipt, or unknown}
Preset: {recorded preset, custom, or unknown}
Missing: {missing selected components}
Run /cpp:init to complete setup
=================================
```

## Notes

- `[x]` Installed, `[~]` Partial/attention, `[ ]` Missing, `[-]` Not applicable. Symlinks preferred.
