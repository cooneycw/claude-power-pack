---
description: Diagnose flow workflow setup and environment
allowed-tools: Bash(~/.claude/scripts/flow-preflight.sh:*), Bash(git:*), Bash(gh:*), Bash(command:*), Bash(test:*), Bash(ls:*), Bash(readlink:*), Bash(grep:*), Bash(make:*), Bash(python3:*), Bash(PYTHONPATH=*), Read
---

# Flow: Doctor - Diagnose Workflow Environment

Check the `/flow` environment.

## Instructions

When the user invokes `/flow:doctor`, run all diagnostic checks and present a single report.

### Step 1: Shared Host Preflight

Run the shared observer once before the remaining posture checks:

```bash
~/.claude/scripts/flow-preflight.sh --harness auto
```

Use the checkout's `scripts/flow-preflight.sh` if the installed helper is absent;
pass `--harness claude` or `--harness codex` explicitly if native identity is
absent or ambiguous. Auto selection never guesses across both identities. Report all gaps together. Exit 1
means required missing/unsupported observations, exit 3 means required unknowns,
and exit 0 permits optional warnings. Mixed missing and unknown exits 1 while
retaining both. This checks local capabilities, not authentication or live API
access. It never installs/downloads runtimes or writes identity/configuration.
Python 3.11 is CPP's runner selection policy, separate from target-project Python.
The `bash` check reads the `bash` on the caller's PATH against CPP's 4.4 floor;
it says nothing about a PATH it did not see, such as a launchd job's.
This no-install/no-authentication bound covers the observer only; later legacy
doctor checks may probe services or invoke uv. The observer is written for Python 3.10 or newer; older/absent bootstrap Python reports
unknown without importing it. Installed-Python coverage is PATH and the selected
uv install directory, not every arbitrary runtime directory on the host.

### Step 2: Git Repository State

```bash
# In a git repository?
git rev-parse --show-toplevel 2>/dev/null || echo "NOT_A_REPO"

# Remote origin configured?
git remote get-url origin 2>/dev/null || echo "NO_REMOTE"

# Default branch
git symbolic-ref refs/remotes/origin/HEAD 2>/dev/null | sed 's|refs/remotes/origin/||'

# User identity
# Identity presence is reported without values by the shared observer above.

# Effective worktree base (issue #627, #584, ADR 0003): worktrees are created
# OUTSIDE the repo on the git lane by default (never EnterWorktree). Unset =
# visible sibling under the repo's parent dir; set = $FLOW_WORKTREE_BASE.
if [ -n "$FLOW_WORKTREE_BASE" ]; then
    echo "Worktree base: $FLOW_WORKTREE_BASE/<repo>-<branch> (override; git-lane worktrees)"
    [ -d "$FLOW_WORKTREE_BASE" ] || echo "WARN worktree base dir does not exist yet (created on first use)"
else
    echo "Worktree base: ../<repo>-<branch> (visible sibling; git-lane worktrees)"
fi
```

### Step 3: Makefile Targets

```bash
# Makefile exists?
if [ -f "Makefile" ]; then
  # List standard targets (lint, test, deploy, format, etc.)
  grep -E '^[a-zA-Z_-]+:' Makefile | sed 's/:.*//' | sort
else
  echo "NO_MAKEFILE"
fi
```

Report which of these standard targets exist: `lint`, `test`, `format`, `deploy`.

**If no Makefile found:** Detect the framework and suggest the matching template:

```bash
# Only if CPP lib is available
CPP_DIR=""
for dir in ~/Projects/claude-power-pack /opt/claude-power-pack ~/.claude-power-pack; do
  if [ -d "$dir/lib/cicd" ]; then CPP_DIR="$dir"; break; fi
done

# Invoke lib.cicd via uv so its deps (pydantic) resolve under a pinned >= 3.11
# interpreter; PYTHONPATH points at CPP_DIR (parent of lib/) so `-m lib.cicd`
# resolves from any project cwd. Bare python3 crashes in a venv-less tree (#430).
if [ -n "$CPP_DIR" ] && [ ! -f "Makefile" ] && command -v uv >/dev/null 2>&1; then
  DETECTED=$(PYTHONPATH="$CPP_DIR" env -u UV_PROJECT_ENVIRONMENT -u VIRTUAL_ENV -u UV_PROJECT -u UV_WORKING_DIR -u UV_WORKING_DIRECTORY -u UV_CONFIG_FILE -u PYTHONHOME uv run --project "$CPP_DIR" python -P -c "
from lib.cicd.detector import detect_framework
info = detect_framework('.')
print(f'{info.framework.value}:{info.package_manager.value}')
" 2>/dev/null)
  echo "Detected: $DETECTED"
fi
```

