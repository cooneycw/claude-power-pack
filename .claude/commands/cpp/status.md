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

Last line is the verdict: `current` (`[x]`), `behind N` (`[~]`, suggest `/cpp:update`), `ahead N`/`diverged` (`[~]`), or `unknown: <reason>` (`[~]`, never render as current). A non-`main` `Branch:` is a separate warning.

## Step 1c: Read this project's install receipt

```bash
# CPP_STATUS_RECEIPT_BEGIN
if [ -n "$CPP_DIR" ]; then
  python3 "$CPP_DIR/scripts/cpp-install-receipt.py" status --project-dir "$PWD" --cpp-dir "$CPP_DIR"
  CPP_RECEIPT_RC=$?
  # The harness lines are informational; the block keeps the status verdict's exit code.
  python3 "$CPP_DIR/scripts/cpp-install-receipt.py" harness --project-dir "$PWD"
  (exit "$CPP_RECEIPT_RC")
else
  echo "CPP_INSTALL_RECEIPT: unverified - CPP checkout unavailable"
fi
# CPP_STATUS_RECEIPT_END
```

Each `CPP_INSTALL_HARNESS: <cap> <state> managed=...` line gives that harness's recorded state - `unselected`, `absent` (probe-confirmed, a supported install), `failed` (its CLI/gateway row is FAILED or unverified), `verified`, `skipped`, `present` or `unknown` - and is reported as is in the summary rows. Report the receipt verdict verbatim and separately from live checks (read-only status never rewrites it): `no receipt` (suggest `/cpp:init`), `unreadable or invalid receipt`, `receipt says failed`, `receipt stale (CPP revision differs)` (retain alongside other outcomes), or `receipt incomplete`/`receipt complete` (recorded outcomes only, not live connectivity). Keep the receipt verdict in the final summary alongside live probes.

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
if [ "$(uname)" = "Linux" ]; then
  echo ""; echo "Workstation Tuning (bash-prep):"
  TUNING_ISSUES=0
  _chk() {
    local l="$1" v="$2" op="$3" want="$4"
    if { [ "$op" = "=" ] && [ "$v" = "$want" ]; } || { [ "$op" = ">=" ] && (( v >= want )); }; then
      echo "  [x] $l = $v"
    else
      echo "  [ ] $l = $v (recommended: $want)"; TUNING_ISSUES=$((TUNING_ISSUES + 1))
    fi
  }
  _chk "Swap MB" "$(awk '/SwapTotal/ { printf "%d", $2 / 1024 }' /proc/meminfo)" ">=" 2048
  _chk "vm.swappiness" "$(sysctl -n vm.swappiness 2>/dev/null || echo unknown)" "=" 10
  _chk "vm.vfs_cache_pressure" "$(sysctl -n vm.vfs_cache_pressure 2>/dev/null || echo unknown)" "=" 50
  _chk "fs.inotify.max_user_watches" "$(sysctl -n fs.inotify.max_user_watches 2>/dev/null || echo 0)" ">=" 524288
  _chk "fs.inotify.max_user_instances" "$(sysctl -n fs.inotify.max_user_instances 2>/dev/null || echo 0)" ">=" 512
  (( TUNING_ISSUES > 0 )) && echo "  Status: $TUNING_ISSUES issue(s) - run: bash ~/.claude/scripts/bash-prep.sh" || echo "  Status: Optimal"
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
  for scope in user system; do
    if [ "$scope" = user ]; then
      UPATH="$HOME/.config/systemd/user/${unit}.service"; ACT=$(systemctl --user is-active "$unit" 2>/dev/null || true); ENA=$(systemctl --user is-enabled "$unit" 2>/dev/null || true)
    else
      UPATH="/etc/systemd/system/${unit}.service"; ACT=$(systemctl is-active "$unit" 2>/dev/null || true); ENA=$(systemctl is-enabled "$unit" 2>/dev/null || true)
    fi
    if [ -f "$UPATH" ] || [ "$ACT" = "active" ] || [ "$ENA" = "enabled" ]; then
      LEGACY_SYSTEMD_FOUND=1
      [ "$ACT" = "active" ] && echo "  [!] $scope:$unit active, enabled=${ENA:-unknown} - run /cpp:update to remove" || echo "  [~] $scope:$unit active=${ACT:-inactive}, enabled=${ENA:-unknown} - run /cpp:update to remove"
    fi
  done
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

