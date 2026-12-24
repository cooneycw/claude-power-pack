---
description: Quick security scan (native only, fast)
allowed-tools: Bash(python3:*), Bash(PYTHONPATH=*), Bash("${HOME}/Projects/claude-power-pack/scripts/cpp-python.sh":*), Read(*.py), Read(*.yml)
---

# Security Quick Scan

Fast security scan using only built-in native scanners. No external tools required.

> **Semantic code review?** For SQL injection, XSS, authorization, and insecure
> credential handling, use Claude Code's native **`/security-review`**. This
> command covers the *deterministic* complement - fast secret and config checks
> with zero dependencies.

## Arguments

- `--json` - Output as JSON
- `--verbose` - Show additional details

## What's Checked

- `.gitignore` coverage for sensitive file patterns
- File permissions on secrets/keys
- High-confidence secret patterns in source code
- `.env` files tracked by git
- Debug flags in production configs

## When to Use

- Before creating a PR (run automatically by `/flow:finish`)
- Quick check during development
- CI environments without external tools

## Run Command

```bash
"${HOME}/Projects/claude-power-pack/scripts/cpp-python.sh" -m lib.security quick
```