Use the detection result to suggest the specific template file in the Actions Needed section (e.g., `django-uv.mk` for Django projects, `python-uv.mk` for Python+uv).

### Step 4: Hooks Configuration

```bash
# hooks.json exists?
# A hooks.json here is a LEFTOVER, not a feature (#1206). Report it as such.
if [ -f ".claude/hooks.json" ]; then
  # Check for expected hooks
  grep -l "SessionStart\|PostToolUse" .claude/hooks.json
fi
```

Check for the two expected hook types:
- **SessionStart**: Upstream change detection

The PreToolUse dangerous-command hook was retired (issue #439); native
destructive-git blocking + OS sandboxing cover it. The output-masking hook that
was declared alongside it is gone too (#1206): it lived where Claude Code does
not read, so it never ran. A `.claude/hooks.json` found here is a leftover from
an older install and `/cpp:update` Step 4.7 offers to remove it.

### Step 5: Scripts Availability

Check that core scripts exist in `~/.claude/scripts/`:

```bash
for script in prompt-context.sh hook-mask-output.sh secrets-mask.sh; do
  if [ -x "$HOME/.claude/scripts/$script" ]; then
    echo "PASS $script"
  elif [ -f "$HOME/.claude/scripts/$script" ]; then
    echo "WARN $script (not executable)"
  else
    echo "FAIL $script"
  fi
done

# worktree-remove.sh is the git-lane cleanup path: worktrees are created OUTSIDE
# the repo and removed with `git worktree remove` (issue #627, native
# EnterWorktree/ExitWorktree lane retired, #440 superseded). Missing is a WARN
# rather than a FAIL because /flow:doctor reports posture and does not run
# cleanup - but it is NOT a benign warning. There is no inline fallback any
# more: #899 made /flow:merge refuse and #973 made /flow:auto refuse, so a
# missing helper means worktrees accumulate and each run hands the owner a
# TO-DO. The old text here claimed the fallback "still works", which stopped
# being true for merge at #899 and for auto at #973.
if [ -x "$HOME/.claude/scripts/worktree-remove.sh" ]; then
  echo "PASS worktree-remove.sh (git-lane cleanup)"
elif [ -f "$HOME/.claude/scripts/worktree-remove.sh" ]; then
  echo "WARN worktree-remove.sh (not executable)"
else
  echo "WARN worktree-remove.sh (not installed; /flow:auto and /flow:merge will REFUSE to remove a worktree and record an owner TO-DO instead - cleanup does NOT happen, and no inline fallback exists since #899/#973)"
fi

# Flow helper family (issue #581): the zero-prompt lane invokes these BARE at
# their stable ~/.claude/scripts/ paths, matched by the shipped allowlist
# rules. With a CPP checkout, missing is a WARN - the repo fallback paths still
# work, they just prompt. With only a retired plugin cache there may be no
# checkout to fall back to, so missing is a hard FAIL: Step 1 of
# /flow:start and /flow:auto dies on exit 127 (issue #590).
# Resolve CPP_DIR here too - each block runs in its own shell, so the value
# from Step 3 does not carry over.
CPP_DIR=""
for dir in ~/Projects/claude-power-pack /opt/claude-power-pack ~/.claude-power-pack; do
  if [ -d "$dir" ] && [ -f "$dir/CLAUDE.md" ]; then CPP_DIR="$dir"; break; fi
done

for script in flow-start-resolve.sh flow-stale-check.sh flow-worktree-guard.sh flow-live-driver-guard.sh flow-worktree-claim.sh gh-pr-merge.sh; do
  if [ -x "$HOME/.claude/scripts/$script" ]; then
    echo "PASS $script (flow helper)"
  elif [ -f "$HOME/.claude/scripts/$script" ]; then
    echo "WARN $script (flow helper present but not executable)"
  elif [ -n "$CPP_DIR" ]; then
    echo "WARN $script (flow helper not at ~/.claude/scripts/ - zero-prompt lane degraded; run /flow:repair or /cpp:update)"
  else
    echo "FAIL $script (flow helper missing and no CPP checkout to fall back to - /flow:start and /flow:auto will exit 127; run /flow:repair)"
  fi
done
```

Then run the installer's own read-only check, which additionally catches stale
host copies. A legacy cache fallback receives helpers by copy; a checkout uses
symlinks that follow `git pull`. `--check` compares content and never writes:

```bash
~/.claude/scripts/flow-helpers-install.sh --check
```

On exit 127, try the plugin copy (`CLAUDE_PLUGIN_ROOT` is unset in a checkout):

```bash
if [ -n "${CLAUDE_PLUGIN_ROOT:-}" ]; then "${CLAUDE_PLUGIN_ROOT:+$CLAUDE_PLUGIN_ROOT/scripts/flow-helpers-install.sh}" --check; else (exit 127); fi
```

Verdict line: `FLOW_HELPERS: ok` (a comparison happened and found nothing to
do) | `missing` | `stale` (installed copies differ from the bundled source - a
plugin upgrade landed) | `unverifiable`.

`missing` and `stale` are repaired by `/flow:repair`. **`unverifiable` is NOT**
(issue #927): it means the helpers are installed and no source of truth was
reachable, so nothing was compared - and `/flow:repair` has nothing to repair
FROM. Running it will produce the same verdict again. Report that the install
cannot be checked from here and that a CPP checkout must be brought within
reach; inside a session container that is a mount question, not a repair one.

Read the `FLOW_HELPERS_ALLOWLIST:` line alongside any verdict. An `ok` from a
22-entry allowlist is not the same fact as an `ok` from a 24-entry one, and
until #927 they printed identically. If both invocations exit
127, this is neither a plugin nor a clone install - report that flow has no
helper source at all.

### Step 5b: User-Level Flow Allowlist

Check whether the flow read-only permission allowlist
(`templates/claude-settings-permissions.json`) is merged into
`~/.claude/settings.json`. Without it, every `/flow:*` run prompts for its
read-only git/gh plumbing (issue reads, worktree creation, slug pipeline).

```bash
TEMPLATE="$CPP_DIR/templates/claude-settings-permissions.json"
TARGET="$HOME/.claude/settings.json"

if [ ! -f "$TEMPLATE" ]; then
  echo "SKIP flow allowlist (template not found - CPP checkout incomplete?)"
elif [ ! -f "$TARGET" ]; then
  echo "FAIL flow allowlist (~/.claude/settings.json missing - all $(jq '.permissions.allow | length' "$TEMPLATE") rules absent)"
else
  TOTAL=$(jq '.permissions.allow | length' "$TEMPLATE")
  MISSING=$(jq -s '(.[1].permissions.allow - (.[0].permissions.allow // [])) | length' "$TARGET" "$TEMPLATE")
  if [ "$MISSING" -eq 0 ]; then
    echo "PASS flow allowlist ($TOTAL/$TOTAL rules present)"
  else
    echo "WARN flow allowlist ($((TOTAL - MISSING))/$TOTAL rules present, $MISSING missing)"
  fi
fi
```

### Step 6: Active Worktrees

```bash
git worktree list
```

For each worktree (skip main), check:
- Branch name and linked issue number
- Uncommitted changes (`git -C <path> status --porcelain | wc -l`)
- Unpushed commits (`git -C <path> rev-list --count origin/main..HEAD 2>/dev/null`)

### Step 7: GitHub Integration

```bash
# Can list issues?
gh issue list --limit 1 --json number 2>/dev/null && echo "PASS" || echo "FAIL"

# Can list PRs?
gh pr list --limit 1 --json number 2>/dev/null && echo "PASS" || echo "FAIL"
```

### Step 7b: CI/CD Readiness

Check CI/CD configuration and tooling. This section is **optional** - skip entirely if `lib/cicd` is not available.

```bash
# Locate CPP source for lib/cicd
CPP_DIR=""
for dir in ~/Projects/claude-power-pack /opt/claude-power-pack ~/.claude-power-pack; do
  if [ -d "$dir" ] && [ -f "$dir/CLAUDE.md" ]; then
    CPP_DIR="$dir"
    break
  fi
done
```

If `CPP_DIR` is found, run these checks:

```bash
# 1. cicd.yml config file
[ -f ".claude/cicd.yml" ] && echo "PASS cicd.yml" || echo "MISSING cicd.yml"

# 2. Framework detection (via uv so deps resolve; PYTHONPATH=CPP_DIR, see #430)
PYTHONPATH="$CPP_DIR" env -u UV_PROJECT_ENVIRONMENT -u VIRTUAL_ENV -u UV_PROJECT -u UV_WORKING_DIR -u UV_WORKING_DIRECTORY -u UV_CONFIG_FILE -u PYTHONHOME uv run --project "$CPP_DIR" python -P -m lib.cicd detect --quiet 2>/dev/null

# 3. Makefile completeness (uses lib/cicd check)
PYTHONPATH="$CPP_DIR" env -u UV_PROJECT_ENVIRONMENT -u VIRTUAL_ENV -u UV_PROJECT -u UV_WORKING_DIR -u UV_WORKING_DIRECTORY -u UV_CONFIG_FILE -u PYTHONHOME "CPP_RUNNER_TARGET_UV_PROJECT_ENVIRONMENT=${UV_PROJECT_ENVIRONMENT-}" "CPP_RUNNER_TARGET_UV_PROJECT_ENVIRONMENT_PRESENT=${UV_PROJECT_ENVIRONMENT+x}" "CPP_RUNNER_TARGET_PATH=${PATH-}" "CPP_RUNNER_TARGET_PATH_PRESENT=${PATH+x}" uv run --project "$CPP_DIR" python -P -m lib.cicd check --summary 2>/dev/null

# 4. Health check configuration
grep -q "endpoints:" .claude/cicd.yml 2>/dev/null && echo "PASS health endpoints" || echo "MISSING health endpoints"
grep -q "smoke_tests:" .claude/cicd.yml 2>/dev/null && echo "PASS smoke tests" || echo "MISSING smoke tests"

# 5. Provider consistency is reported separately below.

# 6. Dockerfile (optional)
[ -f "Dockerfile" ] && echo "PASS Dockerfile" || echo "OPTIONAL Dockerfile"
```

Run the provider cross-check once. It reads the canonical provider list, the
registry's pipeline-file patterns, declared and live required status checks
(classic protection and branch rules), and the recorded host capability. Its
host row is a historical snapshot with a timestamp, not a credential probe.
It does not generate files, install dependencies or refresh authentication.
Other legacy checks above retain their existing uv behavior.

Use the existing CPP environment with bytecode writes disabled; do not sync or
create an environment during diagnosis. An absent environment reports unknown.

<!-- CPP_DOCTOR_CI_BEGIN -->
```bash
if [ -x "$CPP_DIR/.venv/bin/python" ]; then
  CPP_DOCTOR_CI_REPORT=$(PYTHONPATH="$CPP_DIR" "$CPP_DIR/.venv/bin/python" -P -B -m lib.cicd doctor-ci --path "$PWD")
  CPP_DOCTOR_CI_STATUS=$?
  if [ -n "$CPP_DOCTOR_CI_REPORT" ]; then
    printf '%s\n' "$CPP_DOCTOR_CI_REPORT"
  else
    for CPP_DOCTOR_ROW in CI_PIPELINE_FILES CI_REQUIRED_CHECKS CI_HOST_CAPABILITY CI_FALLBACK; do
      echo "$CPP_DOCTOR_ROW: unknown (provider diagnostic could not be examined)"
    done
  fi
else
  CPP_DOCTOR_CI_STATUS=3
  for CPP_DOCTOR_ROW in CI_PIPELINE_FILES CI_REQUIRED_CHECKS CI_HOST_CAPABILITY CI_FALLBACK; do
    echo "$CPP_DOCTOR_ROW: unknown (existing CPP Python environment unavailable)"
  done
fi
```
<!-- CPP_DOCTOR_CI_END -->

Report all four rows as `ok`, `drift (what)` or `unknown (why)`. Never translate
unknown into PASS. `doctor-ci` exits 0 only when all four rows are ok,
1 when any row proves drift (retaining any other unknowns), and 3 otherwise for
unknown evidence. `--json` retains the same rows and aggregate exit code.
Pipeline-file scope is the registry-declared patterns; required-check scope is
unconditional PR contexts supported by the shared derivation, not every branch
policy or arbitrary workflow expression. An unreadable protection source or
unverified app binding is unknown. Host-ready means last recorded ready at the
reported timestamp; refresh it with `/cpp:init` Tier 4 on the host when needed.
The fallback row uses the canonical offline lane planner, names the recorded
lanes, and reports whether fallback would trigger by default and with the
explicit `--fallback-provider-probes` option. Missing records or unavailable
handlers remain unknown even when explicit fallback would trigger. This
diagnostic executes no provider probes. The lane row describes the runtime
plan; it does not independently detect lane drift, because selection and plan
use the same canonical record and registry.

If `CPP_DIR` is not found, report CI/CD readiness unknown (`lib/cicd` unavailable).
Do not mark a skipped diagnostic as successful.

### Step 7c: MCP Server Wiring

CPP itself no longer runs any MCP server on a fixed local port. The second-opinion
server is external (the `cooneycw/mcp-second-opinion` repo) and is registered at
USER scope by `/cpp:init` / `/cpp:update` - streamable-http at
`${SECOND_OPINION_URL:-http://127.0.0.1:8080}/mcp`, i.e. localhost 8080 by
DEFAULT, overridable per host by exporting `SECOND_OPINION_URL` with the base url
before registering (issue #633). CPP ships no project-scope `.mcp.json` entry for
it (issue #1256), so this check reads the user scope of the active profile, not a
file in the current project; browser automation is the
upstream `@playwright/mcp` npx/stdio server; Tavily web tools use the upstream
`tavily-mcp` npx/stdio server.
Report how second-opinion is wired rather than probing a hardcoded port:

```bash
echo ""
echo "MCP Server Wiring:"

USER_JSON="${CLAUDE_CONFIG_DIR:-$HOME}/.claude.json"
# 0 registered, 1 absent (no file, or no such key), 3 unreadable or wrong shape -
# an unreadable config is reported as such, never as registered or missing.
python3 - "$USER_JSON" <<'PY'
import json, sys
try:
    with open(sys.argv[1], encoding="utf-8") as fh:
        data = json.load(fh)
except FileNotFoundError:
    sys.exit(1)  # only a missing file is an established absence
except (OSError, ValueError):
    sys.exit(3)  # permission denied, a directory, bad JSON: unknown
servers = data.get("mcpServers", {}) if isinstance(data, dict) else None
if not isinstance(servers, dict):
    sys.exit(3)
if "second-opinion" not in servers:
    sys.exit(1)
sys.exit(0 if isinstance(servers["second-opinion"], dict) else 3)
PY
SO_USER_RC=$?
if [ "$SO_USER_RC" -eq 0 ]; then
  echo "  [x] second-opinion: registered at user scope (external mcp-second-opinion server)"
elif [ "$SO_USER_RC" -ne 1 ]; then
  echo "  [?] second-opinion: could not read $USER_JSON (unreadable or not the expected shape)"
else
  echo "  [ ] second-opinion: not registered at user scope"
  echo "      Run the external cooneycw/mcp-second-opinion server, then /cpp:update, or:"
  echo '      claude mcp add --transport http --scope user second-opinion "${SECOND_OPINION_URL:-http://127.0.0.1:8080}/mcp"'
  echo "      Export SECOND_OPINION_URL first to override the base url per host -"
  echo "      a Tailscale URL, or a moved port."
fi
echo "  [-] playwright: upstream @playwright/mcp over npx/stdio (no port to probe)"
echo "  [-] tavily: upstream tavily-mcp over npx/stdio (no port to probe)"
```

### Step 8: Generate Report

Output a single diagnostic report in this format:

```markdown
## Flow Doctor - {repo}

### Environment

| Check | Status | Details |
|-------|--------|---------|
| git observations | ✅/?/❌ | Repository and identity observations below; version unmeasured |
| gh CLI | ✅/?/❌ | Observed version or unknown; capabilities reported separately |
| gh local capabilities | ✅/?/❌ | Required fields available / Unknown / Unsupported; authentication untested |
| uv presence | ✅/❌ | Present / Missing (required for CPP runner); version not measured |

### Repository

| Check | Status | Details |
|-------|--------|---------|
| Git repo | ✅ | claude-power-pack |
| Remote | ✅ | github.com/cooneycw/claude-power-pack |
| User identity presence | ✅/?/❌ | Effective name/email present / Unknown / Missing; values withheld |

### Workflow Readiness

| Check | Status | Details |
|-------|--------|---------|
| Makefile | ✅/⚠️/❌ | Targets: lint, test, deploy / Not found |
| hooks.json | ⚠️/✅ | Leftover from an older install / Absent, as expected since #1206 |
| mask-output helper | ✅/❌ | ~/.claude/scripts/hook-mask-output.sh (files at rest; not a live hook) |
| prompt-context.sh | ✅/❌ | Shell prompt context |
| worktree-remove.sh | ✅/⚠️ | Git-lane cleanup (issue #627; inline `git worktree remove` fallback) |
| secrets-mask.sh | ✅/❌ | Output masking filter |
| Flow helper family | ✅/⚠️/❌ | flow-start-resolve, flow-stale-check, flow-worktree-guard, flow-live-driver-guard, flow-worktree-claim, gh-pr-merge at ~/.claude/scripts/ (zero-prompt lane, #581). ❌ when missing with no CPP checkout to fall back to (#590) |
| Helper freshness | ✅/⚠️ | `flow-helpers-install.sh --check`: ok / stale (plugin upgraded, installed copies behind) |
| Flow allowlist | ✅/⚠️/❌ | 38/38 rules in ~/.claude/settings.json / N missing / settings.json missing |

### CI Provider Consistency

| Relationship | Status | Details |
|---|---|---|
| Recorded provider / registered pipeline files | ok / drift / unknown | Named file scope, missing or unrecorded provider files |
| Recorded provider / required status checks | ok / drift / unknown | Derived unconditional PR contexts versus declared and live protection |
| Recorded provider / host snapshot | ok / drift / unknown | Last recorded capability and checked-at timestamp; not live connectivity |
| Flow helper fallback | ok / drift / unknown | Offline lane plan, or explicit unavailable reason |

### MCP Server Wiring

| Server | Transport | Status | Details |
|--------|-----------|--------|---------|
| second-opinion | user scope (streamable-http) | ✅/❌ | Registered at user scope (external server) / Not registered |
| playwright | npx/stdio | - | Upstream @playwright/mcp (no port) |
| tavily | npx/stdio | - | Upstream tavily-mcp (no port) |

### Active Worktrees

| Worktree | Issue | Branch | Status |
|----------|-------|--------|--------|
| ../{repo}-issue-42 | #42 | issue-42-fix-auth | 3 dirty, 1 unpushed |
| ../{repo}-issue-55 | #55 | issue-55-add-tests | Clean |

*No worktrees* → "No active worktrees. Run `/flow:start <issue>` to begin."

### GitHub Integration

| Check | Status |
|-------|--------|
| List issues | ✅/❌ |
| List PRs | ✅/❌ |

### CI/CD & Verification

*(Only shown when lib/cicd is available. If not available, show: "CI/CD Readiness: unknown (lib/cicd unavailable - install CPP for CI/CD features)")*

| Check | Status | Details |
|-------|--------|---------|
| .claude/cicd.yml | ✅/❌ | Config file present / missing |
| Framework detected | ✅ | Python (uv) / Node (npm) / etc. |
| Makefile completeness | ✅/⚠️ | 6/7 targets (typecheck missing) |
| Health endpoints | ✅/⚠️ | 2 configured / Not configured |
| Smoke tests | ✅/⚠️ | 3 configured / Not configured |
| CI provider consistency | ok / drift / unknown | Aggregate of the four relationship rows above; unknown is not ready |
| Dockerfile | ⚠️ | Not configured (optional) |

### Actions Needed

For CI provider drift or unknown evidence, name the affected relationship. A
missing provider record needs an explicit choice through `/cicd:init`; never
infer it from files or protection. Required-check differences need a reviewed
project/protection correction. Host evidence needs a host-side `/cpp:init`
Tier 4 refresh when current capability matters. An unavailable lane plan stays
unknown until that shared planner is available. Diagnosis itself changes none
of these records.

(Only if there are failures, warnings, drift or unknown evidence)

1. ❌ **Makefile missing** - Create a Makefile with `lint`, `test`, and `deploy` targets for `/flow:finish` and `/flow:deploy`. Run `/cicd:init` to auto-generate from a stack-specific template, or copy one manually:
   - Python (uv): `cp ~/Projects/claude-power-pack/templates/makefiles/python-uv.mk Makefile`
   - Python (pip): `cp ~/Projects/claude-power-pack/templates/makefiles/python-pip.mk Makefile`
   - Django (uv): `cp ~/Projects/claude-power-pack/templates/makefiles/django-uv.mk Makefile`
   - Node (npm): `cp ~/Projects/claude-power-pack/templates/makefiles/node-npm.mk Makefile`
   - Node (yarn): `cp ~/Projects/claude-power-pack/templates/makefiles/node-yarn.mk Makefile`
   - Go: `cp ~/Projects/claude-power-pack/templates/makefiles/go.mk Makefile`
   - Rust: `cp ~/Projects/claude-power-pack/templates/makefiles/rust.mk Makefile`
   - Monorepo: `cp ~/Projects/claude-power-pack/templates/makefiles/multi.mk Makefile`
2. ⚠️ **worktree-remove.sh not found** - `/flow` creates worktrees outside the repo on the git lane (issue #627) and removes them with this script; without it, cleanup falls back to inline `git worktree remove` (no #597 claim check). Install it: `ln -sf ~/Projects/claude-power-pack/scripts/worktree-remove.sh ~/.claude/scripts/`
2b. ⚠️ **Flow allowlist missing/incomplete** - `/flow:*` will prompt for read-only git/gh plumbing on every run. Merge via `/cpp:update` or `/cpp:init`; rationale and caveats in `templates/claude-settings-permissions.md`
2c. ⚠️ **Flow helper(s) not at ~/.claude/scripts/ (clone install)** - the #581 zero-prompt lane degrades to CPP-checkout fallback paths, which prompt. Run `/flow:repair`, `/cpp:update` (Step 5b re-links new scripts), or `/cpp:init` Tier 2
2d. ❌ **Flow helper(s) missing, no CPP checkout** - `/flow:start` and `/flow:auto` will exit 127 at Step 1. Clone CPP, then run `/flow:repair`; the canonical symlink tier returns in #663
2e. ⚠️ **Flow helpers stale** - `flow-helpers-install.sh --check` reports installed copies differing from their checkout or legacy-cache source. Run `/flow:repair`
3. ❌ **uv not installed (required for CPP runner)** - Install: `curl -LsSf https://astral.sh/uv/install.sh | sh`
4. ❌ **cicd.yml missing** - Run `/cicd:init` to auto-detect framework and generate configuration
5. ⚠️ **Makefile gaps** - Run `/cicd:check` for details or `/cicd:init` to add missing targets
6. ❌ **No CI pipeline** - Run `/cicd:pipeline` to generate GitHub Actions or Woodpecker CI config
7. ⚠️ **No health endpoints** - Add `health.endpoints` to `.claude/cicd.yml` for post-deploy verification
8. ⚠️ **No smoke tests** - Add `health.smoke_tests` to `.claude/cicd.yml` for post-deploy testing
9. ⚠️ **second-opinion not registered** - It is an external server now. Run the `cooneycw/mcp-second-opinion` repo's server, then `/cpp:update` registers it at user scope at `${SECOND_OPINION_URL:-http://127.0.0.1:8080}/mcp` (default 8080; export `SECOND_OPINION_URL` first for a moved port or a Tailscale URL).

Only report ready when shared preflight exits 0 and all later required observations are known and pass. Keep required unknowns visible; never infer authentication or identity values from local capability success.
```

## Status Symbols

- ✅ = Check passed
- ⚠️ = Optional/non-critical issue
- ? = Required observation unknown - readiness is not established
- ❌ = Required check failed - action needed

## Notes

- The shared observer invokes local read probes and no installation/configuration writes. Its bounded effects evidence is not a whole-host or arbitrary-provider guarantee; later legacy doctor checks may authenticate, probe services, or invoke uv.
- `uv` is required for the CPP runner (❌ if missing); target-project tools remain separate.
- Makefile is recommended but not required (⚠️ if missing)
- Scripts are ❌ if missing since the flow commands call them. Hooks are not graded ❌ (Step 4): they are not security protection - CPP's optional hooks are the observe-only permission census and the advisory pending-retro notice, and neither blocks or filters anything (#1206)
- Keep the report concise - one table per section, actions at the end