echo ""
echo "Qwen MCP (~/.qwen/settings.json):"
if [ -f "$CPP_DIR/scripts/qwen-mcp.py" ]; then
  python3 -B "$CPP_DIR/scripts/qwen-mcp.py" --check --json >/dev/null 2>&1
  QWEN_MCP_RC=$?
  case "$QWEN_MCP_RC" in
    0) echo "  [x] current (static config only; live server not probed)" ;;
    5) echo "  [-] not-applicable" ;;
    4) echo "  [!] UNKNOWN - unreadable (not clean); run: python3 $CPP_DIR/scripts/qwen-mcp.py --check" ;;
    *) echo "  [!] drift ($QWEN_MCP_RC) - run: python3 $CPP_DIR/scripts/qwen-mcp.py --check" ;;
  esac
else
  echo "  skipped (qwen-mcp.py unavailable)"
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

## Step 7: Check Qwen capability

Independently selectable (report absent requirements as missing only when selected in the receipt; else optional or unknown). Needs Qwen Code CLI (no API key) plus Ollama.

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

# Commands (dynamic against shipped .claude/commands/qwen/*.md)
if [ -n "$CPP_DIR" ] && [ -d "$CPP_DIR/.claude/commands/qwen" ]; then
  QT=0; QF=0; QU=0; QP=0
  for src in "$CPP_DIR/.claude/commands/qwen"/*.md; do
    [ -f "$src" ] || continue
    cmd=$(basename "$src"); QT=$((QT + 1)); u=0; p=0
    [ -f "$HOME/.claude/commands/qwen/$cmd" ] && u=1 && QU=$((QU + 1))
    [ -f ".claude/commands/qwen/$cmd" ] && p=1 && QP=$((QP + 1))
    [ "$u" -eq 1 ] || [ "$p" -eq 1 ] && QF=$((QF + 1))
  done
  if [ "$QT" -eq 0 ]; then echo "  [?] Qwen commands: unknown (none in $CPP_DIR/.claude/commands/qwen)"
  elif [ "$QF" -eq "$QT" ]; then echo "  [x] Qwen commands: $QF/$QT available (user=$QU, project=$QP)"
  elif [ "$QF" -gt 0 ]; then echo "  [~] Qwen commands: $QF/$QT available (user=$QU, project=$QP)"
  else echo "  [ ] Qwen commands: 0/$QT installed (user=0, project=0)"; fi
else
  echo "  [?] Qwen commands: unknown (CPP checkout unavailable)"
fi

# Retired Codex-harness env var (issue #745)
if [ -n "$QWEN_CODEX_PROFILE" ]; then
  echo "  [~] QWEN_CODEX_PROFILE set but no longer used (Codex harness retired,"
  echo "      issue #745) - remote machines need only QWEN_OLLAMA_URL. Unset it."
fi
```

## Step 8: Check Gemma capability

Independently selectable (missing only when selected in the receipt). Needs OpenCode CLI, Ollama, and the `gemma-implementer` fence.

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

## Step 8b: Check Managed Install Drift, Antigravity, and Qwen Option B

```bash
AGY_SELECTED=auto; QWEN_SELECTED=auto
_cap_sel() { [ -f ".claude/cpp-install.json" ] && python3 -c 'import json,sys;d=json.load(open(sys.argv[1],encoding="utf-8"));L=lambda o,k:o.get(k) if isinstance(o,dict) and isinstance(o.get(k),list) and all(isinstance(x,str) for x in o.get(k)) else [];s=d.get("selected") if isinstance(d,dict) else None;c=d.get("capabilities") if isinstance(d,dict) else None;v={x for a in (L(s,"capabilities"),L(s,"requested"),L(c,"resolved"),L(c,"requested")) for x in a};sys.exit(0 if sys.argv[2] in v else 1)' ".claude/cpp-install.json" "$1" 2>/dev/null; }
# CPP_STATUS_HARNESS_SELECTED_BEGIN
# A probe-confirmed absent harness expects no managed files unless the receipt
# records them installed (skills-only), so it is not drift (#2111). The receipt
# only describes THIS project's run, never the shared HOME: if the HOME holds any
# CPP ownership evidence for AGY (another project installed into it), the live
# checkers judge drift from the HOME (`auto`). Only with no such evidence is the
# harness unselected (`no`), so a leftover empty config directory stays quiet.
HARNESS_OUT=""; [ -n "$CPP_DIR" ] && HARNESS_OUT=$(python3 "$CPP_DIR/scripts/cpp-install-receipt.py" harness --project-dir "$PWD" 2>/dev/null)
_expects_managed() { printf '%s\n' "$HARNESS_OUT" | grep -q "^CPP_INSTALL_HARNESS: $1 absent managed=no$" && return 1; return 0; }
_home_has_cpp_agy() {
  [ -e "$HOME/.gemini/config/skills/.cpp-managed/ownership.json" ] \
    || [ -e "$HOME/.gemini/config/.cpp-managed/mcp-ownership.json" ] \
    || head -n 1 "$HOME/.gemini/config/GEMINI.md" 2>/dev/null | grep -q "cpp-antigravity-global-rules"
}
if _cap_sel antigravity; then
  if _expects_managed antigravity; then AGY_SELECTED=yes
  elif _home_has_cpp_agy; then AGY_SELECTED=auto
  else AGY_SELECTED=no; fi
fi
if _cap_sel qwen; then if _expects_managed qwen; then QWEN_SELECTED=yes; else QWEN_SELECTED=no; fi; fi
# CPP_STATUS_HARNESS_SELECTED_END
if [ -n "$CPP_DIR" ] && [ -x "$CPP_DIR/scripts/install-drift.sh" ]; then
  DRIFT_ARGS=()
  # Forward an explicit yes or no; auto stays the checker's own default.
  [ -z "${CPP_INSTALL_DRIFT_AGY_SELECTED:-}" ] && [ "$AGY_SELECTED" != auto ] && DRIFT_ARGS+=(--agy-selected "$AGY_SELECTED")
  [ -z "${CPP_INSTALL_DRIFT_QWEN_SELECTED:-}" ] && [ "$QWEN_SELECTED" != auto ] && DRIFT_ARGS+=(--qwen-selected "$QWEN_SELECTED")
  "$CPP_DIR/scripts/install-drift.sh" "${DRIFT_ARGS[@]}"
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
if [ -n "$CPP_DIR" ] && [ -f "$CPP_DIR/scripts/qwen-global-rules.py" ]; then
  QWEN_RULES_OUT=$(python3 -B "$CPP_DIR/scripts/qwen-global-rules.py" --check --selected "$QWEN_SELECTED" --quiet 2>/dev/null)
  QWEN_RULES_RC=$?
  QWEN_RULES_VERDICT=$(printf '%s\n' "$QWEN_RULES_OUT" | sed -n 's/^QWEN_GLOBAL_RULES: //p')
  case "$QWEN_RULES_RC:$QWEN_RULES_VERDICT" in
    0:current) echo "  [x] ~/.qwen/QWEN.md: current" ;;
    5:not-applicable) echo "  [-] Qwen global rules: not-applicable" ;;
    4:*) echo "  [!] Qwen global rules: UNKNOWN (${QWEN_RULES_VERDICT:-unreadable})" ;;
    *) echo "  [!] Qwen global rules: ${QWEN_RULES_VERDICT:-drift} (exit $QWEN_RULES_RC)" ;;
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

Report `antigravity skills`, `qwen skills`, `ANTIGRAVITY_GLOBAL_RULES`, and `QWEN_GLOBAL_RULES` verdicts verbatim (`current`, `DRIFT`/`absent`/`stale`, `UNKNOWN`, or `not-applicable`; never collapse `UNKNOWN` into clean).

## Step 9: Summary

Report: (1) **Selected capabilities and preset** from the receipt (or unknown if unreadable; never infer a cumulative tier), (2) **MCP wiring** (external second-opinion at user scope; no CPP container runtime), (3) **Missing selected components** separately from unselected observations, and (4) **Recommendation** (`/cpp:init` if incomplete, `/cpp:update` for legacy units).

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
Qwen: [x] harness, Ollama, model, skills, QWEN.md, MCP, {FOUND}/{TOTAL} commands (or [-] not-applicable)
Gemma: [x] harness, Ollama, model, provider/fence, 4/4 commands (Complete)
Antigravity: [x] skills, GEMINI.md, MCP, {FOUND}/{TOTAL} commands (or [-] not-applicable when unadopted)
Copilot: {state from `CPP_INSTALL_HARNESS: copilot`: verified, skipped, absent (supported), failed, present, unknown, or [-] unselected; from the receipt, not a live probe}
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
